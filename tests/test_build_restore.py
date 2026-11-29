import json
from pathlib import Path
import tempfile
import tkinter as tk
import unittest
from unittest.mock import patch

from pricing.roiWindow import RoiWindow


class DraftRecoveryTests(unittest.TestCase):
    def testFailedMixedImportRestoresUnfinishedDraftAndItsQuote(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / "Kentucky_120_county_comparison.csv").write_text(
                "county,county_fips\nJefferson,21111\nGraves,21083\n", encoding="utf-8"
            )
            try:
                root = tk.Tk()
            except tk.TclError as exc:
                self.skipTest(f"Tk display unavailable: {exc}")
            self.addCleanup(root.destroy)
            root.withdraw()
            app = RoiWindow(root, folder, None, lambda: None)
            with patch("tkinter.messagebox.askyesno", return_value=True):
                app.exampleProject()
            original = app.projectState()
            projects = [
                {"state": dict(original, mode="Buy existing")},
                {"state": dict(original, county="Graves")},
                {"state": dict(original, county="Unknown")},
            ]
            path = folder / "mixed.json"
            path.write_text(json.dumps({"version": 1, "projects": projects}), encoding="utf-8")
            for pinned in (False, True):
                with self.subTest(pinned=pinned):
                    if pinned:
                        app.applyState(dict(original, treasuryRate=3.25), [], "")
                    self.assertTrue(app.calculate(), app.status.get())
                    reviews = dict(app.reviews)
                    quote = app.treasuryQuote, app.quoteAsOf, app.pinnedQuoteYear
                    self.assertIsNotNone(quote[0])
                    app.vars["year"].set("")
                    draft = app.projectState()
                    with patch("tkinter.filedialog.askopenfilename", return_value=str(path)):
                        app.loadReviews()
                    self.assertIn("Unknown county in saved project 3", app.status.get())
                    self.assertEqual(app.projectState(), draft)
                    self.assertEqual((app.treasuryQuote, app.quoteAsOf, app.pinnedQuoteYear), quote)
                    self.assertEqual(app.reviews, reviews)
