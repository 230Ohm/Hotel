import csv
from datetime import date
from pathlib import Path
import tempfile
import unittest

from pricing.hotelComparables import BRAND_FILE, HotelComparables


class HotelComparablesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.sales = []
        self.reviews = []

    def sale(self, event, brand, *, site=None, county="Jefferson", rooms=80, stage="established",
             service="limited", stay="transient", usage="operating hotel", available="2023-01-01", amount=8000000):
        site = site or event
        self.sales.append(dict(eventId=event, county=county, hotel=f"{brand} at {event}", siteId=site, price=amount,
                               rooms=rooms, period="2022-06", source="deed and hotel price", category="operating_resale",
                               comparable="true", standalone="true"))
        self.reviews.append(dict(eventId=event, county=county, siteId=site, brand=brand,
                                 serviceLevel=service, stayType=stay, marketClass="", stage=stage, comparisonUse=usage,
                                 availableBy=available, source="dated flag", priorBrandSource="", brandKnownBy="",
                                 sqft="50000", areaSource="sale memorandum"))

    def read(self):
        (self.folder / "Kentucky_property_values.csv").write_text("event_id\n", encoding="utf-8")
        for name, rows in (("Kentucky_sale_financials.csv", self.sales), (BRAND_FILE, self.reviews)):
            with (self.folder / name).open("w", newline="", encoding="utf-8") as stream:
                writer = csv.DictWriter(stream, rows[0])
                writer.writeheader()
                writer.writerows(rows)
        return HotelComparables(self.folder)

    def testOnlySameCountySizeStageScopeAndPubliclyAvailableSales(self):
        self.sale("1", "Hampton Inn", rooms=60)
        self.sale("2", "Comfort Suites", rooms=100)
        self.sale("3", "Hampton Inn", rooms=59)
        self.sale("4", "Hampton Inn", stage="newly opened")
        self.sale("5", "Hampton Inn", county="Fayette")
        self.sale("6", "Hampton Inn", usage="mixed assets")
        self.sale("7", "Hampton Inn", usage="distressed")
        self.sale("8", "Home2 Suites", stay="extended")
        self.sale("9", "Hyatt Place", service="select")
        self.sale("10", "Comfort Inn", available="2025-01-01")
        self.sale("11", "Hampton Inn", site="subject")
        service = self.read()
        matches = service.matchSales("Jefferson", "Hampton", 80, asOf=date(2024, 1, 1), siteId="subject")
        self.assertEqual([r["eventId"] for r in matches["exact"]], ["1"])
        self.assertEqual([r["eventId"] for r in matches["peers"]], ["2"])
        self.assertEqual(matches["peers"][0]["pricePerSqft"], 160)
        self.assertEqual(matches["peers"][0]["pricePerRoom"], 80000)
        new = service.matchSales("Jefferson", "Hampton", (75, 85), "newly opened", date(2024, 1, 1))
        self.assertEqual([r["eventId"] for r in new["exact"]], ["4"])
        self.assertFalse(service.matchSales("Jefferson", "Hampton", 80, asOf=date(2034, 1, 1))["exact"])

    def testIndependentAndUnverifiedFormatsDoNotAutomaticallyMatch(self):
        self.sale("1", "Independent")
        self.sale("2", "Independent", stay="extended")
        service = self.read()
        self.assertEqual(service.matchSales("Jefferson", "Independent", 80), {"exact": [], "peers": []})
        own = service.matchSales("Jefferson", "Independent", (80, 80), serviceLevel="limited", stayType="extended")
        self.assertEqual([r["eventId"] for r in own["peers"]], ["2"])
        for rooms in (0, True, (10, 0), (1.5, 4)):
            with self.assertRaises(ValueError):
                service.matchSales("Jefferson", "Independent", rooms)
