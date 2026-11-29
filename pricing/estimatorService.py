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
from classifier.classifierModel import evaluateRecentYears, fitClassifier
from historyInfo.hotelCatalog import hasCatalogEdits, syncCatalog
from historyInfo.researchFiles import hasResearchCsv, researchSnapshot
from historyInfo.csv_import import COUNTIES, EVENTS, SITES, importData
from historyInfo.propertyEvidence import DATABASE, openEvidence, refreshEvidence
from classifier import storage


def searchableText(value):
    return "".join(c for c in normalize("NFKD", value.casefold()) if not combining(c))


class EstimatorService:
    def __init__(self, store, asOf, aliases, directory=None):
        self.directory = directory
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
        self.testReport = None

    def historicalScores(self):
        if self.testReport is None:
            try:
                report = evaluateRecentYears(
                    self.samples, self.asOf.year - 1,
                    samplesForYear=historicalSamples(self.directory, self.asOf),
                )
                count=report.testCount
                self.testReport=(f"Historical test, {min(report.years)}–{max(report.years)}: "
                                 f"{round(report.full.accuracy*count)} of {count} price tiers correct. "
                                 f"Floor area alone: {round(report.areaOnly.accuracy*count)} of {count}.")
            except ValueError:
                self.testReport="Too few historical sales for a time-based comparison."
        return self.testReport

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

    def estimate(self, county, siteId=None, *, rooms=None, sqft=None, city=None, brand=None, excludeSiteId=None):
        if excludeSiteId and (siteId and siteId != excludeSiteId or
                              self.sites.get(excludeSiteId, {}).get("county") != county):
            raise ValueError("Select a comparison property in the proposed hotel's county.")
        features = self.store.featuresFor(county, self.asOf, siteId, city=city, rooms=rooms, sqft=sqft, brand=brand,
                                          excludeCostSite=excludeSiteId)
        excluded = excludeSiteId or siteId
        key = excluded if excluded in self.siteSales else None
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
                "localCount": self.countySales[county] - self.siteSales[excluded], "features": features,
                "hasPropertyFacts": hasPropertyFacts, "county": county, "asOf": self.asOf,
                "hotel": self.sites[siteId]["name"] if siteId else "Proposed hotel",
                "city": self.sites[siteId]["city"] if siteId else city,
                "usedFeatures": {featureLabel(k): features[k] for k in sorted(used)},
                "unsupportedFeatures": {featureLabel(k): features[k] for k in sorted(features.keys() - used)}}


def historicalSamples(directory, knownThrough=None):
    """Replay each holdout with the corrected facts available at the beginning of that year."""
    if directory is None or not hasCatalogEdits(directory):
        return None

    def atYear(year):
        snapshot = loadEstimator(directory, asOf=date(year, 1, 1))
        # Keep the later test observations for scoring. The fold excludes them from fitting.
        return snapshot.store.trainingSamples(before=knownThrough or date.today())

    return atYear


def copyDatabase(source, destination):
    """Take a consistent snapshot, including committed changes in SQLite's journal."""
    if source.is_file():
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as original:
            with closing(sqlite3.connect(destination)) as copy:
                original.backup(copy)


def loadEstimator(directory, asOf=None, *, sync=False):
    """Fit on a scratch snapshot. Application startup also imports new source rows into the local catalog."""
    directory = Path(directory).expanduser().resolve()
    missing = [name for name in (COUNTIES, SITES, EVENTS) if not hasResearchCsv(directory / name)]
    if missing:
        raise ValueError(f"Choose the Hotel_data folder containing {', '.join(missing)}.")
    if sync:
        try:
            syncCatalog(directory)
        except PermissionError:
            pass  # A read-only study can still be viewed using its saved catalog or research files.
        except sqlite3.OperationalError as exc:
            code = getattr(exc, "sqlite_errorcode", None)
            if code is None:  # Python 3.10 does not expose the SQLite result code.
                if "readonly database" not in str(exc) and "unable to open database file" not in str(exc):
                    raise
            elif (code & 0xFF) not in (sqlite3.SQLITE_READONLY, sqlite3.SQLITE_CANTOPEN):
                raise
    with TemporaryDirectory(prefix="ky-hotel-") as temporary:
        local = Path(temporary)
        copyDatabase(directory / "hotels.sqlite3", local / "hotels.sqlite3")
        copyDatabase(directory / DATABASE, local / DATABASE)
        with researchSnapshot(directory, local, asOf), closing(storage.connect(local / "hotels.sqlite3")) as sales, closing(openEvidence(local)) as evidence:
            importData(sales, directory)
            refreshEvidence(evidence, directory, sales)
            store = HotelFeatureStore(sales, evidence, directory)
            aliases = dict(sales.execute("SELECT site_id, aliases FROM sites"))
            return EstimatorService(store, asOf or date.today(), aliases, directory)

def propertyReport(directory, county, siteId):
    """Read an individual property's current evidence from the same scratch import as the estimator."""
    import io
    from contextlib import redirect_stdout
    from historyInfo.propertyLookup import printPropertyEvidence

    directory = Path(directory).resolve()
    with TemporaryDirectory(prefix="ky-property-") as temporary:
        local=Path(temporary)
        copyDatabase(directory / "hotels.sqlite3",local / "hotels.sqlite3")
        copyDatabase(directory / DATABASE,local / DATABASE)
        with researchSnapshot(directory, local), closing(storage.connect(local/"hotels.sqlite3")) as sales, closing(openEvidence(local)) as evidence:
            importData(sales,directory)
            row=sales.execute("SELECT s.name FROM sites s JOIN counties c ON c.fips=s.fips WHERE s.site_id=? AND c.name=?",(siteId,county)).fetchone()
            if not row:
                raise ValueError("Select a property in this county.")
            refreshEvidence(evidence,directory,sales)
            # An evidenced transaction label includes the address, disambiguating same-name hotels.
            label=evidence.execute("SELECT hotel FROM sale_snapshot WHERE site_id=? AND county=? LIMIT 1",(siteId,county)).fetchone()
            if label is None:
                label=evidence.execute("SELECT hotel FROM property_sites WHERE site_id=? AND county=? LIMIT 1",(siteId,county)).fetchone()
            if label is None:
                return f"No sourced property disclosures linked to {row[0]} in {county} County."
            text=io.StringIO()
            with redirect_stdout(text):
                printPropertyEvidence(evidence,county,label[0])
            return text.getvalue()
