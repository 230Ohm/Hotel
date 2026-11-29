import csv
from pathlib import Path
import tempfile
import tkinter as tk
import unittest
from unittest.mock import Mock

from historyInfo.hotelCatalog import REGIONAL_GROUPS, WEBSITE_CHECKS, readCatalogRecords, saveCatalogRecord
from historyInfo.manualHotels import readManualHotel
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

    def testOfflineWebsiteSummariesIncludeStatusAndPreferManualMeasurements(self):
        self.editor.window.destroy()
        fields = "source_id site_id county hotel_name street status source as_of checked_on rooms sqft size_scope note source_url summary_rooms summary_sqft"
        self.writeCsv(WEBSITE_CHECKS, fields, [
            ["web-a", "A", "Jefferson", "River Hotel", "45 Main", "operator", "River Hotel", "", "2026-11-28",
             "110", "45100", "whole hotel", "Confirmed by the property.", "https://example.com/river", "", ""],
            ["summary-a", "A", "Jefferson", "River Hotel", "45 Main", "Audit summary", "Kentucky hotel website audit",
             "", "2026-11-28", "", "", "", "Hotel listed by the operator.", "", "110 (operator)", "45,100 (build)"],
            ["summary-b", "B", "Jefferson", "Hill Hotel", "81 River", "Audit summary", "Kentucky hotel website audit",
             "", "2026-11-28", "", "", "closed", "Closure documented in 2025.", "", "", ""],
        ])
        editor = self.openEditor()
        self.assertEqual(editor.matches.item("A", "values")[-2:], ("110 (operator)", "45,100 (build)"))
        self.assertEqual(editor.matches.item("B", "values")[-2:], ("—", "—"))
        self.selectHotel(editor, "B")
        self.assertIn("Closure documented in 2025.", editor.sizeSummary.get())
        self.assertEqual(editor.profile["rooms"].get(), "")
        self.selectHotel(editor, "A")
        self.assertIn("Hotel listed by the operator.", editor.sizeSummary.get())
        i = next(i for i, r in enumerate(editor.catalogRows) if r["id"] == "web-a")
        summary = editor.catalogTree.item(str(i), "values")
        self.assertEqual(summary[:3], ("Operator", "River Hotel", "2026-11-28"))
        self.assertEqual(summary[-2:], ("110", "45,100 (whole hotel)"))
        editor.profile["rooms"].set("120")
        self.assertTrue(editor.saveProfile(), editor.status.get())
        editor.window.destroy()
        (self.directory / WEBSITE_CHECKS).unlink()
        reopened = self.openEditor()
        self.selectHotel(reopened)
        self.assertEqual(reopened.matches.item("A", "values")[-2:], ("120", "45,100 (build)"))
        self.assertIn("Hotel listed by the operator.", reopened.sizeSummary.get())
        reopened.websiteSummaries["B"].update(size_scope="rooms_conflict", summary_sqft="48,000 (2024 build)")
        self.assertEqual(reopened.displaySize("B"), ("", "48,000 (2024 build)"))

    def testWebsiteCorrectionRefreshesBothDimensionsAndSurvivesOfflineReopen(self):
        self.editor.window.destroy()
        fields = "source_id site_id county status source as_of rooms sqft size_scope note summary_rooms summary_sqft"
        self.writeCsv(WEBSITE_CHECKS, fields, [
            ["web-a", "A", "Jefferson", "operator", "River Hotel", "2025", "110", "45100", "whole hotel", "", "", ""],
            ["older-a", "A", "Jefferson", "booking", "Travel listing", "2025", "100", "", "", "", "", ""],
            ["summary-a", "A", "Jefferson", "Audit summary", "Kentucky hotel website audit", "2025", "", "", "",
             "Operator lists hotel.", "110 (operator 2025)", "45,100 (whole hotel 2025)"],
            ["web-b", "B", "Jefferson", "operator", "Hill Hotel", "2025", "87", "", "", "", "", ""],
            ["summary-b", "B", "Jefferson", "Audit summary", "Kentucky hotel website audit", "2025", "", "", "",
             "", "87 (operator 2025)", ""],
        ])
        editor = self.openEditor()
        self.selectHotel(editor)
        index = next(i for i, row in enumerate(editor.catalogRows) if row["id"] == "web-a")
        editor.catalogTree.selection_set(str(index))
        check = editor.openCatalogRecord()
        for field, number in [("rooms", "125"), ("sqft", "46000")]:
            check.showField(field)
            check.value.delete("1.0", "end")
            check.value.insert("1.0", number)
            self.assertTrue(check.saveField(), check.status.get())
        check.close()
        for offline in (False, True):
            if offline:
                editor.window.destroy()
                (self.directory / WEBSITE_CHECKS).unlink()
                editor = self.openEditor()
                self.selectHotel(editor)
            rooms, area = editor.matches.item("A", "values")[-2:]
            self.assertEqual((rooms, area), ("125 (operator 2025)", "46,000 (whole hotel 2025)"))
            self.assertIn(rooms, editor.sizeSummary.get())
            self.assertIn(area, editor.sizeSummary.get())
            self.assertEqual(editor.matches.item("B", "values")[-2], "87 (operator 2025)")
        index = next(i for i, row in enumerate(editor.catalogRows) if row["id"] == "summary-a")
        self.assertEqual(editor.catalogTree.item(str(index), "values")[0], "Dated audit summary")
        editor.catalogTree.selection_set(str(index))
        snapshot = editor.openCatalogRecord()
        snapshot.showField("summary_sqft")
        self.assertTrue(snapshot.saveButton.instate(["disabled"]))
        with self.assertRaisesRegex(ValueError, "dated audit summary is read-only"):
            saveCatalogRecord(self.directory, snapshot.record, {"summary_sqft": "46,000 (whole hotel 2025)"})
        snapshot.close()

    def testConflictingWebsiteCorrectionDoesNotSelectTheDirectoryCount(self):
        self.editor.window.destroy()
        self.writeCsv(WEBSITE_CHECKS, "source_id site_id county status source rooms summary_rooms", [
            ["first", "A", "Jefferson", "operator", "Operator one", "110", ""],
            ["second", "A", "Jefferson", "operator", "Operator two", "110", ""],
            ["summary", "A", "Jefferson", "Audit summary", "Kentucky hotel website audit", "", "110 (operator)"],
        ])
        editor = self.openEditor()
        self.selectHotel(editor)
        index = next(i for i, row in enumerate(editor.catalogRows) if row["id"] == "first")
        editor.catalogTree.selection_set(str(index))
        check = editor.openCatalogRecord()
        check.showField("rooms")
        check.value.delete("1.0", "end")
        check.value.insert("1.0", "125")
        self.assertTrue(check.saveField(), check.status.get())
        self.assertEqual(editor.matches.item("A", "values")[-2], "—")
        self.assertIn("Corrected website sources disagree on room counts.", editor.sizeSummary.get())
        check.close()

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

    def testCurrentDimensionsAndDatedDimensionsSurviveReopeningIndependently(self):
        editor = self.editor
        self.assertEqual(tuple(editor.matches["columns"]), ("Hotel", "County", "Rooms", "Area (sq ft)"))
        self.selectHotel(editor, "B")
        self.assertEqual(editor.matches.item("B", "values")[-2:], ("75", "—"))
        self.assertIn("Unknown", editor.sizeSummary.get())

        self.selectHotel(editor)
        self.assertEqual(editor.profile["sqft"].get(), "")
        saleIndex = next(i for i, row in enumerate(editor.catalogRows)
                         if row["source"] == "Kentucky_property_values.csv")
        self.assertEqual(editor.catalogTree.item(str(saleIndex), "values")[-2:], ("96", "45,000"))

        editor.profile["rooms"].set("108")
        editor.profile["sqft"].set("52,000")
        self.assertTrue(editor.saveProfile(), editor.status.get())
        editor.fill(editor.entry, dict(kind="Closed sale", scope="Hotel only",
                                       period="2008-04-09", amount="1200000", rooms="80", sqft="41,500",
                                       sourceNote="Closing package, building schedule"))
        self.assertTrue(editor.saveEntry(), editor.status.get())
        editor.window.destroy()
        reopened = self.openEditor()
        self.selectHotel(reopened)
        self.assertEqual(reopened.matches.item("A", "values")[-2:], ("108", "52,000"))
        self.assertIn("108", reopened.sizeSummary.get())
        self.assertIn("52,000", reopened.sizeSummary.get())
        self.assertEqual(reopened.profile["rooms"].get(), "108")
        self.assertEqual(reopened.profile["sqft"].get().replace(",", ""), "52000")
        entryId, = reopened.history.get_children()
        self.assertEqual(reopened.history.item(entryId, "values")[-2:], ("80", "41,500"))
        saleIndex = next(i for i, row in enumerate(reopened.catalogRows)
                         if row["source"] == "Kentucky_property_values.csv")
        self.assertEqual(reopened.catalogTree.item(str(saleIndex), "values")[-2:], ("96", "45,000"))

    def testDatedSaleAreaAppearsWithoutBecomingACurrentMeasurement(self):
        editor = self.editor
        self.selectHotel(editor, "B")
        editor.fill(editor.entry, dict(kind="Closed sale", scope="Hotel only", period="2019-07-22",
                                       amount="2500000", sqft="48,750", sourceNote="Sale survey"))
        self.assertTrue(editor.saveEntry(), editor.status.get())
        self.assertEqual(editor.profile["sqft"].get(), "")
        for text in (editor.matches.item("B", "values")[-1], editor.sizeSummary.get()):
            self.assertIn("48,750", text)
            self.assertIn("2019", text)

        editor.profile["notes"].insert("1.0", "Contact front desk for parking information.")
        self.assertTrue(editor.saveProfile(), editor.status.get())
        saved = readManualHotel(self.directory, "B")
        self.assertEqual(saved["notes"], "Contact front desk for parking information.")
        self.assertIsNone(saved["rooms"])
        self.assertIsNone(saved["sqft"])
        self.assertEqual(editor.matches.item("B", "values")[-2], "75")

        editor.profile["sqft"].set("50,000")
        self.assertTrue(editor.saveProfile(), editor.status.get())
        self.assertEqual(editor.matches.item("B", "values")[-1], "50,000")
        self.assertNotIn("48,750", editor.sizeSummary.get())
        editor.profile["sqft"].set("")
        self.assertTrue(editor.saveProfile(), editor.status.get())
        editor.window.destroy()
        reopened = self.openEditor()
        self.selectHotel(reopened, "B")
        self.assertEqual(reopened.profile["sqft"].get(), "")
        for text in (reopened.matches.item("B", "values")[-1], reopened.sizeSummary.get()):
            self.assertIn("48,750", text)
            self.assertIn("2019", text)

    def testCorrectedListedRoomsRefreshWithoutBorrowingAnotherHotelsArea(self):
        editor = self.editor
        self.selectHotel(editor, "B")
        directoryRecord = self.openRecord(editor, "Kentucky_hotel_directory.csv")
        directoryRecord.showField("listed_rooms")
        directoryRecord.value.delete("1.0", "end")
        directoryRecord.value.insert("1.0", "89")
        self.assertTrue(directoryRecord.saveField(), directoryRecord.status.get())
        directoryRecord.close()
        self.assertEqual(editor.matches.item("B", "values")[-2:], ("89", "—"))
        self.assertIn("89", editor.sizeSummary.get())
        self.assertIn("Unknown", editor.sizeSummary.get())
        self.assertEqual(editor.profile["sqft"].get(), "")

    def testBrowseFilterAndEditLaterPageOfCountyRates(self):
        self.editor.window.destroy()
        rows = [["Graves", "2025", f"rate{i}", "school", f"School district {i}", "23.4", "40", "2025 tax book", ""]
                for i in range(125)]
        rows.append(["Jefferson", "2024", "metro", "county", "Louisville Metro", "15", "18", "2024 tax book", ""])
        self.writeCsv("Kentucky_property_tax_rates.csv", "county year id kind name realRate tangibleRate source notes", rows)
        editor = self.openEditor()
        label, groupId = next(group for group in REGIONAL_GROUPS if group[1].endswith("Kentucky_property_tax_rates.csv"))
        editor.showCatalogGroup(groupId, label)
        self.assertNotIn("#all", editor.catalogTree["displaycolumns"])
        self.assertNotIn("Rooms", editor.catalogTree["displaycolumns"])
        self.assertNotIn("Area (sq ft)", editor.catalogTree["displaycolumns"])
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
