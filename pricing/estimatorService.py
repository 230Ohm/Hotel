"""Local data and sale-price estimates for the Kentucky desktop estimator."""

from collections import Counter
from contextlib import closing
from datetime import date
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unicodedata import combining, normalize

from classifier.classifierFeatures import HotelFeatureStore
from classifier.classifierMenu import featureLabel, priceBands
from classifier.classifierModel import fitClassifier
from historyInfo.csv_import import COUNTIES, EVENTS, SITES, importData
from historyInfo.propertyEvidence import DATABASE, openEvidence, refreshEvidence
import storage


def searchableText(value):
    return "".join(c for c in normalize("NFKD", value.casefold()) if not combining(c))


class EstimatorService:
    def __init__(self, store, asOf, aliases):
        self.store = store
        self.asOf = asOf
        self.counties = sorted(store.counties)
        self.sites = {key: {"id": key, "name": row["name"], "street": row["street"], "city": row["city"],
                            "county": row["county"], "aliases": aliases.get(key, "")}
                      for key, row in store.sites.items()}
        self.searchText = {s["id"]: searchableText(" ".join((s["name"], s["street"], s["city"], s["aliases"],
                                                             s["county"] + " County"))) for s in self.sites.values()}
        self.samples = store.trainingSamples(before=asOf)
        self.countySales = Counter(sample.county for sample in self.samples)
        self.siteSales = Counter(sample.siteId for sample in self.samples)
        self.models = {}

    def findHotels(self, county=None, term=""):
        words = searchableText(term).split()
        matches = []
        for site in self.sites.values():
            if county and site["county"] != county:
                continue
            if all(word in self.searchText[site["id"]] for word in words):
                matches.append(site)
        return sorted(matches, key=lambda site: (site["name"].casefold(), site["street"].casefold(), site["id"]))

    def knownFacts(self, county, siteId=None, city=None):
        return self.store.featuresFor(county, self.asOf, siteId, city=city)

    def estimate(self, county, siteId=None, *, rooms=None, sqft=None, city=None):
        features = self.store.featuresFor(county, self.asOf, siteId, city=city, rooms=rooms, sqft=sqft)
        key = siteId if siteId in self.siteSales else None
        if key not in self.models:
            training = self.samples if key is None else [s for s in self.samples if s.siteId != key]
            if len({s.price for s in training}) < 3:
                raise ValueError("There are too few documented sales of other hotels to estimate a price range.")
            self.models[key] = fitClassifier(training)
        model = self.models[key]
        prediction = model.predict(features)
        used = set(prediction.usedFeatures)
        location = {"county", "city", "valuationYear", "district", "countyBuildCostPerSqft"}
        hasPropertyFacts = any(key not in location and not key.startswith("market") for key in used)
        bands = priceBands(model.cutoffs)
        return {"tier": prediction.tier, "band": bands[prediction.tier], "bands": bands,
                "probabilities": prediction.probabilities, "trainCount": model.trainCount,
                "localCount": self.countySales[county] - self.siteSales[siteId], "features": features,
                "hasPropertyFacts": hasPropertyFacts, "county": county, "asOf": self.asOf,
                "hotel": self.sites[siteId]["name"] if siteId else "Proposed hotel",
                "city": self.sites[siteId]["city"] if siteId else city,
                "usedFeatures": {featureLabel(k): features[k] for k in sorted(used)},
                "unsupportedFeatures": {featureLabel(k): features[k] for k in sorted(features.keys() - used)}}


def copyDatabase(source, destination):
    """Take a consistent snapshot, including committed changes in SQLite's journal."""
    if source.is_file():
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as original:
            with closing(sqlite3.connect(destination)) as copy:
                original.backup(copy)


def loadEstimator(directory, asOf=None):
    """Refresh the normal imports on scratch databases, keeping the research folder read-only."""
    directory = Path(directory).expanduser().resolve()
    missing = [name for name in (COUNTIES, SITES, EVENTS) if not (directory / name).is_file()]
    if missing:
        raise ValueError(f"Choose the Hotel_data folder containing {', '.join(missing)}.")
    with TemporaryDirectory(prefix="ky-hotel-") as temporary:
        local = Path(temporary)
        copyDatabase(directory / "hotels.sqlite3", local / "hotels.sqlite3")
        copyDatabase(directory / DATABASE, local / DATABASE)
        with closing(storage.connect(local / "hotels.sqlite3")) as sales, closing(openEvidence(local)) as evidence:
            importData(sales, directory)
            refreshEvidence(evidence, directory, sales)
            store = HotelFeatureStore(sales, evidence, directory)
            aliases = dict(sales.execute("SELECT site_id, aliases FROM sites"))
            return EstimatorService(store, asOf or date.today(), aliases)
