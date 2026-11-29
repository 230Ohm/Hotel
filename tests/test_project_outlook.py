import unittest
from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

from pricing.projectOutlook import CURRENT_DOLLARS, PROJECT_DOLLARS, projectOutlook


class ProjectOutlookTests(unittest.TestCase):
    def setUp(self):
        self.today = date(2026, 11, 28)
        self.land = object()
        self.raw = dict(
            year=2029,
            holdYears=3,
            brand="Independent",
            mode="build",
            rooms=60,
            hardCost=1000,
            siteWork=100,
            softCost=200,
            ffe=80,
            permits=20,
            contingencyPct=10,
            withGc=True,
        )
        self.landForecast = self.enterPatch("forecastLand")
        self.landForecast.return_value = SimpleNamespace(
            amount=500, method="local sales", note="Land estimate"
        )
        self.buildForecast = self.enterPatch("forecastConstruction")
        self.buildForecast.return_value = SimpleNamespace(factor=1.2, note="Construction trend")
        self.taxEstimate = self.enterPatch("estimateCountyTax")
        self.taxEstimate.side_effect = self.taxResult

    def enterPatch(self, name):
        stub = patch(f"pricing.projectOutlook.{name}")
        self.addCleanup(stub.stop)
        return stub.start()

    @staticmethod
    def taxResult(directory, county, year, inputs):
        bill = inputs.get("propertyTax")
        return {"amount": year * 10 if bill in ("", None) else bill}

    def build(self, raw=None, method="Itemized budget", basis=CURRENT_DOLLARS, includeHold=False):
        return projectOutlook(
            "data",
            "Graves",
            self.raw if raw is None else raw,
            self.land,
            2,
            method,
            None,
            basis,
            today=self.today,
            includeHold=includeHold,
        )

    def testCurrentCostsAdvanceToOpeningOnlyForHardAndSite(self):
        result = self.build()
        self.buildForecast.assert_called_once_with("data", 2029, baseYear=2026, asOf=self.today)
        self.landForecast.assert_called_once_with(self.land, 2, 2029, baseYear=2026)
        values = result["inputs"]
        self.assertEqual(
            (values["hardCost"], values["siteWork"], values["softCost"], values["ffe"]), (1200, 120, 200, 80)
        )
        self.assertEqual(result["cost"], 2260)  # Includes 140 in contingency and 500 in land.
        self.assertFalse(result["missing"])
        self.assertEqual(self.raw["hardCost"], 1000)

    def testDatedItemizationAndAllInBudgetAvoidDoubleCounting(self):
        current = self.build(basis=PROJECT_DOLLARS)
        self.assertEqual(current["cost"], 2020)
        fixed = self.build(dict(self.raw, allInBudget=1900), method="All-in budget")
        self.assertEqual((fixed["cost"], fixed["landPrice"]), (1900, 500))
        self.assertEqual(fixed["inputs"]["allInBudget"], 1900)
        self.buildForecast.assert_not_called()

    def testLegacyPurchaseCannotBeRepricedAsANewBuild(self):
        for raw in (dict(self.raw, mode="buy"), dict(self.raw, purchasePrice=3_000_000)):
            with self.subTest(raw=raw), self.assertRaisesRegex(ValueError, "construction project"):
                self.build(raw, method="All-in budget")
        self.landForecast.assert_not_called()
        self.taxEstimate.assert_not_called()

    def testConstructionDoesNotRequireModeSelection(self):
        raw = dict(self.raw)
        del raw["mode"]
        result = self.build(raw, basis=PROJECT_DOLLARS)
        self.assertEqual(result["cost"], result["financingCost"])
        self.assertEqual(result["cost"], 2020)

    def testItemizedConstructionInterestUsesTheSameBenchmark(self):
        raw = dict(self.raw, averageConstructionDebt=100_000, constructionMonths=9, treasuryRate=4)
        result = self.build(raw, basis=PROJECT_DOLLARS)
        self.assertEqual(result["financingCost"], 2020 + 4500)
        raw["constructionRate"] = 8
        self.assertEqual(self.build(raw, basis=PROJECT_DOLLARS)["financingCost"], 2020 + 6000)

    def testManualBillAndYearSpecificOverridesHavePrecedence(self):
        manual = {"2030": {"propertyTax": 777, "adr": 145}}
        fixed = self.build(dict(self.raw, propertyTax=0, yearInputs=manual), includeHold=True)
        self.assertEqual(fixed["inputs"]["propertyTax"], 0)
        self.assertEqual(fixed["inputs"]["yearInputs"], manual)
        self.taxEstimate.assert_called_once()
        self.taxEstimate.reset_mock()
        result = self.build(dict(self.raw, propertyTax="", yearInputs=manual), includeHold=True)
        schedules = result["inputs"]["yearInputs"]
        self.assertEqual(result["inputs"]["propertyTax"], 20290)
        self.assertEqual(schedules[2030], {"propertyTax": 777, "adr": 145})
        self.assertEqual(schedules[2031]["propertyTax"], 20310)
        self.assertEqual(schedules[2032]["propertyTax"], 20320)
        self.assertEqual(manual, {"2030": {"propertyTax": 777, "adr": 145}})
