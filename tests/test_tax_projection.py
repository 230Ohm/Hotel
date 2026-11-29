import csv
import tempfile
import unittest
from pathlib import Path

from pricing.taxProjection import assessmentValues, estimateCountyTax


class TaxProjectionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.fields = ("county", "year", "id", "kind", "name", "realRate", "tangibleRate", "source", "notes")
        self.rows = []
        self.values = dict(mode="build", realAssessment=100000, tangibleAssessment=10000)

    def addBook(self, year, countyRate, county="Graves"):
        for ident, kind, name, real, tangible in (
            ("state", "state", "State", 10, 45),
            ("county", "county", "Countywide total", countyRate, countyRate + 5),
            ("school", "school", f"General {county} County", 50, 60),
            ("otherSchool", "school", "General Mayfield Independent", 90, 99),
            ("city", "city", "Mayfield", 50, 80),
            ("special", "special", "Fire district", 5, 10),
        ):
            self.rows.append(
                dict(
                    county=county,
                    year=year,
                    id=ident,
                    kind=kind,
                    name=name,
                    realRate=real,
                    tangibleRate=tangible,
                    source="book",
                    notes="",
                )
            )

    def writeBook(self):
        with (self.root / "Kentucky_property_tax_rates.csv").open("w", newline="", encoding="utf-8") as dest:
            writer = csv.DictWriter(dest, self.fields)
            writer.writeheader()
            writer.writerows(self.rows)

    def testOneSchoolNoCrossCountyNoLaterBook(self):
        self.addBook(2024, 20)
        self.addBook(2024, 120, county="Fayette")
        self.addBook(2025, 300)
        self.writeBook()
        estimate = estimateCountyTax(self.root, "graves", 2024, self.values)
        self.assertEqual(estimate["method"], "published rates")
        self.assertEqual((estimate["realRate"], estimate["tangibleRate"]), (80, 130))
        self.assertEqual(estimate["amount"], 930)
        self.assertIn("different school district", estimate["note"])
        self.assertIsNone(estimateCountyTax(self.root, "Graves", 2017, self.values)["amount"])

    def testPublished2026StatePlusLocalRegression(self):
        for year in range(2019, 2026):
            self.addBook(year, 20 + year - 2019)
        self.writeBook()
        estimate = estimateCountyTax(self.root, "Graves", 2028.0, self.values)
        self.assertEqual(estimate["method"], "local regression")
        self.assertAlmostEqual(estimate["realRate"], 29 + 50 + 10.30)
        self.assertAlmostEqual(estimate["tangibleRate"], 34 + 60 + 45)
        self.assertIn("2026", estimate["stateSource"])
        beyond = estimateCountyTax(self.root, "Graves", 2040, self.values)
        self.assertEqual(beyond["method"], "latest local rates")
        self.assertAlmostEqual(beyond["realRate"], 26 + 50 + 10.30)

    def testShortOrFlatHistoryUsesLatest(self):
        self.addBook(2025, 20)
        self.writeBook()
        result = estimateCountyTax(self.root, "Graves", 2027, self.values)
        self.assertEqual(result["method"], "latest local rates")
        self.assertIn("too short", result["note"])
        for year in range(2019, 2025):
            self.addBook(year, 20)
        self.writeBook()
        result = estimateCountyTax(self.root, "Graves", 2027, self.values)
        self.assertEqual(result["method"], "latest local rates")
        self.assertIn("flat-rate baseline", result["note"])

    def testTaxOverridesAndMissingInputs(self):
        result = estimateCountyTax(self.root, "Graves", 2028, {"propertyTax": 0})
        self.assertEqual((result["method"], result["amount"]), ("owner amount", 0))
        self.assertIsNone(estimateCountyTax(self.root, "Graves", 2028, self.values)["amount"])
        self.addBook(2025, 20)
        self.writeBook()
        self.assertIsNone(estimateCountyTax(self.root, "Graves", 2025, {})["amount"])
        with self.assertRaises(ValueError):
            estimateCountyTax(self.root, "Graves", 2025.5, self.values)
        with self.assertRaises(ValueError):
            estimateCountyTax(self.root, "Graves", 2025, {"allInBudget": -100})

    def testProjectCostProxiesAvoidDoubleCounting(self):
        self.assertEqual(
            assessmentValues(dict(mode="build", landPrice=500, hardCost=700, siteWork=50, ffe=80))[:2],
            (1250, 80),
        )
        self.assertEqual(assessmentValues(dict(mode="build", allInBudget=1000, landPrice=200))[:2], (940, 60))
        self.assertEqual(
            assessmentValues(
                dict(mode="build", allInBudget=1000, buildingBasis=600, ffeBasis=90, landPrice=200)
            )[:2],
            (800, 90),
        )
        self.assertEqual(assessmentValues(dict(landPrice=500, buildingBasis=700, ffeBasis=80))[:2], (1200, 80))
        with self.assertRaisesRegex(ValueError, "construction project"):
            assessmentValues(dict(mode="buy", purchasePrice=1000))
