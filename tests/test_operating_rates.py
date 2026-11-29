import unittest

from pricing.hotelRoi import DEFAULT_OPERATING_RATES, calculateRoi
from pricing.roiViews import roiReport


class OperatingRateTests(unittest.TestCase):
    def project(self, **changes):
        inputs = dict(
            mode="build",
            rooms=100,
            year=2026,
            holdYears=2,
            allInBudget=1_000_000,
            propertyTax=20_000,
            occupancy=40,
            adr=100,
            otherIncomePct=20,
        )
        return calculateRoi({**inputs, **changes})

    def testDefaultRatesUseAllSalesAndReachCashFlowAndExit(self):
        initial = self.project()
        higher = self.project(marketingPct=5)
        for key, rate in DEFAULT_OPERATING_RATES.items():
            name = key.removesuffix("Pct")
            self.assertAlmostEqual(initial["expenses"][name], initial["totalRevenue"] * rate / 100)
        self.assertNotIn("roomsSupplies", initial["expenses"])
        self.assertAlmostEqual(
            initial["cashAfterDebt"] - higher["cashAfterDebt"], initial["totalRevenue"] * 0.03
        )
        self.assertGreater(initial["exitValues"][9.5]["profit"], higher["exitValues"][9.5]["profit"])
        self.assertTrue(
            any(
                "2% of total sales" in line and "Local sales and marketing" in line
                for line in roiReport(initial)
            )
        )

    def testLegacyDollarBudgetAndExplicitMode(self):
        old = dict(
            payroll=250000,
            suppliesPerSoldNight=6,
            admin=70000,
            marketing=55000,
            repairs=35000,
            utilities=44000,
        )
        legacy = self.project(**old)
        self.assertEqual(legacy["expenseRates"], {"franchise": 0})
        self.assertEqual(legacy["expenses"]["marketing"], 55000)
        self.assertEqual(legacy["expenses"]["roomsSupplies"], 365 * 100 * 0.4 * 6)
        self.assertNotIn("operations", legacy["expenses"])
        preserved = self.project(**old, operatingExpenseMode="fixed", marketingPct=99)
        self.assertEqual(legacy["cashAfterDebt"], preserved["cashAfterDebt"])
        switched = self.project(**old, operatingExpenseMode="percent", operationsPct=0)
        self.assertEqual(switched["expenses"]["operations"], 0)
        self.assertNotIn("roomsSupplies", switched["expenses"])
        self.assertNotIn("payroll", switched["expenses"])

    def testChangesFollowOccupancyAndYear(self):
        projection = self.project(occupancy=0, repairsPct=0, yearInputs={2027: {"occupancy": 40, "marketingPct": 6}})
        self.assertEqual(projection["expenses"]["operations"], 0)
        self.assertEqual(projection["expenses"]["propertyTax"], 20_000)
        second = projection["years"][1]
        self.assertAlmostEqual(second["expenses"]["marketing"], second["totalRevenue"] * 0.06)
        self.assertEqual(second["expenses"]["repairs"], 0)
        with self.assertRaisesRegex(ValueError, "100"):
            self.project(operationsPct=101)
