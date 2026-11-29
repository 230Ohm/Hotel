import csv
import tempfile
import unittest
from datetime import date
from pathlib import Path

from historyInfo.csv_import import COUNTIES, EVENTS, SITES
from historyInfo.manualHotels import readManualHotel, saveManualHotel
from pricing import caseStudy


class LouisvilleCaseTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.writeRows(COUNTIES, "county_fips county tourism_region_2025", [
            ("21111", "Jefferson", ""), ("21067", "Fayette", ""),
        ])
        self.sites = []
        self.events = []
        for index, sqft in enumerate((30_000, 40_000, 50_000, 60_000, 70_000, 80_000)):
            county = "Jefferson" if index % 2 == 0 else "Fayette"
            self.addSale(f"peer-{index}", county, "2021-03-04", sqft, 2_000_000 + 100 * sqft)
        self.addSale("unsized", "Jefferson", "2021-03-04", "", 6_125_000)
        # Each of these would change the fitted line dramatically if it entered training.
        self.addSale(caseStudy.SITE_ID, "Jefferson", "2020-06-01", 70_000, 96_000_000)
        self.addSale("later", "Jefferson", "2022-01-01", 70_000, 95_000_000)
        self.addSale("late-document", "Jefferson", "2021-12-10", 70_000, 94_000_000,
                     source="Delayed disclosure")
        self.writeRows("Kentucky_classifier_source_dates.csv", "source available_by",
                       [("Delayed disclosure", "2022-02-01")])
        self.writeRows(SITES, "site_id county_fips county listed_name street city zip5 other_listed_names", self.sites)
        self.writeRows(EVENTS, "event_id site_id county_fips property_or_report_label street period_or_date "
                       "kind sale_price_usd estimated_sale_usd appraisal_usd rooms_at_event "
                       "reported_building_sqft source_url price_basis note", self.events)

    def writeRows(self, fileName, columns, rows):
        with (self.directory / fileName).open("w", encoding="utf-8", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(columns.split())
            writer.writerows(rows)

    def addSale(self, siteId, county, period, sqft, price, source="County deed register"):
        fips, city = ("21111", "Louisville") if county == "Jefferson" else ("21067", "Lexington")
        street = f"{len(self.sites) + 1} Main Street"
        self.sites.append((siteId, fips, county, siteId, street, city, "", ""))
        self.events.append((f"sale-{siteId}", siteId, fips, siteId, street, period, "Reported sale",
                            price, "", "", 80, sqft, source, "County recorded price", ""))

    def testHistoricalInputsAndSubjectHoldout(self):
        estimates = caseStudy.replayEstimates(self.directory)
        self.assertEqual(estimates["build"], 150 * 155_300)
        self.assertEqual(estimates["sizedCount"], 6)
        self.assertEqual(estimates["counties"], {"Jefferson": 3, "Fayette": 3})
        self.assertAlmostEqual(estimates["sale"], 2_000_000 + 100 * 67_000)
        tier = estimates["tier"]
        self.assertEqual(tier["asOf"], date(2022, 1, 1))
        self.assertEqual((tier["trainCount"], tier["localCount"]), (7, 4))
        self.assertEqual((tier["features"]["rooms"], tier["features"]["sqft"]), (156, 67_000))
        self.assertNotIn("priorSaleAmount", tier["features"])

    def testReportReadsSavedCorrectionsAndKeepsForecastIndependent(self):
        self.assertFalse(caseStudy.hasExample(self.directory))
        with self.assertRaises(ValueError):
            caseStudy.caseReport(self.directory)
        caseStudy.installExample(self.directory)
        self.assertTrue(caseStudy.hasExample(self.directory))
        before = caseStudy.replayEstimates(self.directory)
        for kind, correction in (("build", 27_125_000), ("sale", 52_375_000)):
            hotel = readManualHotel(self.directory, caseStudy.SITE_ID)
            previous = next(row for row in hotel["observations"] if row["kind"] == kind)
            profile = {key: hotel[key] for key in ("county", "name", "street", "city", "rooms", "sqft", "notes")}
            saveManualHotel(self.directory, siteId=hotel["siteId"], **profile, previousHotel=hotel,
                            previousObservation=previous, observation=dict(
                                previous, amount=correction, sourceNote=f"Owner's corrected {kind} document"
                            ))
        with self.assertRaises(ValueError):
            caseStudy.installExample(self.directory)
        report = "\n".join(caseStudy.caseReport(self.directory))
        for text in ("$27,125,000", "$52,375,000", "Owner's corrected build document", "Owner's corrected sale document"):
            self.assertIn(text, report)
        self.assertEqual(caseStudy.replayEstimates(self.directory), before)
