from contextlib import closing
from pathlib import Path
import tempfile
import unittest

from classifier import storage
from historyInfo import hotelCatalog as catalog
from historyInfo import manualHotels
from historyInfo.hotelDimensions import datedCatalogObservation, listDatedHotelDimensions, recordDimensions
from historyInfo.localSaleRecords import LOCAL_SALES


class HotelDimensionTests(unittest.TestCase):
    def dimensions(self, source, **values):
        return recordDimensions({"source": source, "values": values})

    def testEffectiveDirectoryFieldAndConflictingListings(self):
        record = {"source": catalog.DIRECTORY, "values": {"listed_rooms": "75"},
                  "original": {"listed_rooms": "80"}}
        self.assertEqual(recordDimensions(record), ("75", ""))
        self.assertEqual(self.dimensions(catalog.SOURCE_ROWS, listed_rooms="61 | 51"),
                         ("61 / 51 (listings differ)", ""))

    def testMixedProjectAreaAndLaterAssessmentKeepTheirScope(self):
        self.assertEqual(self.dimensions(catalog.EVENTS, rooms_at_event="156",
            reported_building_sqft="93193", note="Includes parking and adjacent lease space.",
            later_assessor_building_sqft="95000", later_area_tax_year="2027"),
            ("156", "93,193 (mixed project) / 95,000 (tax 2027)"))
        self.assertEqual(self.dimensions(catalog.AREAS, sqft="93,193",
            area_scope="Hotel, parking and adjacent commercial space"),
            ("", "93,193 (Hotel, parking and adjacent commercial space)"))

    def testCombinedProjectRoomCountAndArea(self):
        self.assertEqual(self.dimensions(catalog.PROJECTS, hotel_name="Hotel Distil / Moxy",
            rooms="315", documented_area_sqft="200000"),
            ("315 (combined hotels)", "200,000 (combined hotels)"))

    def testCompletedProjectAreaUsesItsReviewedScope(self):
        row = dict(opening_period="2023", opening_or_build_source_url="completion bulletin",
                   rooms="80", documented_area_sqft="45000", area_scope="whole hotel at completion",
                   source_note="Final measurements supersede the proposed plans.")
        self.assertEqual(datedCatalogObservation(catalog.PROJECTS, row), ("2023", "build", "80", "45000"))
        self.assertEqual(self.dimensions(catalog.PROJECTS, **row)[1], "45,000 (whole hotel at completion)")
        row["source_note"] = "Area reported by the general contractor on completion."
        for scope in ("", "project including parking"):
            self.assertIsNone(datedCatalogObservation(catalog.PROJECTS, dict(row, area_scope=scope))[3])
        del row["area_scope"]
        self.assertIsNone(datedCatalogObservation(catalog.PROJECTS, row)[3])

    def testReviewedAreaDateIsDistinctFromSaleDate(self):
        self.assertEqual(self.dimensions(catalog.SALE_AREAS, sale_period="2023-08",
            reviewed_area_sqft="19355", area_period="2017-04 listing", status="Main building only"),
            ("", "19,355 (Main building only, 2017-04 listing)"))
        self.assertEqual(self.dimensions(catalog.FAYETTE, rooms_sale_period="90", rooms_directory="94",
            building_sqft="52173"), ("90 (at sale) / 94 (directory)", "52,173"))

    def testLocalSaleAndUnknownFields(self):
        self.assertEqual(self.dimensions(LOCAL_SALES, rooms=71, sqft=60_105), ("71", "60,105"))
        for rooms, area in [(0, -100), ("eight", "nan"), (None, ""), ("10.5", "3,2")]:
            self.assertEqual(self.dimensions(LOCAL_SALES, rooms=rooms, sqft=area), ("", ""))
        self.assertEqual(self.dimensions(catalog.LAND, rooms="65", sqft="50,000"), ("", ""))

    def testResearchMenuSaleSizeAndCorrectionsSurviveReopening(self):
        with tempfile.TemporaryDirectory() as temp:
            data = Path(temp)
            with closing(storage.connect(data / "hotels.sqlite3")) as db:
                with db:
                    db.execute("INSERT INTO counties VALUES('21067','Fayette','Bluegrass')")
                eventId = storage.saveSale(db, site_id=None, fips="21067", name="Inn", street="1 Main",
                                           period="2017-06-01", price=2_000_000, sqft=32_123, source="Deed book 1")
                siteId = db.execute("SELECT site_id FROM events WHERE event_id=?", (eventId,)).fetchone()[0]
            self.assertEqual(listDatedHotelDimensions(data), {siteId: {"sqft": "32,123 (2017 sale)"}})

            sale, = catalog.readCatalogRecords(data, siteId)
            corrected = catalog.saveCatalogRecord(data, sale, {"period": "2018-05-01", "rooms": "62", "sqft": "33,210"})
            self.assertEqual(listDatedHotelDimensions(data), {
                siteId: {"rooms": "62 (2018 sale)", "sqft": "33,210 (2018 sale)"}
            })
            catalog.saveCatalogRecord(data, corrected, {"sqft": ""})
            self.assertEqual(listDatedHotelDimensions(data), {siteId: {"rooms": "62 (2018 sale)"}})

    def testDatedSiteSummaryUsesMatchingEvidenceAndPreservesConflicts(self):
        with tempfile.TemporaryDirectory() as temp:
            data = Path(temp)
            self.assertEqual(listDatedHotelDimensions(data), {})
            self.assertFalse((data / "hotels.sqlite3").exists())
            with closing(catalog.openCatalog(data, True)) as db, db:
                db.executescript(catalog.SCHEMA)
                db.execute("CREATE TABLE sites(site_id TEXT PRIMARY KEY)")
                db.executescript(manualHotels.SCHEMA)
                def insert(source, site, raw, recordId=None):
                    db.execute("INSERT INTO catalog_records VALUES(?,?,?, ?,1,1,1)",
                               (source, recordId or site, catalog.encode(raw), site))
                project = {"opening_period": "2023", "build_id": "garden-florence",
                           "opening_or_build_source_url": "https://clevelandconstruction.com/general-contracting/current-news/"
                               "cleveland-construction-completes-construction-of-new-hilton-garden-inn-in-florence-kentucky/",
                           "rooms": "123", "documented_area_sqft": "77292"}
                insert(catalog.PROJECTS, "florence", project)
                insert(catalog.PROJECTS, "mixed", dict(project, build_id="unrelated",
                    documented_area_sqft="93193", source_note="Architect reports the project area."))
                insert(catalog.PROJECTS, "dual", dict(project, hotel_name="Distil / Moxy"))
                insert(catalog.SALE_AREAS, "assessment", dict(area_period="Tax year 2018", status="Later assessor only",
                                                               reviewed_area_sqft="70000", sale_period="2004"))
                insert(catalog.SALE_AREAS, "partial", dict(area_period="2017", status="Main building only",
                                                            reviewed_area_sqft="19000"))
                insert(catalog.SALES, "conflicting", dict(standalone="true", period="2018", rooms="100"))
                insert(catalog.SALES, "louisville", dict(standalone="true", period="2022-11", rooms="72"), "close")
                broker = dict(areaSource="Broker memorandum, p. 25", sqft="56568", comparisonUse="operating hotel",
                              availableBy="2024-09-07")
                insert(catalog.BRANDS, "louisville", broker, "close")
                insert(catalog.BRANDS, "louisville", dict(broker, sqft="99999"), "different-closing")
                for site, period, rooms, area, scope in (
                    ("conflicting", "2018-06", 101, 22000, "hotel"),
                    ("mixed", "2024", 200, 93193, "mixed_project"),
                    ("florence", "2010", 75, 40000, "hotel"),
                ):
                    db.execute("INSERT INTO sites VALUES(?)", (site,))
                    db.execute("INSERT INTO manual_hotel_profiles VALUES(?,?, '', '',NULL,NULL,'','2018')",
                               (site, site))
                    db.execute("""INSERT INTO manual_hotel_facts
                                  (site_id,kind,period,amount,scope,source_note,available_by,rooms,sqft)
                                  VALUES(?,'sale',?,1,?,'deed','2024-01-01',?,?)""", (site, period, scope, rooms, area))
                db.execute("INSERT INTO catalog_corrections VALUES(?,?,2,'2024-01-01',?)",
                           (catalog.PROJECTS, "florence", catalog.encode({"rooms": "125"})))
            self.assertEqual(listDatedHotelDimensions(data), {
                "florence": {"rooms": "125 (2023 build)", "sqft": "77,292 (2023 build)"},
                "conflicting": {"sqft": "22,000 (2018 sale)"},
                "assessment": {"sqft": "70,000 (2018 assessment)"},
                "mixed": {"rooms": "123 (2023 build)"},
                "louisville": {"rooms": "72 (2022 sale)", "sqft": "56,568 (2022 sale)"},
            })
