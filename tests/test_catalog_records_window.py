import csv
from pathlib import Path
import tempfile
import tkinter as tk
import unittest
from unittest.mock import Mock

from historyInfo.hotelCatalog import REGIONAL_GROUPS, readCatalogRecords
from pricing.hotelRecordsWindow import HotelRecordsWindow


class CatalogEditorTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.directory = Path(folder.name)
        self.writeCsv("Kentucky_120_county_comparison.csv", "county_fips county tourism_region_2025",
                      [["21111", "Jefferson", "Metro"]])
        self.writeCsv("Kentucky_hotel_directory.csv",
                      "site_id county_fips county listed_name street city zip5 other_listed_names listed_rooms",
                      [["A", "21111", "Jefferson", "River Hotel", "45 Main", "Louisville", "40202", "Wharf Inn", "96"],
                       ["B", "21111", "Jefferson", "Hill Hotel", "81 River", "Louisville", "40203", "", "75"]])
        self.writeCsv("Kentucky_property_values.csv",
                      "event_id site_id county county_fips property_or_report_label street period_or_date kind "
                      "sale_price_usd estimated_sale_usd appraisal_usd rooms_at_event reported_building_sqft "
                      "source_url price_basis note",
                      [["E1", "A", "Jefferson", "21111", "River Hotel", "45 Main", "2020-09-01",
                        "Reported sale", "3750000", "", "", "96", "45000", "", "Deed", "Deed book 101"]])
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(self.root.destroy)
        self.root.withdraw()
        self.changed = Mock()
        self.editor = self.openEditor()

    def writeCsv(self, filename, keys, rows):
        with (self.directory / filename).open("w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(keys.split())
            writer.writerows(rows)

    def openEditor(self):
        editor = HotelRecordsWindow(self.root, self.directory, ["Jefferson"], None, self.changed)
        editor.window.withdraw()
        return editor

    def selectHotel(self, editor, siteId="A"):
        editor.matches.selection_set(siteId)
        editor.selectListedHotel()

    def openRecord(self, editor, source):
        i = next(i for i, row in enumerate(editor.catalogRows) if row["source"] == source)
        item = str(i)
        editor.catalogTree.selection_set(item)
        return editor.openCatalogRecord()

    def testBrowseThenCorrectExistingSaleAndReopen(self):
        editor = self.editor
        self.assertEqual(set(editor.matches.get_children()), {"A", "B"}, editor.status.get())
        editor.search.set("Wharf")
        self.assertEqual(editor.matches.get_children(), ("A",))
        self.selectHotel(editor)
        self.assertEqual(editor.pages.select(), str(editor.recordsPage))
        sale = self.openRecord(editor, "Kentucky_property_values.csv")
        sale.showField("sale_price_usd")
        self.assertEqual(sale.value.get("1.0", "end-1c"), "3750000")
        sale.value.delete("1.0", "end")
        sale.value.insert("1.0", "3950000")
        self.assertTrue(sale.saveField(), sale.status.get())
        self.assertIn("$3,750,000", sale.original.get())
        self.changed.assert_called_once()
        sale.close()
        editor.window.destroy()
        reopened = self.openEditor()
        self.selectHotel(reopened)
        sale = self.openRecord(reopened, "Kentucky_property_values.csv")
        sale.showField("sale_price_usd")
        self.assertEqual(sale.value.get("1.0", "end-1c"), "3950000")
        self.assertIn("$3,750,000", sale.original.get())
        self.assertEqual(sale.record["values"]["note"], "Deed book 101")
        sale.showField("event_id")
        self.assertTrue(sale.saveButton.instate(["disabled"]))
        sale.close()

    def testDirectoryEditRefreshesNameAndUnmatchedIsSeparate(self):
        editor = self.editor
        self.selectHotel(editor)
        window = self.openRecord(editor, "Kentucky_hotel_directory.csv")
        window.showField("listed_name")
        window.value.delete("1.0", "end")
        window.value.insert("1.0", "Riverfront Hotel")
        self.assertTrue(window.saveField(), window.status.get())
        self.assertEqual(editor.matches.item("A", "values")[0], "Riverfront Hotel")
        window.close()
        editor.showCatalogGroup(None, "Unmatched hotel records")
        self.assertIsNone(editor.siteId)
        self.assertEqual(editor.catalogRows, readCatalogRecords(self.directory, None))
        self.assertEqual(editor.pages.tab(editor.eventsPage, "state"), "disabled")
        self.selectHotel(editor)
        self.assertEqual(editor.pages.tab(editor.eventsPage, "state"), "normal")
        self.assertEqual(editor.profile["name"].get(), "Riverfront Hotel")

    def testBrowseFilterAndEditLaterPageOfCountyRates(self):
        self.editor.window.destroy()
        rows = [["Graves", "2025", f"rate{i}", "school", f"School district {i}", "23.4", "40", "2025 tax book", ""]
                for i in range(125)]
        rows.append(["Jefferson", "2024", "metro", "county", "Louisville Metro", "15", "18", "2024 tax book", ""])
        self.writeCsv("Kentucky_property_tax_rates.csv", "county year id kind name realRate tangibleRate source notes", rows)
        editor = self.openEditor()
        label, groupId = next(group for group in REGIONAL_GROUPS if group[1].endswith("Kentucky_property_tax_rates.csv"))
        editor.showCatalogGroup(groupId, label)
        self.assertEqual(len(editor.catalogTree.get_children()), 100)
        self.assertIn("126", editor.catalogCount.get())
        editor.nextPage.invoke()
        self.assertEqual(len(editor.catalogTree.get_children()), 26)
        editor.catalogTree.selection_set(editor.catalogTree.get_children()[-1])
        window = editor.openCatalogRecord()
        window.showField("realRate")
        window.value.delete("1.0", "end")
        window.value.insert("1.0", "26.5")
        self.assertTrue(window.saveField(), window.status.get())
        self.assertEqual(editor.catalogStart, 100)
        self.assertEqual(window.record["values"]["realRate"], "26.5")
        window.close()
        editor.catalogPlace.set("Jefferson")
        editor.filterCatalogRecords()
        self.assertEqual(len(editor.catalogTree.get_children()), 1)
        self.assertIn("Jefferson", editor.catalogTree.item(editor.catalogTree.get_children()[0], "values"))
        editor.catalogPlace.set("All locations")
        editor.catalogQuery.set("Graves district 124")
        self.assertEqual(len(editor.catalogTree.get_children()), 1)

    def testReopeningStaleListFetchesLatestSavedField(self):
        first = self.editor
        second = self.openEditor()
        for editor in (first, second):
            self.selectHotel(editor)
        update = self.openRecord(first, "Kentucky_property_values.csv")
        update.showField("sale_price_usd")
        update.value.delete("1.0", "end")
        update.value.insert("1.0", "3950000")
        self.assertTrue(update.saveField(), update.status.get())
        update.close()
        fresh = self.openRecord(second, "Kentucky_property_values.csv")
        self.assertEqual(fresh.record["values"]["sale_price_usd"], "3950000")
        fresh.close()
