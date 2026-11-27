from contextlib import closing
import csv
from datetime import date
from pathlib import Path
import tempfile
import unittest

from classifier.classifierFeatures import HotelFeatureStore
from classifier.classifierModel import fitClassifier
from historyInfo.csv_import import COUNTIES, EVENTS, SITES, importData
from pricing.estimatorService import loadEstimator
from historyInfo.propertyEvidence import DATABASE
import classifier.storage as storage


class EstimatorServiceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.data = Path(temporary.name) / "My Hotel Data"
        self.data.mkdir()
        self.writeRows(COUNTIES, ["county_fips", "county", "tourism_region_2025"],
                       [["21067", "Fayette", "Bluegrass"], ["21111", "Jefferson", "West"]])
        sites = [["A", "21067", "Fayette", "First Inn", "1 Main", "Lexington", "40508", "Former Hôtel Name"],
                 ["B", "21067", "Fayette", "Second Inn", "2 Main", "Lexington", "40508", ""],
                 ["C", "21111", "Jefferson", "Third Inn", "3 Main", "Louisville", "40201", ""],
                 ["D", "21111", "Jefferson", "Unsold", "4 West", "Louisville", "40201", ""]]
        self.writeRows(SITES, ["site_id", "county_fips", "county", "listed_name", "street", "city", "zip5", "other_listed_names"], sites)
        self.eventHeader = ["event_id", "site_id", "county_fips", "property_or_report_label", "street",
                            "period_or_date", "kind", "sale_price_usd", "estimated_sale_usd", "appraisal_usd",
                            "rooms_at_event", "reported_building_sqft", "source_url", "price_basis", "note"]
        self.events = [[s[0], s[0], s[1], s[3], s[4], "2020-07-01", "Reported sale", 1000000 * (i + 1),
                        "", "", 15 + i * 9, 10000 + i * 10000, "deed", "County recorded price", ""]
                       for i, s in enumerate(sites[:3])]
        self.writeRows(EVENTS, self.eventHeader, self.events)

    def writeRows(self, filename, columns, rows):
        with (self.data / filename).open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(columns)
            writer.writerows(rows)

    def testLiveCsvAndManualSalesInScratchDatabase(self):
        dbPath = self.data / "hotels.sqlite3"
        with closing(storage.connect(dbPath)) as db:
            importData(db, self.data)
            storage.saveSale(db, site_id="B", fips="21067", name="Second Inn", street="2 Main", period="2022-06-01",
                             price=4800000, sqft=22000, source="manual deed")
        sourceContents = dbPath.read_bytes()
        self.events[0][7] = 800000
        self.writeRows(EVENTS, self.eventHeader, self.events)
        service = loadEstimator(self.data)
        self.assertEqual(service.counties, ["Fayette", "Jefferson"])
        self.assertEqual([h["id"] for h in service.findHotels("Fayette", "former")], ["A"])
        self.assertEqual([h["id"] for h in service.findHotels(None, "former hotel")], ["A"])
        self.assertEqual({h["id"] for h in service.findHotels(None, "Jefferson County")}, {"C", "D"})
        self.assertEqual(service.findHotels("Jefferson", "former"), [])
        self.assertEqual(service.knownFacts("Fayette", "B")["sqft"], 22000)
        general = service.estimate("Jefferson", rooms=40, sqft=40000, city="Louisville")
        self.assertEqual(general["trainCount"], 4)
        self.assertIn("$800,000", general["bands"]["Lower"])
        self.assertEqual(general["localCount"], 1)
        self.assertEqual(service.estimate("Fayette", "A")["trainCount"], 3)
        self.assertEqual(service.estimate("Fayette", "A")["localCount"], 2)
        with self.assertRaisesRegex(ValueError, "too few"):
            service.estimate("Fayette", "B")
        self.assertEqual(dbPath.read_bytes(), sourceContents)
        self.assertFalse((self.data / DATABASE).exists())

    def testDesktopMatchesClassifierAndRejectsMismatchedCounty(self):
        asOf = date.today()
        service = loadEstimator(self.data, asOf)
        result = service.estimate("Jefferson", "D", rooms=60, sqft=55000)
        with closing(storage.connect(":memory:")) as db:
            importData(db, self.data)
            store = HotelFeatureStore(db, None, self.data)
            model = fitClassifier(s for s in store.trainingSamples(before=asOf) if s.siteId != "D")
            expected = model.predict(store.featuresFor("Jefferson", asOf, "D", rooms=60, sqft=55000))
        self.assertEqual((result["tier"], result["probabilities"]), (expected.tier, expected.probabilities))
        self.assertTrue(result["hasPropertyFacts"])
        self.assertEqual(result["hotel"], "Unsold")
        self.assertIsNone(service.knownFacts("Jefferson", "D").get("rooms"))
        with self.assertRaisesRegex(ValueError, "property"):
            service.estimate("Fayette", "D")
        self.assertEqual({p.name for p in self.data.iterdir()}, {COUNTIES, EVENTS, SITES})
