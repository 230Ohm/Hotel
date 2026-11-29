import unittest
from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock

from pricing.roiViews import CountyMap


class MapCostRowsTests(unittest.TestCase):
    def setUp(self):
        view = CountyMap.__new__(CountyMap)
        self.view = view
        view.outlooks = {}
        view.inputAcres = 2
        view.metro = Mock()
        view.metro.get.return_value = "All Kentucky"
        view.display = Mock()
        view.display.get.return_value = "Cash-on-cash return"
        view.design = Mock()
        view.design.get.return_value = "Comparison"
        view.tree, view.summary, view.legend, view.drawMap = Mock(), Mock(), Mock(), Mock()
        view.tree.get_children.return_value = ()
        view.market = Mock()
        view.market.counties = ("Fayette", "Jefferson", "Graves")
        median = SimpleNamespace(lowPerAcre=100000, highPerAcre=200000, status="closed sales", amount=300000)
        thin = SimpleNamespace(lowPerAcre=50000, highPerAcre=80000, status="sale reference", amount=None)
        view.market.estimate.side_effect = lambda county, acres: thin if county == "Jefferson" else median
        view.reviews = {
            "saved": dict(
                county="Fayette",
                design="Comparison",
                state={"year": "2030"},
                basis="closed sales",
                land=380000,
                landMethod="regression",
                propertyTax=95000,
                cashOnCash=6.5,
                holdProfit=182000,
            )
        }

    def rowValues(self):
        return {call.kwargs["iid"]: call.kwargs["values"] for call in self.view.tree.insert.call_args_list}

    def testCurrentReferencesAndOpeningYearFiguresAppearSeparately(self):
        self.view.drawTable()
        values = self.rowValues()
        self.assertEqual(
            values["Fayette"][2:], ("$380,000", "2030 regression", "$95,000", "6.50%", "$182,000")
        )
        asOf = f"Evidence as of {date.today().year}"
        self.assertEqual(values["Jefferson"][2:5], ("$100,000–$160,000", asOf, "—"))
        self.assertEqual(values["Graves"][2:5], ("$300,000", asOf, "—"))

    def testOutlooksBeforeRevenueStaySeparateFromSavedDesigns(self):
        view = self.view
        view.projects = Mock()
        view.design.set.side_effect = lambda value: setattr(view.design.get, "return_value", value)
        forecasts = {
            "Fayette": dict(
                basis="closed sales",
                land=705000,
                year=2032,
                landMethod="regression",
                propertyTax=105000,
                realRate=80.4,
            ),
            "Graves": dict(
                basis="land price needed",
                land=None,
                year=2032,
                landMethod="",
                propertyTax=None,
                realRate=119.5,
            ),
        }
        view.refresh(2, view.reviews, outlooks=forecasts)
        self.assertEqual(view.design.get(), "Current project")
        rows = self.rowValues()
        self.assertEqual(rows["Fayette"][2:], ("$705,000", "2032 regression", "$105,000", "—", "—"))
        self.assertEqual(rows["Graves"][4:], ("119.50¢/$100 real", "—", "—"))
        self.assertIsNone(view.rows["Fayette"][2])
        view.design.set("Comparison")
        view.drawTable()
        self.assertEqual(self.rowValues()["Fayette"][2:5], ("$380,000", "2030 regression", "$95,000"))
        self.assertEqual(self.rowValues()["Graves"][4], "—")
        view.refresh(2, view.reviews, design="Current project")
        self.assertEqual(view.design.get(), "Current project")
        self.assertEqual(
            self.rowValues()["Fayette"][2:5], ("$300,000", f"Evidence as of {date.today().year}", "—")
        )
