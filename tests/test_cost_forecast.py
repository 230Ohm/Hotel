import csv
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from pricing.costForecast import INDEX_FILE, INDEX_SERIES, forecastConstruction, forecastLand


class CostForecastTests(unittest.TestCase):
    def localEstimate(self, records, status="closed sales", amount=200000):
        return SimpleNamespace(county="Fayette", records=records, status=status, amount=amount)

    def sale(self, year, price, county="Fayette", kind="sale"):
        return SimpleNamespace(date=f"{year}-04-15", pricePerAcre=price, county=county, kind=kind)

    def makeIndex(self, root, observations):
        with (root / INDEX_FILE).open("w", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["period", "index", "series", "source"])
            for year, month, amount in observations:
                writer.writerow([f"{year}-{month:02}-01", amount, INDEX_SERIES, "BLS"])

    def testCountyOnlyAndAskingPricesAreNeverTrainingLabels(self):
        sales = [self.sale(y, 100000 * 1.05 ** (y - 2020)) for y in range(2020, 2027)]
        mixed = sales + [
            self.sale(2025, 80000000, county="Jefferson"),
            self.sale(2025, 70000000, kind="listing"),
        ]
        current = forecastLand(self.localEstimate(mixed), 2, 2026, 2026)
        future = forecastLand(self.localEstimate(mixed), 2, 2029, 2026)
        self.assertEqual((future.count, future.startYear, future.endYear), (7, 2020, 2026))
        self.assertAlmostEqual(future.annualPct, 5)
        self.assertAlmostEqual(future.amount, 200000 * 1.05**9)
        self.assertAlmostEqual(future.amount / current.amount, future.factor)
        self.assertIn("forward tests", future.note)

    def testSparseSalesListingsAndOwnerOverridesKeepTheirOwnBasis(self):
        two = [self.sale(2023, 100000), self.sale(2025, 120000)]
        for status, amount in [
            ("sale reference", None),
            ("sale reference", 220000),
            ("owner quote", 0),
            ("listing scenario", 450000),
            ("land price needed", None),
        ]:
            with self.subTest(status=status, amount=amount):
                result = forecastLand(self.localEstimate(two, status, amount), 2, 2030, 2026)
                self.assertEqual(result.amount, amount)
                self.assertIsNone(result.annualPct)
        sameYear = self.localEstimate([self.sale(2025, 100000)] * 5)
        self.assertIn("held flat", forecastLand(sameYear, 2, 2029, 2026).note)

    def testFutureComparablesAndExcessiveHorizonAreExcluded(self):
        sales = [self.sale(y, 120000) for y in range(2017, 2026)]
        with self.assertRaisesRegex(ValueError, "available by the base year"):
            forecastLand(self.localEstimate(sales), 2, 2029, 2021)
        stale = forecastLand(self.localEstimate(sales), 2, 2050, 2026)
        self.assertIsNone(stale.annualPct)
        self.assertIn("held flat", stale.note)

    def testObservedIndexThenTrendFromLastObservation(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            data = [(year, 10, 100 * 1.04 ** (year - 2018)) for year in range(2018, 2027)]
            data.extend([(2020, 1, 500000), (2026, 12, 600000)])
            self.makeIndex(root, data)
            future = forecastConstruction(root, 2029, 2025, asOf="2026-11-28")
            actual = forecastConstruction(root, 2026, 2025, asOf="2026-11-28")
            self.assertAlmostEqual(future.factor, 1.04**4)
            self.assertAlmostEqual(future.annualPct, 4)
            self.assertIn("Observed change from 2025 to 2026", future.note)
            self.assertEqual((actual.method, actual.annualPct), ("observed regional index", None))
            self.assertAlmostEqual(actual.factor, 1.04)
            backward = forecastConstruction(root, 2024, 2025, asOf="2026-11-28")
            self.assertAlmostEqual(backward.factor, 1 / 1.04)

    def testNoUnsupportedFactorsOrDuplicateObservation(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            self.assertEqual(forecastConstruction(root, 2026, 2026).factor, 1)
            self.assertIsNone(forecastConstruction(root, 2028, 2026).factor)
            self.makeIndex(root, [(2025, 6, 201), (2026, 6, 210)])
            self.assertIsNone(forecastConstruction(root, 2028, 2026, asOf="2026-11-28").factor)
            self.assertIsNone(forecastConstruction(root, 2028, 2024, asOf="2026-11-28").factor)
            self.makeIndex(root, [(2026, 6, 210), (2026, 6, 211)])
            with self.assertRaisesRegex(ValueError, "Check the construction price index"):
                forecastConstruction(root, 2028, 2026, asOf="2026-11-28")
