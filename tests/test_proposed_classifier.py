from contextlib import redirect_stdout
from datetime import date
from io import StringIO
from types import SimpleNamespace
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

from classifier.classifierMenu import chooseOperatingInputs, classifyHotel
from pricing.estimatorWindow import EstimatorWindow
from pricing.hotelRoi import monthlyRevenue
from pricing.revenueGuideline import projectGuidelineText, roomRevenueGuideline


BENCHMARK = dict(label="Louisville market, 2024", county="Jefferson", scope="County hotel market",
                 period="2024", occupancy=62.5, adr=120.0, source="Local tourism report, table 2",
                 note="Countywide operating results.", brand=None)


class ProposedHotelTests(unittest.TestCase):
    def testNativeClassifierSubmitsPlannedHotelWithNoDirectoryLookup(self):
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"Tk display unavailable: {exc}")
        self.addCleanup(root.destroy)
        root.withdraw()
        service = Mock(spec=["counties", "asOf", "estimate"])
        service.counties = ["Jefferson", "Fayette"]
        service.asOf = date(2026, 1, 1)
        service.estimate.return_value = {
            "band": "above $3,000,000",
            "localCount": 2,
            "trainCount": 16,
            "hasPropertyFacts": True,
        }
        app = EstimatorWindow(root, service)
        self.assertFalse(hasattr(app, "existingButton"))
        self.assertFalse(hasattr(app, "searchEntry"))
        app.estimateButton.invoke()
        service.estimate.assert_not_called()
        app.county.set("Jefferson (Louisville)")
        app.city.set("Louisville")
        app.rooms.set("90")
        app.sqft.set("55,000")
        app.brand.set("Hampton Inn")
        app.estimateButton.invoke()
        service.estimate.assert_called_once_with(
            "Jefferson", rooms=90, sqft=55_000, city="Louisville", brand="Hampton Inn"
        )
        self.assertIn("Proposed hotel", app.subjectText.get())
        self.assertIn("16 Kentucky hotel sales", app.supportText.get())
        self.assertEqual(app.guidelineText.get(), "")
        app.occupancy.set("65%")
        app.adr.set("$140")
        app.estimateButton.invoke()
        self.assertIn("$2,989,350", app.guidelineText.get())
        self.assertIn("Maximum price at 4× room revenue  $11,957,400", app.guidelineText.get())
        app.adr.set("")
        self.assertEqual(app.guidelineText.get(), "")
        self.assertIsNone(app.lastResult)
        app.estimateButton.invoke()
        self.assertIn("Enter rooms, occupancy and average daily rate", app.guidelineText.get())
        self.assertIn("3,000,000", app.rangeText.get())
        app.adr.set("140")
        service.estimate.side_effect = ValueError("Too few comparable sales.")
        app.estimateButton.invoke()
        self.assertIn("$11,957,400", app.guidelineText.get())
        self.assertEqual(app.rangeText.get(), "Sale tier unavailable")

    def testKentuckyDataIsOptInAndManualValuesSurvive(self):
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"Tk display unavailable: {exc}")
        self.addCleanup(root.destroy)
        root.withdraw()
        service = Mock(spec=["counties", "asOf", "directory", "estimate"])
        service.counties = ["Jefferson", "Fayette"]
        service.asOf = date(2026, 1, 1)
        service.directory = "study"
        service.estimate.return_value = dict(band="above $3,000,000", localCount=1, trainCount=8, hasPropertyFacts=True)
        app = EstimatorWindow(root, service)
        app.county.set("Jefferson (Louisville)")
        app.rooms.set("80")
        app.occupancy.set("70")
        app.adr.set("100")
        with patch("pricing.kentuckyPerformance.kentuckyBenchmarks", return_value=[BENCHMARK]) as lookup:
            app.loadBenchmarks()
            lookup.assert_called_once_with("study", "Jefferson", brand=None, asOf=service.asOf)
            self.assertIsNone(app.benchmark)
            self.assertEqual(app.adrEntry.get(), "100")
            app.benchmarkBox.current(1)
            app.applyBenchmark()
            self.assertTrue(app.adrEntry.instate(["readonly"]))
            self.assertEqual(float(app.adrEntry.get()), 120)
            app.estimateButton.invoke()
            self.assertIn("$8,760,000", app.guidelineText.get())
            self.assertIn("County hotel market · Louisville market, 2024", app.guidelineText.get())
            self.assertIn("Local tourism report, table 2", app.benchmarkNote.get())
            app.benchmarkBox.current(0)
            app.applyBenchmark()
            self.assertEqual((app.occupancyEntry.get(), app.adrEntry.get()), ("70", "100"))
            for subject, nextValue in [(app.brand, "Hampton Inn"), (app.city, "Louisville"),
                                       (app.county, "Fayette (Lexington)")]:
                app.loadBenchmarks()
                app.benchmarkBox.current(1)
                app.applyBenchmark()
                subject.set(nextValue)
                self.assertIsNone(app.benchmark)
                self.assertEqual(app.benchmarkNote.get(), "")
                self.assertTrue(app.adrEntry.instate(["!readonly"]))
        with patch("pricing.kentuckyPerformance.kentuckyBenchmarks", return_value=[]):
            app.loadBenchmarks()
            self.assertIn("No documented", app.benchmarkNote.get())

    def testTerminalOperatingDataRequiresSelection(self):
        with patch("pricing.kentuckyPerformance.kentuckyBenchmarks", return_value=[BENCHMARK]) as lookup:
            for replies, expected in [(["9", "1"], (62.5, 120.0)), (["", "47", "99"], ("47", "99"))]:
                output = StringIO()
                with patch("builtins.input", side_effect=replies), redirect_stdout(output):
                    actual = chooseOperatingInputs("study", "Jefferson", "Hampton Inn", date(2026, 1, 1))
                self.assertEqual(actual, expected)
                self.assertIn("Louisville market, 2024", output.getvalue())
                if replies[-1] == "1":
                    self.assertIn("Local tourism report, table 2", output.getvalue())
            lookup.assert_called_with("study", "Jefferson", brand="Hampton Inn", asOf=date(2026, 1, 1))

    def testGuidelineBoundariesAndOperatingSchedule(self):
        self.assertIsNone(roomRevenueGuideline(60, "", ""))
        for occupancy, adr in [(0, 140), (100, 0)]:
            self.assertEqual(roomRevenueGuideline(60, occupancy, adr)["maximumPrice"], 0)
        self.assertEqual(roomRevenueGuideline(1, "100%", "$1,250.50")["annualRoomRevenue"], 365 * 1250.50)
        for rooms, occupancy, adr in [(None, 65, 140), (90, 101, 140), (90, -1, 140), (90, 65, -1),
                                      (90, "nan", 140), (90, 65, "inf"), (0, 65, 140), (90, 65, "")]:
            with self.subTest(rooms=rooms, occupancy=occupancy, adr=adr), self.assertRaises(ValueError):
                roomRevenueGuideline(rooms, occupancy, adr)
        # In leap year 2028 only February's 29 nights sell. The guideline expresses this on 365 days.
        months = [{"occupancy": 0, "adr": 100}] * 12
        months[1] = {"occupancy": 100, "adr": 200}
        projected = monthlyRevenue({"monthProjections": months}, 10, 2028)
        text = projectGuidelineText(10, projected)
        self.assertIn(f"${10 * 29 * 200 * 365 / 366:,.0f}", text)
        self.assertIn(f"${4 * 10 * 29 * 200 * 365 / 366:,.0f}", text)

    def testTerminalClassifierOffersOnlySupportedBuildInputs(self):
        store = Mock()
        store.trainingSamples.return_value = [SimpleNamespace(county="Jefferson")]
        store.featuresFor.return_value = {"county": "Jefferson", "buildBudget": 14_000_000}
        model = Mock()
        model.featureKeys = {
            "priorSaleAmount",
            "buildBudget",
            "priorAppraisalAmount",
            "priorBankruptcyFiling",
        }
        model.cutoffs = (2_000_000, 5_000_000)
        model.predict.return_value = SimpleNamespace(
            tier="Middle",
            probabilities={"Lower": 0.1, "Middle": 0.8, "Upper": 0.1},
            usedFeatures={"county", "buildBudget"},
        )
        replies = ["Louisville", "2026-01-01", "55,000", "90", "Hampton Inn", "65", "140", "y", "1", "14000000", ""]
        output = StringIO()
        with (
            patch("classifier.classifierMenu.chooseCounty", return_value={"name": "Jefferson"}),
            patch("classifier.classifierMenu.fitClassifier", return_value=model) as fit,
            patch("builtins.input", side_effect=replies) as prompts,
            redirect_stdout(output),
        ):
            classifyHotel(object(), store)
        store.trainingSamples.assert_called_once_with(before=date(2026, 1, 1))
        fit.assert_called_once_with(store.trainingSamples.return_value)
        store.featuresFor.assert_called_once_with(
            "Jefferson",
            date(2026, 1, 1),
            sqft=55_000,
            rooms=90,
            city="Louisville",
            brand="Hampton Inn",
            overrides={"buildBudget": 14_000_000},
        )
        self.assertIn("Proposed hotel | Jefferson County", output.getvalue())
        self.assertIn("Maximum price at 4× room revenue  $11,957,400", output.getvalue())
        self.assertNotIn("bankruptcy", output.getvalue().lower())
        self.assertFalse(any("existing hotel" in call.args[0].lower() for call in prompts.call_args_list))
