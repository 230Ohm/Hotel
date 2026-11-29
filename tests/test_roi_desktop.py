import json
from datetime import date, timedelta
from pathlib import Path
from threading import Event
import time
import tempfile
import tkinter as tk
import unittest
from tkinter import ttk
from unittest.mock import patch

from pricing.roiWindow import RoiWindow
from pricing.treasuryRates import TreasuryQuote, getTreasuryRate


class DesktopRoiTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.directory = Path(folder.name)
        (self.directory / "Kentucky_120_county_comparison.csv").write_text(
            "county,county_fips\nJefferson,21111\nGraves,21083\n", encoding="utf-8"
        )
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"Tk display unavailable: {exc}")
        self.addCleanup(root.destroy)
        root.withdraw()
        treasury = patch("pricing.roiWindow.refreshTreasuryRate")
        self.download = treasury.start()
        self.addCleanup(treasury.stop)
        self.download.side_effect = getTreasuryRate
        self.app = RoiWindow(root, self.directory, None, lambda: None)
        with patch("tkinter.messagebox.askyesno", return_value=True):
            self.app.exampleProject()

    def waitFor(self, condition):
        deadline = time.monotonic() + 3
        while not condition() and time.monotonic() < deadline:
            self.app.root.update()
            time.sleep(0.01)
        self.assertTrue(condition(), "The Treasury update did not reach the expected state.")

    def startUpdate(self, response):
        """Keep the network worker busy while the main thread continues using the form."""
        started, release = Event(), Event()
        self.addCleanup(release.set)

        def download(folder, asOf):
            started.set()
            if not release.wait(timeout=5):
                raise AssertionError("The main window stopped responding during the download.")
            if isinstance(response, Exception):
                raise response
            return response

        self.download.side_effect = download
        self.waitFor(started.is_set)
        return release

    def finishUpdate(self, release):
        release.set()
        self.waitFor(lambda: self.app.refreshTimer is None)
        self.assertTrue(self.app.refreshButton.instate(["!disabled"]))
        self.download.assert_called_once_with(self.directory, date.today())

    def testStartupFetchesOnceAndAppliesPublishedYield(self):
        app = self.app
        quote = TreasuryQuote(date.today(), 3.85)
        release = self.startUpdate(quote)
        app.refreshButton.invoke()
        self.assertTrue(app.calculate(), app.status.get())
        self.finishUpdate(release)
        self.assertEqual(app.activeQuote(), quote)
        self.assertTrue(app.calculate(), app.status.get())
        self.assertAlmostEqual(app.lastRun["loanRate"], 5.85)

    def testOfflineStartupKeepsCachedQuoteAndCalculation(self):
        app = self.app
        cached = app.activeQuote()
        release = self.startUpdate(ValueError("Treasury is offline."))
        self.assertTrue(app.calculate(), app.status.get())
        run = app.lastRun
        self.finishUpdate(release)
        self.assertEqual(app.activeQuote(), cached)
        self.assertIs(app.lastRun, run)

    def testUnchangedStartupQuoteKeepsDisplayedResult(self):
        app = self.app
        release = self.startUpdate(app.activeQuote())
        self.assertTrue(app.calculate(), app.status.get())
        run = app.lastRun
        self.finishUpdate(release)
        self.assertIs(app.lastRun, run)

    def testLoadingSavedProjectDuringStartupKeepsPinnedQuote(self):
        app = self.app
        saved = app.projectState()
        saved.update(treasuryDate=date.today().isoformat(), treasuryRate=3.5)
        release = self.startUpdate(TreasuryQuote(date.today(), 4.2))
        app.applyState(saved, [], "")
        self.assertTrue(app.calculate(), app.status.get())
        self.finishUpdate(release)
        self.assertEqual(app.activeQuote().rate, 3.5)
        self.assertEqual(app.lastRun["loanRate"], 5.5)

    def testProjectRestoredBeforeFirstIdleKeepsItsQuote(self):
        app = self.app
        saved = app.projectState()
        historicalYear = date.today().year - 1
        saved.update(year=str(historicalYear), treasuryDate=f"{historicalYear - 1}-12-31", treasuryRate=3.25)
        app.applyState(saved, [], "")
        release = self.startUpdate(TreasuryQuote(date.today(), 4.2))
        self.finishUpdate(release)
        self.assertEqual(app.activeQuote().rate, 3.25)

    def testLenderOverrideDuringStartupRemainsInEffect(self):
        app = self.app
        release = self.startUpdate(TreasuryQuote(date.today(), 4.2))
        app.vars["loanRate"].set("7.25")
        self.assertTrue(app.calculate(), app.status.get())
        self.finishUpdate(release)
        self.assertEqual(app.vars["loanRate"].get(), "7.25")
        self.assertTrue(app.calculate(), app.status.get())
        self.assertEqual(app.lastRun["loanRate"], 7.25)

    def testDailyUpdatesWhileOpenPriceNewWorkAndPreserveSavedWork(self):
        app = self.app
        today = date.today()
        app.vars["year"].set(str(today.year + 1))
        self.finishUpdate(self.startUpdate(TreasuryQuote(today, 3.85)))
        with patch("pricing.roiWindow.date", wraps=date) as clock:
            clock.today.return_value = today
            for day, freshRate, saved in ((1, 4.25, False), (2, 4.50, True)):
                with self.subTest(day=day):
                    if saved:
                        app.applyState(app.projectState(), [], "")
                    nextDate = today + timedelta(days=day)
                    self.download.reset_mock()
                    self.download.side_effect = None
                    self.download.return_value = TreasuryQuote(nextDate, freshRate)
                    clock.today.return_value = nextDate
                    app.dailyTreasuryCheck()
                    self.waitFor(lambda: self.download.called and app.refreshTimer is None)
                    self.download.assert_called_once_with(self.directory, nextDate)
                    self.assertEqual(app.activeQuote().rate, 4.25)

    def testCountyInputsAndDesignRemainLocal(self):
        app = self.app
        self.assertTrue(app.calculate(), app.status.get())
        build = app.map.design.get()
        app.vars["roomRange"].set("95")
        self.assertTrue(app.calculate(), app.status.get())
        self.assertEqual(len(app.reviews), 2)
        app.map.design.set(build)
        app.map.drawTable()
        app.openCounty("Jefferson")
        self.assertEqual(app.vars["roomRange"].get(), "90")
        self.assertEqual(app.vars["allInBudget"].get(), "14000000")
        app.openCounty("Graves")
        for field in ("occupancy", "adr", "propertyTax", "landQuote"):
            self.assertEqual(app.vars[field].get(), "")

    def testMapCanShowLocalTaxesBeforeRevenueInputs(self):
        app = self.app
        (self.directory / "Kentucky_property_tax_rates.csv").write_text(
            "county,year,kind,name,realRate,tangibleRate,source\n"
            "Graves,2025,state,State,10,45,source\n"
            "Graves,2025,county,County,12,13,source\n"
            "Graves,2025,school,General Graves County,60,70,source\n",
            encoding="utf-8",
        )
        app.vars["propertyTax"].set("42000")
        app.vars["landQuote"].set("350000")
        app.vars["occupancy"].set("")
        app.vars["adr"].set("")
        outlooks = app.countyOutlooks()
        self.assertEqual(outlooks["Jefferson"]["propertyTax"], 42000)
        self.assertEqual(outlooks["Jefferson"]["land"], 350000)
        self.assertIsNone(outlooks["Graves"]["land"])
        self.assertGreater(outlooks["Graves"]["propertyTax"], 42000)
        self.assertGreater(outlooks["Graves"]["realRate"], 0)

    def testLoanPreviewMatchesReportAtBothLoanSizes(self):
        app = self.app
        self.assertIsNone(app.number("loanAmount"))
        app.vars["loanRate"].set("7.25")
        for text, principal, interest, payment in (
            ("1,060,000", 1060000, 76338.30, 7661.75),
            ("10.6m", 10600000, 763383.00, 76617.53),
        ):
            app.vars["loanAmount"].set(text)
            self.assertIn(f"${principal:,}", app.loanSummary.get())
            self.assertIn(f"${payment:,.2f}", app.loanSummary.get())
            self.assertIn("uses your lender rate of 7.25%", app.treasurySummary.get())
            self.assertTrue(app.calculate(), app.status.get())
            result = app.lastRun
            self.assertAlmostEqual(result["interest"], interest, places=2)
            self.assertAlmostEqual(result["monthlyLoanPayment"], payment, places=2)
            self.assertEqual(result["openingLoan"], principal)
            self.assertAlmostEqual(
                result["accountingProfit"],
                result["noiBeforeReserve"] - interest - result["depreciation"],
                delta=0.01,
            )
            self.assertIn(f"${principal:,}", app.results.get("1.0", "end"))

    def testAutomaticFinancingAndBalloon(self):
        app = self.app
        self.assertTrue(app.calculate(), app.status.get())
        self.assertEqual(app.lastRun["openingLoan"], 11_200_000)
        self.assertEqual(app.lastRun["equity"], 2_800_000)
        self.assertIn("$11,200,000", app.loanSummary.get())
        self.assertIn("$15 of every $100", app.franchiseSummary.get())
        self.assertAlmostEqual(app.lastRun["loanRate"], app.activeQuote().rate + 2)
        self.assertIn("before maturity", app.loanSummary.get())
        app.vars["ownerEquityPct"].set("35")
        app.vars["holdYears"].set("10")
        app.vars["balloonYears"].set("5")
        app.vars["refinanceRate"].set("8")
        self.assertTrue(app.calculate(), app.status.get())
        self.assertEqual(app.lastRun["openingLoan"], 9_100_000)
        self.assertIn("refinances that balance at 8%", app.loanSummary.get())
        app.vars["allInBudget"].set("13500000")
        app.showOutlook(summaryOnly=True)
        self.assertTrue(app.calculate(), app.status.get())
        self.assertEqual(app.financeCost, 13_500_000)
        self.assertEqual(app.financeCost, app.lastRun["totalCost"])
        self.assertAlmostEqual(app.lastRun["openingLoan"], app.financeCost * 0.65)
        self.assertIn(f"${app.lastRun['openingLoan']:,.0f}", app.loanSummary.get())
        app.vars["loanAmount"].set("0")
        self.assertTrue(app.calculate(), app.status.get())
        self.assertEqual(app.lastRun["equity"], app.financeCost)
        self.assertEqual(app.lastRun["openingLoan"], 0)
        self.assertIn("All equity", app.loanSummary.get())

    def testTreasuryUpdateRepricesAndHistoricalProjectSelectsEarlierQuote(self):
        app = self.app
        quote = TreasuryQuote(date.today(), 3.75)
        self.assertTrue(app.calculate(), app.status.get())
        with patch("pricing.roiWindow.refreshTreasuryRate", return_value=quote):
            app.refreshTreasury()
            deadline = time.monotonic() + 3
            while app.refreshTimer is not None and time.monotonic() < deadline:
                app.root.update()
                time.sleep(0.01)
        self.assertIsNone(app.refreshTimer)
        self.assertIsNone(app.lastRun)
        self.assertEqual(app.projectState()["treasuryRate"], 3.75)
        self.assertTrue(app.calculate(), app.status.get())
        self.assertEqual(app.lastRun["loanRate"], 5.75)
        priorYear = date.today().year - 1
        app.vars["year"].set(priorYear)
        self.assertEqual(app.benchmarkDate(), date(priorYear, 1, 1))
        historical = TreasuryQuote(date(priorYear - 1, 12, 31), 3.12)
        with patch("pricing.roiWindow.getTreasuryRate", return_value=historical) as lookup:
            self.assertEqual(app.activeQuote(), historical)
        lookup.assert_called_once_with(app.directory, date(priorYear, 1, 1))

    def testRestoresDatedQuoteAndLegacyLoans(self):
        app = self.app
        saved = app.projectState()
        saved.update(treasuryDate="2025-10-30", treasuryRate=3.50)
        app.applyState(saved, [], "")
        self.assertTrue(app.calculate(), app.status.get())
        self.assertEqual(app.lastRun["loanRate"], 5.5)
        self.assertEqual(app.projectState()["treasuryDate"], "2025-10-30")
        self.assertIn("2025", app.treasurySummary.get())
        for key in ("ownerEquityPct", "balloonYears", "refinanceRate", "treasuryDate", "treasuryRate"):
            del saved[key]
        saved.update(loanAmount="10,600,000", loanRate="7.25")
        app.applyState(saved, [], "")
        self.assertTrue(app.calculate(), app.status.get())
        self.assertEqual(app.lastRun["openingLoan"], 10_600_000)
        self.assertEqual(app.lastRun["balloonYears"], 0)
        self.assertEqual(app.lastRun["loanRate"], 7.25)
        saved["loanAmount"] = ""
        app.applyState(saved, [], "")
        self.assertTrue(app.calculate(), app.status.get())
        self.assertEqual(app.lastRun["openingLoan"], 0)
        self.assertIn("All equity", app.loanSummary.get())

    def testBadSaveFilePreservesOpenResults(self):
        app = self.app
        self.assertTrue(app.calculate(), app.status.get())
        before = dict(app.reviews)
        report = app.results.get("1.0", "end-1c")
        project = dict(next(iter(before.values()))["state"])
        first = dict(project, county="Graves")
        bad = dict(project, county="Unknown")
        path = self.directory / "partial.json"
        path.write_text(json.dumps({"version": 1, "projects": [{"state": first}, {"state": bad}]}))
        with patch("tkinter.filedialog.askopenfilename", return_value=str(path)):
            app.loadReviews()
        self.assertEqual(app.reviews, before)
        self.assertEqual(app.results.get("1.0", "end-1c"), report)
        self.assertEqual(app.countyName(), "Jefferson")
        self.assertIn("Unknown county", app.status.get())

    def testHamptonFeeChangesWithRoomCountAndRespectsOwnerOverride(self):
        app = self.app
        app.vars["roomRange"].set("200")
        self.assertEqual(app.vars["initialFranchiseFee"].get(), "120000")
        app.vars["initialFranchiseFee"].set("110000")
        app.vars["roomRange"].set("225")
        self.assertEqual(app.vars["initialFranchiseFee"].get(), "110000")

    def testBuildFormAndSavedState(self):
        app = self.app
        obsolete = {"subject", "purchasePrice", "renovation", "closingCosts", "extraLand", "closureMonths"}
        self.assertFalse((obsolete | {"mode"}) & app.widgets.keys())
        reportInputs = app.projectState()
        self.assertFalse(obsolete & reportInputs.keys())
        self.assertEqual(reportInputs["mode"], "Build new")
        app.vars["roomRange"].set("82")
        app.vars["loanRate"].set("6.25")
        self.assertTrue(app.calculate(), app.status.get())
        result = app.lastRun
        path = self.directory / "build.json"
        with patch("tkinter.filedialog.asksaveasfilename", return_value=str(path)):
            app.saveReviews()
        saved = json.loads(path.read_text())
        self.assertEqual(len(saved["projects"]), 1)
        self.assertEqual(saved["projects"][0]["state"]["mode"], "Build new")
        self.assertFalse(obsolete & saved["projects"][0]["state"].keys())
        app.vars["loanRate"].set("9")
        with patch("tkinter.filedialog.askopenfilename", return_value=str(path)):
            app.loadReviews()
        self.assertEqual(app.vars["roomRange"].get(), "82")
        self.assertEqual(app.lastRun["loanRate"], 6.25)
        self.assertEqual(app.lastRun["totalCost"], result["totalCost"])
        self.assertEqual(app.lastRun["openingLoan"], result["openingLoan"])

    def testMixedFileLoadsOnlyItsBuilds(self):
        app = self.app
        legacyBuild = dict(
            app.projectState(),
            roomRange="76",
            allInBudget="14500000",
            mode="Build new",
            purchasePrice="9000000",
            renovation="42000",
        )
        acquisition = dict(legacyBuild, county="Graves", mode="Buy existing")
        path = self.directory / "legacy-mixed.json"
        original = json.dumps({"version": 1, "projects": [{"state": acquisition}, {"state": legacyBuild}]})
        path.write_text(original)
        with patch("tkinter.filedialog.askopenfilename", return_value=str(path)):
            app.loadReviews()
        self.assertEqual(app.vars["roomRange"].get(), "76")
        self.assertEqual(app.lastRun["totalCost"], 14_500_000)
        self.assertEqual([r["county"] for r in app.reviews.values()], ["Jefferson"])
        self.assertIn("skip", app.status.get().lower())
        self.assertIn("1", app.status.get())
        self.assertEqual(path.read_text(), original)

    def testCountyComparisonAcceptsBuildAssumptionsForTwoSites(self):
        app = self.app
        app.compareCounties()
        popup = next(widget for widget in app.root.winfo_children() if isinstance(widget, tk.Toplevel))

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        children = list(descendants(popup))
        table = next(widget for widget in children if isinstance(widget, tk.Text))
        self.assertEqual(table.get("1.0", "1.end"), "county,occupancy,adr,propertyTax,landQuote")
        table.insert("end", "Jefferson,68,150,100000,1300000\nGraves,62,125,75000,200000\n")
        submit = next(
            widget
            for widget in children
            if isinstance(widget, ttk.Button) and widget.cget("text") == "Calculate county rows"
        )
        submit.invoke()
        self.assertEqual({r["county"] for r in app.reviews.values()}, {"Jefferson", "Graves"})
        self.assertTrue(all(r["state"]["mode"] == "Build new" for r in app.reviews.values()))
        self.assertEqual(app.tabs.tab(app.tabs.select(), "text"), "County map")

    def testUnsupportedProjectsKeepOpenBuild(self):
        app = self.app
        self.assertTrue(app.calculate(), app.status.get())
        previous = app.projectState()
        report = app.results.get("1.0", "end-1c")
        savedReviews = dict(app.reviews)
        tab = app.tabs.select()
        for mode in ("Buy existing", "unknown", None):
            with self.subTest(mode=mode):
                unsupported = dict(previous, county="Graves", mode=mode, purchasePrice="9000000")
                if mode is None:
                    del unsupported["mode"]
                original = json.dumps({"version": 1, "projects": [{"state": unsupported}]})
                path = self.directory / "legacy.json"
                path.write_text(original)
                with patch("tkinter.filedialog.askopenfilename", return_value=str(path)):
                    app.loadReviews()
                self.assertEqual(app.projectState(), previous)
                self.assertEqual(app.reviews, savedReviews)
                self.assertEqual(app.results.get("1.0", "end-1c"), report)
                self.assertEqual(app.tabs.select(), tab)
                self.assertEqual(path.read_text(), original)
                self.assertRegex(app.status.get().lower(), r"could not|no .*build|unsupported|unknown")
