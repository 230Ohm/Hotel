import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import tkinter as tk
from unittest.mock import Mock, patch

from classifier.storage import connect
from historyInfo.manualHotels import listManualHotels, readManualHotel
from pricing.roiWindow import RoiWindow


class HotelRecordWindowTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.directory = Path(folder.name)
        (self.directory / "Kentucky_120_county_comparison.csv").write_text(
            "county,county_fips\nJefferson,21111\n", encoding="utf-8"
        )
        with closing(connect(self.directory / "hotels.sqlite3")) as db, db:
            db.execute("INSERT INTO counties VALUES ('21111','Jefferson','Metro')")
            db.execute(
                "INSERT INTO sites(site_id,fips,name,street,city,zip5) "
                "VALUES('example','21111','Example Hotel','123 Main St','Louisville','40202')"
            )
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(self.root.destroy)
        self.root.withdraw()
        self.changed = Mock()
        self.service = Mock()
        self.service.findHotels.return_value = [
            dict(
                id="example",
                name="Example Hotel",
                county="Jefferson",
                street="123 Main St",
                city="Louisville",
            )
        ]
        self.app = RoiWindow(self.root, self.directory, self.service, lambda: None, self.changed)
        self.form = self.app.openHotelRecords()
        self.form.window.withdraw()

    def record(self, **fields):
        self.form.fill(self.form.entry, dict(kind="Completed construction", scope="Hotel only", **fields))
        self.assertTrue(self.form.saveEntry(), self.form.status.get())

    def testSaveProfileConstructionAndTwoSalesAndCorrectOne(self):
        form = self.form
        form.fill(form.profile, dict(name="New Hotel", county="Jefferson", street="127 Main St", rooms="64"))
        self.assertTrue(form.saveProfile(), form.status.get())
        self.assertEqual(len(listManualHotels(self.directory)), 1)
        self.record(
            period="2010", amount="$4,000,000", sourceNote="Owner final cost ledger, page 9", sqft="35,000"
        )
        for year, amount in [("2015-07", "5,000,000"), ("2019-05-02", "7,600,000")]:
            form.fill(
                form.entry,
                dict(
                    kind="Closed sale",
                    scope="Hotel only",
                    period=year,
                    amount=amount,
                    sourceNote="Jefferson County closing statement",
                ),
            )
            self.assertTrue(form.saveEntry(), form.status.get())
        siteId = form.siteId
        self.assertEqual(len(form.history.get_children()), 3)
        form.history.selection_set(form.history.get_children()[1])
        form.selectObservation()
        self.assertEqual(form.entry["kind"].get(), "Closed sale")
        form.entry["amount"].set("5,100,000")
        self.assertTrue(form.saveEntry(), form.status.get())
        saved = readManualHotel(self.directory, siteId)
        self.assertEqual([v["amount"] for v in saved["observations"]], [4_000_000, 5_100_000, 7_600_000])
        self.assertEqual(saved["observations"][0]["sqft"], 35000)
        self.assertEqual(saved["observations"][0]["sourceNote"], "Owner final cost ledger, page 9")
        self.assertEqual(self.changed.call_count, 5)
        form.window.destroy()
        reopened = self.app.openHotelRecords()
        reopened.matches.selection_set(siteId)
        reopened.selectListedHotel()
        self.assertEqual(len(reopened.history.get_children()), 3)

    def testDirectorySearchUsesExistingSiteAndRetainsPartialProjectScope(self):
        form = self.form
        form.search.set("main")
        form.matches.selection_set("example")
        form.selectListedHotel()
        self.assertEqual(form.profile["name"].get(), "Example Hotel")
        form.fill(
            form.entry,
            dict(
                kind="Completed construction",
                scope="Mixed project / portfolio / partial amount",
                period="2010-05",
                amount="9000000",
                sourceNote="",
            ),
        )
        self.assertFalse(form.saveEntry())
        self.assertIn("note", form.status.get().lower())
        self.assertFalse(listManualHotels(self.directory))
        form.entry["sourceNote"].insert("1.0", "Mixed development accounts, schedule 2")
        self.assertTrue(form.saveEntry(), form.status.get())
        self.assertEqual(form.siteId, "example")
        self.assertEqual(form.hotel["observations"][0]["scope"], "mixed_project")
        self.app.showText = Mock()
        self.app.showPermits()
        summary = "\n".join(self.app.showText.call_args.args[1])
        self.assertIn("Mixed development accounts, schedule 2", summary)
        self.assertIn("reference only", summary)

    def testBundledExampleIsAddedOnlyWhenRequested(self):
        case = Mock()
        case.hasExample.side_effect = [False, True]
        case.caseReport.return_value = ["Recorded sale amount from local data"]
        with patch.dict("sys.modules", {"pricing.caseStudy": case}):
            window = self.form.showCaseStudy()
            case.installExample.assert_not_called()
            button = next(w for w in window.winfo_children() if w.winfo_class() == "TButton")
            button.invoke()
            case.installExample.assert_called_once_with(self.directory)
            case.caseReport.assert_called_once_with(self.directory)
            self.changed.assert_called_once()
            self.assertFalse(button.winfo_manager())
