import csv
import tempfile
import unittest
from contextlib import closing
from datetime import date
from pathlib import Path

from classifier.storage import connect, inventorySummary, trainingSales
from historyInfo.csv_import import COUNTIES, EVENTS, SITES, importData
from historyInfo.manualHotels import listManualHotels, manualCountyBuilds, readManualHotel, saveManualHotel
from historyInfo.propertyEvidence import constructionPoints, openEvidence, refreshEvidence
from pricing.estimatorService import loadEstimator


class ManualHotelTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.write(COUNTIES, "county_fips county tourism_region_2025", [("21111", "Jefferson", "")])
        self.siteColumns = "site_id county_fips listed_name street city zip5 other_listed_names"
        self.write(
            SITES, self.siteColumns, [("catalog", "21111", "One Hotel", "1 A St", "Louisville", "", "")]
        )
        self.eventColumns = (
            "event_id site_id county_fips property_or_report_label street period_or_date kind "
            "sale_price_usd estimated_sale_usd appraisal_usd rooms_at_event "
            "reported_building_sqft source_url price_basis note"
        )
        self.write(EVENTS, self.eventColumns, [])
        self.profile = dict(
            county="Jefferson",
            name="One Hotel",
            street="1 A St",
            city="Louisville",
            rooms=83,
            sqft=70000,
            notes="2026 physical inspection",
        )
        self.build = dict(
            kind="build",
            period="2018-08",
            amount=6_000_000,
            sourceNote="Final ledger, page 16",
            availableBy="2018-11-30",
            sqft=40_000,
            rooms=75,
        )
        self.sale = dict(
            kind="sale",
            period="2021-01",
            amount=8_000_000,
            sourceNote="Deed 46, page 8",
            availableBy="2021-02-01",
            sqft=45_000,
            rooms=78,
        )

    def write(self, filename, columns, records):
        with (self.folder / filename).open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(columns.split())
            w.writerows(records)

    def save(self, **changes):
        return saveManualHotel(self.folder, **{**self.profile, **changes})

    def testDurabilityTemporalFeaturesAndNumericCountyBenchmark(self):
        self.assertEqual(listManualHotels(self.folder), [])
        self.assertFalse((self.folder / "hotels.sqlite3").exists())
        site = self.save(observations=[self.build, self.sale], createOnly=True)
        self.assertEqual(site, "catalog")
        saved = readManualHotel(self.folder, site)
        self.assertEqual(
            [o["sourceNote"] for o in saved["observations"]], ["Final ledger, page 16", "Deed 46, page 8"]
        )
        self.assertEqual(manualCountyBuilds(self.folder, "Jefferson")[0]["name"], "One Hotel")
        before = loadEstimator(self.folder, date(2018, 10, 1))
        self.assertNotIn("buildCost", before.knownFacts("Jefferson", site))
        after = loadEstimator(self.folder, date(2023, 1, 1))
        self.assertEqual(after.knownFacts("Jefferson", site)["buildCost"], 6_000_000)
        self.assertEqual(after.knownFacts("Jefferson")["countyBuildCostPerSqft"], 150)
        self.assertNotIn(
            "countyBuildCostPerSqft",
            after.store.featuresFor("Jefferson", date(2023, 1, 1), excludeCostSite=site),
        )
        self.assertEqual(after.knownFacts("Jefferson", site)["rooms"], 78)
        self.assertEqual(len(after.samples), 1)
        self.assertEqual(after.samples[0].features["rooms"], 75)
        self.assertEqual(after.samples[0].features["sqft"], 40_000)
        self.assertEqual(after.samples[0].availableOn, date(2021, 2, 1))
        self.assertEqual(len(loadEstimator(self.folder, date(2021, 1, 31)).samples), 0)
        self.assertEqual(loadEstimator(self.folder).knownFacts("Jefferson", site)["rooms"], 83)
        with closing(connect(self.folder / "hotels.sqlite3")) as db, closing(openEvidence(self.folder)) as ev:
            for _ in range(2):
                importData(db, self.folder)
                refreshEvidence(ev, self.folder, db)
            self.assertEqual(len(trainingSales(db)), 1)
            projects = constructionPoints(ev)
            self.assertEqual(
                (len(projects), projects[0]["cost_usd"], projects[0]["benchmark"]), (1, 6_000_000, 1)
            )
            self.assertEqual(len(ev.execute("SELECT * FROM sale_snapshot").fetchall()), 1)

    def testDuplicateRecordsAndConflictsAreAtomicAndEditable(self):
        sid = self.save(observations=[self.build, self.sale])
        self.save(observation=self.sale)
        previous = readManualHotel(self.folder, sid)
        with self.assertRaises(ValueError):
            self.save(
                notes="Should roll back",
                observations=[dict(self.sale, period="2023-05"), dict(self.sale, amount=5)],
            )
        self.assertEqual(readManualHotel(self.folder, sid), previous)
        sale = previous["observations"][1]
        self.save(
            observation=dict(self.sale, amount=8_100_000), previousObservation=sale, previousHotel=previous
        )
        with self.assertRaises(ValueError):
            self.save(observation=self.sale, previousObservation=sale)
        with self.assertRaises(ValueError):
            self.save(observation=self.sale, createOnly=True)
        with self.assertRaises(ValueError):
            self.save(observation=dict(self.sale, period="2021-01-00"))
        self.assertEqual(loadEstimator(self.folder).samples[0].price, 8_100_000)

    def testReferenceOnlyAndNewDirectorySiteMergeAndNoDoubleCounting(self):
        props = dict(name="New Inn", street="2 B St")
        site = self.save(
            **props,
            observations=[dict(self.build, scope="mixed_project"), dict(self.sale, scope="mixed_project")],
        )
        self.assertTrue(site.startswith("local-site-"))
        self.assertEqual(loadEstimator(self.folder).samples, [])
        self.assertNotIn("buildCost", loadEstimator(self.folder).knownFacts("Jefferson", site))
        self.write(SITES, self.siteColumns, [("new", "21111", "New Inn", "2 B St", "Louisville", "", "")])
        self.save(**props, siteId="new", observation=self.sale)
        stored = readManualHotel(self.folder, "new")
        self.assertEqual(len(stored["observations"]), 3)
        self.assertIsNone(readManualHotel(self.folder, site))
        self.write(
            EVENTS,
            self.eventColumns,
            [
                (
                    "published",
                    "new",
                    "21111",
                    "New Inn",
                    "2 B St",
                    "2021-01-13",
                    "Reported sale",
                    8000000,
                    "",
                    "",
                    78,
                    45000,
                    "County deed",
                    "County sale",
                    "",
                )
            ],
        )
        service = loadEstimator(self.folder)
        self.assertEqual(len(service.samples), 1)
        with closing(connect(self.folder / "hotels.sqlite3")) as db, closing(openEvidence(self.folder)) as ev:
            importData(db, self.folder)
            self.assertEqual(len(trainingSales(db)), 1)
            refreshEvidence(ev, self.folder, db)
            self.assertEqual(constructionPoints(ev), [])
        self.assertEqual(len(readManualHotel(self.folder, "new")["observations"]), 3)

    def testMatchedAreaKeepsPublishedSaleAndRespectsSourceDate(self):
        self.write(
            EVENTS,
            self.eventColumns,
            [
                (
                    "published",
                    "catalog",
                    "21111",
                    "One Hotel",
                    "1 A St",
                    "2021-01-13",
                    "Reported sale",
                    8000000,
                    "",
                    "",
                    "",
                    "",
                    "County deed",
                    "County sale",
                    "",
                )
            ],
        )
        self.save(observation=self.sale)
        with closing(connect(self.folder / "hotels.sqlite3")) as db, closing(openEvidence(self.folder)) as ev:
            sales = trainingSales(db)
            self.assertEqual([(s.event_id, s.sqft) for s in sales], [("published", 45000)])
            self.assertEqual(trainingSales(db, asOf=date(2021, 1, 25)), [])
            self.assertEqual(trainingSales(db, manualCutoff=date(2021, 2, 1)), [])
            self.assertEqual(trainingSales(db, asOf=date(2021, 3, 1)), sales)
            self.assertIsNone(db.execute("SELECT sqft FROM events WHERE event_id='published'").fetchone()[0])
            self.assertEqual(inventorySummary(db)["no_area"], 0)
            refreshEvidence(ev, self.folder, db)
            point = ev.execute("SELECT sqft,price_basis FROM sale_snapshot").fetchone()
            self.assertEqual(point["sqft"], 45000)
            self.assertIn("Deed 46", point["price_basis"])
        self.assertNotIn(
            "sqft", loadEstimator(self.folder, date(2021, 1, 25)).knownFacts("Jefferson", "catalog")
        )

    def testFinanceOnlyPortfolioAndMixedCostsCannotBeRelabeledAsWholeHotel(self):
        self.write(
            "Kentucky_sale_financials.csv",
            "eventId siteId county hotel period price source scope standalone category",
            [
                (
                    "portfolio",
                    "catalog",
                    "Jefferson",
                    "One Hotel",
                    "2021-01-13",
                    8000000,
                    "Purchase agreement",
                    "Four properties",
                    "false",
                    "",
                )
            ],
        )
        self.save(observations=[self.sale, dict(self.build, scope="mixed_project"), self.build])
        service = loadEstimator(self.folder, date(2023, 1, 1))
        self.assertEqual(service.samples, [])
        facts = service.knownFacts("Jefferson", "catalog")
        for key in ("buildCost", "countyBuildCostPerSqft", "sqft", "rooms"):
            self.assertNotIn(key, facts)
        with closing(connect(self.folder / "hotels.sqlite3")) as db, closing(openEvidence(self.folder)) as ev:
            self.assertEqual(trainingSales(db), [])
            refreshEvidence(ev, self.folder, db)
            self.assertEqual(constructionPoints(ev), [])
            self.assertEqual([r[0] for r in ev.execute("SELECT event_id FROM sale_snapshot")], ["portfolio"])

    def testCorrectedManualAddressReconcilesWithFutureDirectoryEntry(self):
        local = self.save(name="New Hotel", street="20 Mistype Rd", observation=self.sale)
        self.save(siteId=local, name="New Hotel", street="20 Correct Rd")
        self.write(
            SITES,
            self.siteColumns,
            [("corrected", "21111", "New Hotel", "20 Correct Rd", "Louisville", "", "")],
        )
        with closing(connect(self.folder / "hotels.sqlite3")) as db:
            importData(db, self.folder)
        self.assertIsNone(readManualHotel(self.folder, local))
        self.assertEqual(readManualHotel(self.folder, "corrected")["observations"][0]["amount"], 8000000)
