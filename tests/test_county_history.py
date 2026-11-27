import unittest

from historyInfo.countyHistory import countyScenario, exitComparables
from pricing.developmentCosts import developmentBudget


class CountyHistoryTests(unittest.TestCase):
    def setUp(self):
        self.county = {
            "annual": {year: {"rate2024": 125.0, "occupancy": 60.0} for year in (2024, 2025)},
            "comps": {"perRoom": 100_000},
        }

    def testOpeningAndStabilizedCashFlows(self):
        result = countyScenario(self.county, 60, 2, offerPerRoom=180_000)
        self.assertEqual(result["atOpening"], 10_423_000)
        self.assertEqual(result["stabilized"], 10_723_000)
        self.assertAlmostEqual(result["openingProfit"], 60 * 180_000 * .98 - 10_423_000)
        self.assertAlmostEqual(result["breakEven"] * .98, 10_423_000)
        nights = 60 * (365 + 366) * .6
        totalNoi = nights * (125 * .96 - 38) - 2 * 60 * 13_000
        self.assertAlmostEqual(result["holdProfit"], totalNoi + 60 * 100_000 * .98 - 10_723_000)

    def testEvidenceGapsAndBudgetOverride(self):
        result = countyScenario(self.county, 40, 10, openingBudget=6_000_000)
        self.assertIsNone(result["totalNoi"])
        self.assertIsNone(result["holdProfit"])
        self.assertIsNone(result["openingProfit"])
        self.assertEqual(result["stabilized"], 6_300_000)
        self.assertEqual(developmentBudget(40)["ffe"], 16_233 * 40)

    def testBuyingUsesPurchaseCostsAndContinuesOverheadWhileClosed(self):
        result = countyScenario(self.county, 60, 2, purchasePrice=5_000_000, renovationBudget=400_000,
                                acquisitionCosts=80_000, closureMonths=3)
        self.assertEqual(result["buyBasis"], 5_480_000)
        # Jan–Mar has 91 days in the leap year 2024. The 2025 hotel is open all year.
        nights = 60 * (366 - 91 + 365) * .6
        noi = nights * (125 * .96 - 38) - 2 * 60 * 13_000
        profit = noi + 6_000_000 * .98 - 5_480_000
        self.assertAlmostEqual(result["buyProfit"], profit)
        self.assertAlmostEqual(result["maxPurchase"] - 5_000_000, profit)
        self.assertAlmostEqual(result["buyBreakEven"] * .98 + noi, 5_480_000)
        self.assertGreater(result["totalNoi"], result["buyNoi"])

    def testBenchmarkPurchaseAndMissingExit(self):
        base = countyScenario(self.county, 60, 2)
        self.assertEqual(base["purchase"], base["exit"])
        self.assertAlmostEqual(base["buyProfit"], base["totalNoi"] - base["exit"] * .02)
        county = {"annual": {}, "comps": {"perRoom": None}}
        closed = countyScenario(county, 60, 1, purchasePrice=0, closureMonths=12)
        self.assertEqual(closed["buyBasis"], 0)
        self.assertEqual(closed["buyNoi"], -780_000)
        self.assertAlmostEqual(closed["buyBreakEven"], 780_000 / .98)
        self.assertIsNone(closed["buyProfit"])
        self.assertIsNone(closed["maxPurchase"])

    def testOperatingPeersCountSeparatePropertiesAndExcludeOpeningSale(self):
        counties = {"Jefferson": {"region": "Louisville"}, "Henry": {"region": "Louisville"}}
        def peer(site, year, price, kind="operating_resale"):
            return {"hotel": site, "siteId": site, "year": year, "period": str(year), "county": "Jefferson",
                    "category": kind, "pricePerRoom": price, "standalone": True, "comparable": True}
        sales = {"Jefferson": [peer("a", 2018, 90_000), peer("a", 2024, 100_000), peer("b", 2024, 120_000),
                               peer("c", 2024, 200_000), peer("d", 2024, 900_000, "sale_at_completion")]}
        grouped = exitComparables(counties, sales)
        self.assertEqual(grouped["Jefferson"]["level"], "county")
        self.assertEqual(len(grouped["Jefferson"]["peers"]), 3)
        self.assertIsNone(grouped["Henry"]["perRoom"])
        self.assertEqual(grouped["Henry"]["peers"], [])
        self.assertEqual(grouped["Jefferson"]["perRoom"], 120_000)
