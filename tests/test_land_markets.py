import csv
from pathlib import Path
import tempfile
import unittest

from pricing.landMarkets import LandMarket


class LandMarketTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "Kentucky_land_geography.csv").write_text(
            "county,metro\nJefferson,Same metro\nOldham,Same metro\nGraves,\n", encoding="utf8"
        )
        self.fields = ("record_id", "county", "submarket", "address", "date", "kind", "acres",
                       "price", "zoning", "hotel_use", "source_url", "notes", "latitude", "longitude")
        self.rows = []

    def addRow(self, name, county="Jefferson", price=200000, acres=2, day="2025-10-01",
               kind="sale", use="zone permits hotels", area="Airport"):
        self.rows.append(dict(record_id=name, county=county, submarket=area, address=name,
                              date=day, kind=kind, acres=acres, price=price, zoning="C-1",
                              hotel_use=use, source_url="deed or published offer", notes="",
                              latitude=38.2, longitude=-85.7))

    def load(self):
        with (self.root / "Kentucky_land_prices.csv").open("w", newline="", encoding="utf8") as dest:
            writer = csv.DictWriter(dest, self.fields)
            writer.writeheader()
            writer.writerows(self.rows)
        return LandMarket(self.root)

    def testLocalMedianAndScope(self):
        self.addRow("a")
        self.addRow("b", price=300000)
        self.addRow("c", price=800000)
        self.addRow("other county", county="Oldham", price=20000)
        self.addRow("different zone", use="rezoning required")
        self.addRow("unknown acreage", acres="")
        self.addRow("large campus", acres=100)
        self.addRow("downtown", area="Downtown")
        self.addRow("old", day="2015-08-02")
        self.addRow("future", day="2027-01-02")
        market = self.load()
        answer = market.estimate("jefferson", 2, asOf="2026-11-27", submarket="airport",
                                 latitude=38.2, longitude=-85.7)
        self.assertEqual((answer.status, answer.amount), ("closed sales", 300000))
        self.assertEqual((answer.lowPerAcre, answer.highPerAcre), (100000, 400000))
        self.assertEqual(len(answer.records), 3)
        self.assertTrue(all(row.distanceMiles == 0 for row in answer.records))
        self.assertEqual(len(answer.references), 5)
        self.assertEqual(set(market.metroSummary("Same metro", 2, asOf="2026-11-27")), {"Oldham", "Jefferson"})

    def testMetroSummaryKeepsSaleEvidenceSeparateFromAskingPrices(self):
        self.addRow("local one", price=200000)
        self.addRow("local two", price=400000)
        self.addRow("second county", county="Oldham", price=900000)
        self.addRow("local ask", kind="listing", acres=3, price=1500000, day="2026-11-15")
        self.addRow("outside metro", county="Graves", price=20000)
        market = self.load()
        summary = market.metroBenchmark("Same metro", 2, asOf="2026-11-27")
        self.assertEqual((summary["saleCount"], summary["countyCount"], summary["memberCount"]), (3, 2, 2))
        self.assertEqual((summary["medianPerAcre"], summary["amount"]), (200000, 400000))
        self.assertEqual((summary["listingCount"], summary["askingLow"], summary["askingHigh"]),
                         (1, 1500000, 1500000))
        self.assertEqual(market.estimate("Oldham", 2, asOf="2026-11-27").amount, 900000)

    def testIndividualSalesListingsAndOverride(self):
        self.addRow("one", county="Oldham")
        self.addRow("active", county="Graves", kind="listing", acres=3, price=480000,
                    day="2026-10-01", use="marketed for hotel; approvals unverified")
        self.addRow("withdrawn", county="Graves", kind="listing", day="2025-01-01")
        market = self.load()
        args = {"asOf": "2026-11-27"}
        estimate = market.estimate("Oldham", 3, **args)
        self.assertEqual((estimate.status, estimate.amount), ("sale reference", 300000))
        self.assertEqual(market.estimate("Oldham", 3, selectedId="one", **args).amount, 300000)
        estimate = market.estimate("Graves", 2, **args)
        self.assertEqual((estimate.status, estimate.amount), ("listing scenario", 480000))
        self.assertEqual(len(estimate.references), 1)
        tooSmall = market.estimate("Graves", 4, **args)
        self.assertEqual((tooSmall.status, tooSmall.amount), ("land price needed", None))
        self.assertEqual(market.estimate("Jefferson", None, quote=0, **args).amount, 0)
        self.assertEqual(market.estimate("Jefferson", 5, **args).status, "land price needed")
        with self.assertRaises(ValueError):
            market.estimate("Jefferson", 5, selectedId="one", **args)
        with self.assertRaises(ValueError):
            market.estimate("Jefferson", float("nan"))

    def testThinMarketDisplaysSaleAndExplicitListingOptions(self):
        self.addRow("closed")
        self.addRow("offer", kind="listing", acres=2.5, price=600000, day="2026-11-18")
        market = self.load()
        priced = market.estimate("Jefferson", 2, asOf="2026-11-27")
        self.assertEqual((priced.status, priced.amount), ("listing scenario", 600000))
        self.assertEqual(market.estimate("Jefferson", 2, asOf="2026-11-27",
                                         selectedId="offer").amount, 600000)
        self.assertEqual([r.recordId for r in priced.records], ["offer", "closed"])
        self.assertEqual(market.estimate("Jefferson", 2, asOf="2026-11-27",
                                         selectedId="closed").amount, 200000)

    def testDuplicateTransactionRequiresResolution(self):
        self.addRow("same-deed")
        self.addRow("same-deed")
        with self.assertRaisesRegex(ValueError, "Repeated land transaction"):
            self.load()

    def testLegacyFolder(self):
        (self.root / "Kentucky_land_geography.csv").unlink()
        (self.root / "Kentucky_120_county_comparison.csv").write_text("county\nFayette\n", encoding="utf8")
        market = LandMarket(self.root)
        self.assertEqual(market.estimate("Fayette", 2).status, "land price needed")

