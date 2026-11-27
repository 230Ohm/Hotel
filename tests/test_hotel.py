import csv
import tempfile
import unittest
from pathlib import Path

import classifier.storage as storage
from historyInfo.csv_import import COUNTIES, EVENTS, SITES, importData
from regression import Sale, fit
from two_stage import evaluate, fitTwoStage


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.sales = [Sale(str(i), str(i), 2020, "Fayette", i * 10, 1000 + i * 100)
                      for i in range(1, 10)]

    def test_tier_routing_fits_only_selected_sales(self):
        # Change only the upper tier's prices. Its specialist must learn a different slope.
        for i in range(6, 9):
            old = self.sales[i]
            self.sales[i] = Sale(old.event_id, old.site_id, old.year, old.county,
                                 old.sqft, old.sqft * 100)
        model = fitTwoStage(self.sales)
        self.assertEqual(model.cutoffs, (1300, 1600))
        prediction = model.predict(80)
        self.assertEqual(prediction.tier, "Upper")
        self.assertEqual(prediction.price, 8000)
        self.assertFalse(prediction.fallback)
        self.assertNotAlmostEqual(prediction.price, prediction.global_price)
        outside = model.predict(100)
        self.assertTrue(outside.fallback)
        self.assertEqual(outside.price, outside.global_price)

    def test_holdout_price_and_repeated_properties_do_not_leak(self):
        extras = [Sale("holdout", "held", 2025, "McCracken", 40, 1_000_000),
                  Sale("prior-repeat", "held", 2018, "McCracken", 400, 1),
                  Sale("future", "future", 2026, "Fayette", 10000, 1),
                  Sale("undated", "unknown", None, "Fayette", 5, 1)]
        report = evaluate(self.sales + extras)
        self.assertEqual(report.model, fitTwoStage(self.sales))
        self.assertEqual(report.results[0].prediction.tier, "Middle")
        self.assertEqual(report.results[0].actual_tier, "Upper")
        self.assertAlmostEqual(report.two_stage_mae, 1_000_000 - 1400)

    def test_sparse_tier_and_constant_floor_area(self):
        sparse = fitTwoStage(self.sales[:2]).predict(10)
        self.assertTrue(sparse.fallback)
        with self.assertRaisesRegex(ValueError, "distinct floor areas"):
            fit([self.sales[0], self.sales[0]])
        with self.assertRaises(ValueError):
            fitTwoStage(self.sales).predict(0)


class ImportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.db = storage.connect(self.folder / "hotels.sqlite3")
        self.addCleanup(self.db.close)
        self.write(COUNTIES, ["county_fips", "county", "tourism_region_2025"],
                   [["21067", "Fayette", "Bluegrass"], ["21039", "Carlisle", "Western"]])
        self.site_header = ["site_id", "county_fips", "listed_name", "street", "city", "zip5", "other_listed_names"]
        self.site = ["A", "21067", "Inn", "1 Main", "Lexington", "40508", ""]
        self.write(SITES, self.site_header, [self.site])
        self.event_header = ["event_id", "site_id", "county_fips", "property_or_report_label", "street",
                             "period_or_date", "kind", "sale_price_usd", "estimated_sale_usd", "appraisal_usd",
                             "rooms_at_event", "reported_building_sqft", "source_url", "price_basis", "note"]
        self.event = ["E1", "A", "21067", "Inn", "1 Main", "2021-06-01", "Reported sale", "100",
                      "", "", "", "20", "county report", "", ""]
        self.write(EVENTS, self.event_header, [self.event])
        importData(self.db, self.folder)

    def write(self, name, header, rows):
        with (self.folder / name).open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(header)
            writer.writerows(rows)

    def add(self, area, period="2023-01-01"):
        return storage.saveSale(self.db, site_id="A", fips="21067", name="Inn", street="1 Main",
                                 period=period, price=130, sqft=area, source="deed")

    def test_refresh_preserves_manual_rows_and_missing_area(self):
        self.add(None)
        self.add(25, "2024-04-01")
        importData(self.db, self.folder)
        importData(self.db, self.folder)
        stats = storage.inventorySummary(self.db)
        self.assertEqual((stats["counties"], stats["events"], stats["no_area"]), (2, 3, 1))
        self.assertEqual(len(storage.trainingSales(self.db)), 2)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.add(22)
        second = self.event.copy()
        second[0], second[5], second[7], second[11] = "E2", "2024-04-01", "130", "25"
        self.write(EVENTS, self.event_header, [self.event, second])
        importData(self.db, self.folder)
        self.assertEqual(len(storage.trainingSales(self.db)), 2)

    def test_bad_refresh_rolls_back_and_withdrawn_event_leaves_training(self):
        bad = self.event.copy()
        bad[0], bad[11] = "E2", "unverified"
        self.write(EVENTS, self.event_header, [self.event, bad])
        with self.assertRaisesRegex(ValueError, "E2"):
            importData(self.db, self.folder)
        self.assertEqual([r.event_id for r in storage.trainingSales(self.db)], ["E1"])
        self.write(EVENTS, self.event_header, [])
        importData(self.db, self.folder)
        self.assertEqual(storage.trainingSales(self.db), [])


if __name__ == "__main__":
    unittest.main()
