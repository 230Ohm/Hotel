import csv
import sqlite3
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from historyInfo import hotelCatalog as catalog


class HotelCatalogTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.directory = Path(folder.name)
        self.directoryRows = [
            dict(
                site_id="a",
                county="Jefferson",
                listed_name="Main Street Hotel",
                other_listed_names="Downtown Inn",
                street="100 Main St",
                city="Louisville",
                listed_rooms="71",
            ),
            dict(
                site_id="b",
                county="Jefferson",
                listed_name="Main Street Hotel",
                other_listed_names="",
                street="200 Main Street",
                city="Louisville",
                listed_rooms="65",
            ),
        ]
        self.write(catalog.DIRECTORY, self.directoryRows)

    def write(self, filename, rows, fields=None):
        with (self.directory / filename).open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields or rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)

    def hotelRecords(self, site="a"):
        return catalog.readCatalogRecords(self.directory, site)

    def testDatedCorrectionSurvivesRefreshReorderingAndDatabaseOnlyRestart(self):
        catalog.syncCatalog(self.directory)
        original = self.hotelRecords()[0]
        saved = catalog.saveCatalogRecord(self.directory, original, {"listed_name": "Renamed Inn"})
        self.assertEqual(saved["original"]["listed_name"], "Main Street Hotel")
        self.assertTrue(catalog.hasCatalogEdits(self.directory))
        self.assertEqual(catalog.listCatalogSites(self.directory, "renamed")[0]["siteId"], "a")
        with self.assertRaisesRegex(ValueError, "changed"):
            catalog.saveCatalogRecord(self.directory, original, {"city": "Other"})
        self.directoryRows[0]["city"] = "Louisville Metro"
        self.write(catalog.DIRECTORY, list(reversed(self.directoryRows)))
        catalog.syncCatalog(self.directory)
        refreshed = self.hotelRecords()[0]
        self.assertEqual(
            (refreshed["values"]["listed_name"], refreshed["values"]["city"]),
            ("Renamed Inn", "Louisville Metro"),
        )
        self.assertGreater(refreshed["version"], saved["version"])
        catalog.syncCatalog(self.directory)
        self.assertEqual(self.hotelRecords(), [refreshed])
        dayBefore = date.today() - timedelta(days=1)
        historical = catalog.readCatalogDataset(self.directory, catalog.DIRECTORY, asOf=dayBefore)[1]
        self.assertEqual(historical[1]["listed_name"], "Main Street Hotel")
        (self.directory / catalog.DIRECTORY).unlink()
        catalog.syncCatalog(self.directory)
        self.assertEqual(self.hotelRecords()[0]["values"]["listed_name"], "Renamed Inn")
        self.assertEqual(
            catalog.readCatalogDataset(self.directory, catalog.DIRECTORY)[1][1]["listed_name"], "Renamed Inn"
        )
        with self.assertRaisesRegex(ValueError, "read-only"):
            catalog.saveCatalogRecord(self.directory, refreshed, {"site_id": "b"})

    def testLinksOnlyWithUnambiguousEvidenceAndKeepsMarketAndMapApart(self):
        self.write(
            catalog.PROJECTS, [dict(build_id="p1", site_id="a", county="Jefferson", hotel_name="Downtown Inn")]
        )
        self.write(catalog.COSTS, [dict(cost_id="cost1", build_id="p1", project_total_usd="3000000")])
        self.write(catalog.REVIEWS, [dict(cost_id="cost1", cost_year="2020")])
        self.write(
            catalog.AREAS,
            [
                dict(project_id="old-build", county="Jefferson", hotel="Downtown Inn"),
                dict(project_id="ambiguous", county="Jefferson", hotel="Main Street Hotel"),
            ],
        )
        self.write(
            catalog.EVENTS,
            [
                dict(
                    event_id="deed",
                    site_id="a",
                    county="Jefferson",
                    period_or_date="2022",
                    sale_price_usd="4000000",
                )
            ],
        )
        self.write(catalog.SALES, [dict(eventId="deed", siteId="", county="", hotel="", price="")])
        self.write(
            catalog.MONTHLY,
            [
                dict(
                    market_id="area",
                    county="Jefferson",
                    scope="in_county_market",
                    period="2022-01",
                    hotel="Downtown Inn",
                    site_id="a",
                )
            ],
        )
        self.write(
            catalog.MAP,
            [dict(osm_feature_id="100", map_geometry="Point", county="Jefferson", mapped_name="Downtown Inn")],
        )
        catalog.syncCatalog(self.directory)
        ids = {r["id"] for r in self.hotelRecords()}
        self.assertTrue({"p1", "cost1", "old-build", "deed"} <= ids)
        self.assertNotIn("ambiguous", ids)
        self.assertEqual([r["id"] for r in self.hotelRecords(None)], ["ambiguous"])
        self.assertEqual([r["source"] for r in self.hotelRecords(catalog.MARKET_SITE_ID)], [catalog.MONTHLY])
        self.assertEqual([r["source"] for r in self.hotelRecords(catalog.MAP_SITE_ID)], [catalog.MAP])

    def testFailedSyncAndFailedCorrectionLeaveLastGoodData(self):
        catalog.syncCatalog(self.directory)
        record = self.hotelRecords()[0]
        with self.assertRaisesRegex(ValueError, "whole number"):
            catalog.saveCatalogRecord(self.directory, record, {"listed_rooms": "ninety"})
        self.assertEqual(self.hotelRecords(), [record])
        self.write(catalog.DIRECTORY, self.directoryRows * 2)
        with self.assertRaisesRegex(ValueError, "repeated"):
            catalog.syncCatalog(self.directory)
        self.assertEqual(self.hotelRecords(), [record])

    def testExplicitWithdrawalKeepsEditsForReinstatement(self):
        catalog.syncCatalog(self.directory)
        saved = catalog.saveCatalogRecord(self.directory, self.hotelRecords()[0], {"listed_name": "New name"})
        self.write(catalog.DIRECTORY, self.directoryRows[1:])
        catalog.syncCatalog(self.directory)
        self.assertEqual(self.hotelRecords(), [])
        self.assertEqual(len(catalog.readCatalogDataset(self.directory, catalog.DIRECTORY)[1]), 1)
        with self.assertRaisesRegex(ValueError, "changed"):
            catalog.saveCatalogRecord(self.directory, saved, {"listed_name": "Stale"})
        self.write(catalog.DIRECTORY, self.directoryRows)
        catalog.syncCatalog(self.directory)
        self.assertEqual(self.hotelRecords()[0]["values"]["listed_name"], "New name")

    def testRestoreConflictingRawDirectoryMeasurements(self):
        self.directoryRows[0]["listed_rooms"] = "61 | 51"
        self.write(catalog.DIRECTORY, self.directoryRows)
        catalog.syncCatalog(self.directory)
        record = self.hotelRecords()[0]
        corrected = catalog.saveCatalogRecord(self.directory, record, {"listed_rooms": "61"})
        restored = catalog.saveCatalogRecord(
            self.directory, corrected, {"listed_rooms": record["original"]["listed_rooms"]}
        )
        self.assertEqual(restored["values"]["listed_rooms"], "61 | 51")
        self.assertFalse(catalog.listCatalogSites(self.directory, "Downtown Inn")[0]["rooms"])

    def testRegionalGroupsCurrencyUnitsAndCacheRevision(self):
        self.write(
            catalog.TAX,
            [
                dict(
                    county="Graves", year="2025", id="state", kind="state", realRate="10.2", tangibleRate="45"
                ),
                dict(
                    county="Fayette", year="2024", id="state", kind="state", realRate="9.8", tangibleRate="44"
                ),
            ],
        )
        self.write(
            catalog.EVENTS,
            [
                dict(
                    event_id="e",
                    site_id="a",
                    county="Jefferson",
                    sale_price_usd="5000000",
                    reported_building_sqft="",
                    note="Document sheet, line 9",
                )
            ],
        )
        self.write(
            "Lexington_scenario_checks.csv",
            [
                dict(
                    district="Downtown",
                    case_name="Base",
                    occupancy="0.65",
                    conditional_build_and_sell_profit="-530000",
                )
            ],
        )
        catalog.syncCatalog(self.directory)
        group = catalog.COUNTY_SITE_ID + ":" + catalog.TAX
        rates = catalog.readCatalogRecords(self.directory, group, term="2025 Graves", limit=1)
        self.assertEqual([r["values"]["county"] for r in rates], ["Graves"])
        start = catalog.readCatalogVersion(self.directory, catalog.TAX)
        saved = catalog.saveCatalogRecord(self.directory, rates[0], {"realRate": "15.02"})
        self.assertNotEqual(catalog.readCatalogVersion(self.directory, catalog.TAX), start)
        self.assertEqual(
            catalog.readCatalogVersion(self.directory, catalog.TAX, asOf=date.today() - timedelta(days=1)),
            start,
        )
        with self.assertRaises(ValueError):
            catalog.saveCatalogRecord(self.directory, saved, {"realRate": "NaN"})
        sale = next(r for r in self.hotelRecords() if r["source"] == catalog.EVENTS)
        updated = catalog.saveCatalogRecord(
            self.directory,
            sale,
            {
                "sale_price_usd": "$5,250,000",
                "reported_building_sqft": "50,000",
                "note": " Owner's book, $5,250,000. ",
            },
        )
        self.assertEqual(updated["values"]["sale_price_usd"], "5250000")
        self.assertEqual(updated["values"]["reported_building_sqft"], "50000")
        self.assertEqual(updated["values"]["note"], " Owner's book, $5,250,000. ")
        with self.assertRaises(ValueError):
            catalog.saveCatalogRecord(self.directory, updated, {"reported_building_sqft": "$100"})
        scenario = catalog.readCatalogRecords(
            self.directory, catalog.COUNTY_SITE_ID + ":Lexington_scenario_checks.csv"
        )[0]
        result = catalog.saveCatalogRecord(
            self.directory, scenario, {"conditional_build_and_sell_profit": "-$1,300,000", "occupancy": "60%"}
        )
        self.assertEqual(result["values"]["conditional_build_and_sell_profit"], "-1300000")
        self.assertEqual(result["values"]["occupancy"], "0.6")

    def testMatchingManualProfileUpdatesAndExplicitOverrideSurvives(self):
        from contextlib import closing

        from classifier.storage import connect

        with closing(connect(self.directory / "hotels.sqlite3")) as db, db:
            db.execute("INSERT INTO counties VALUES('21111','Jefferson','')")
            db.execute(
                "INSERT INTO sites(site_id,fips,name,street,city,zip5) VALUES('a','21111','Main Street Hotel','100 Main St','Louisville','')"
            )
            db.execute(
                "INSERT INTO manual_hotel_profiles VALUES('a','Main Street Hotel','100 Main St','Owner city',71,NULL,'Notes','2010-01-01')"
            )
        catalog.syncCatalog(self.directory)
        saved = catalog.saveCatalogRecord(
            self.directory,
            self.hotelRecords()[0],
            {"listed_name": "New name", "listed_rooms": "80", "city": "New city"},
        )
        site = catalog.listCatalogSites(self.directory, "new name")[0]
        self.assertEqual((site["name"], site["rooms"], site["city"]), ("New name", 80, "Owner city"))
        with closing(sqlite3.connect(self.directory / "hotels.sqlite3")) as db:
            self.assertEqual(db.execute("SELECT notes FROM manual_hotel_profiles").fetchone()[0], "Notes")
        restored = catalog.saveCatalogRecord(self.directory, saved, {"listed_rooms": "71"})
        self.assertEqual(restored["values"]["listed_rooms"], "71")


if __name__ == "__main__":
    unittest.main()
