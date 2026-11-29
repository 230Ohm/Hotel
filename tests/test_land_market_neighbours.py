from pathlib import Path
import tempfile
import csv
import unittest

from pricing.costForecast import forecastLand
from pricing.landMarkets import GENERAL, PROJECT_PURCHASE, LandMarket


class NeighborMarketTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.counties = ["Jefferson", "Shelby", "Oldham", "Franklin", "Harrison", "Carter"]
        (self.root / "Kentucky_land_geography.csv").write_text(
            "county,metro\n"
            + "\n".join(f"{c},{'Metro' if c in ['Shelby', 'Oldham'] else ''}" for c in self.counties),
            encoding="utf-8",
        )
        # Frontier from Jefferson is Shelby + Oldham; Franklin is two borders away.
        (self.root / "Kentucky_county_neighbors.csv").write_text(
            "county,neighbor\nShelby,Jefferson\nOldham,Jefferson\nFranklin,Shelby\n"
            "Harrison,Jefferson\nHarrison,Carter\n",
            encoding="utf-8",
        )
        self.rows = []

    def add(
        self,
        county,
        amount,
        kind="listing",
        day="2026-11-26",
        acres=2,
        use="zone permits hotels",
        parcel=None,
        submarket="Town",
    ):
        rowId = str(len(self.rows) + 1)
        self.rows.append(
            dict(
                record_id=rowId,
                county=county,
                submarket=submarket,
                address="Lot " + rowId,
                date=day,
                kind=kind,
                acres=acres,
                price=amount,
                zoning="Commercial",
                hotel_use=use,
                source_url="broker or recorded deed",
                notes="",
                parcel=parcel or rowId,
            )
        )

    def load(self):
        with (self.root / "Kentucky_land_prices.csv").open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(self.rows[0]))
            writer.writeheader()
            writer.writerows(self.rows)
        return LandMarket(self.root)

    def testDocumentedHotelSitePurchasesRemainTheirOwnClass(self):
        self.add("Jefferson", 175000, "sale", "2021-11-01", 1.4369)
        self.add("Jefferson", 175000, "sale", "2022-04-15", 1.0816)
        self.add("Jefferson", 1350000, "sale", "2024-02-01", 1.99, PROJECT_PURCHASE)
        self.add("Jefferson", 650000, acres=2.74)
        self.add("Jefferson", 1998500, acres=2.17)
        when = {"asOf": "2026-11-28"}
        one = self.load().estimate("Jefferson", 2, **when)
        self.assertEqual((one.status, one.amount), ("local asking median", 1324250))
        self.add("Jefferson", 1233000, "sale", "2024-05-01", 2.09, PROJECT_PURCHASE)
        two = self.load().estimate("Jefferson", 2, **when)
        self.assertEqual(two.status, "hotel project sale references")
        self.assertEqual(len(two.basisRecords), 2)
        self.assertTrue(all(r.hotelUse == PROJECT_PURCHASE for r in two.basisRecords))
        self.assertAlmostEqual(two.amount, 1350000 / 1.99 + 1233000 / 2.09)
        self.assertIn("2 other commercial", two.basisNote)
        self.assertEqual(self.load().estimate("Jefferson", 2, quote=800000, **when).amount, 800000)
        self.add("Jefferson", 2200000, "sale", "2025-04-10", 2, PROJECT_PURCHASE)
        three = self.load().estimate("Jefferson", 2, **when)
        self.assertEqual((three.status, len(three.basisRecords)), ("closed sales", 3))
        self.assertAlmostEqual(three.amount, 2 * 1350000 / 1.99)

    def testMonthOnlyTransferEntersHistoryAtMonthEnd(self):
        self.add("Jefferson", 1350000, "sale", "2024-02", 2, PROJECT_PURCHASE)
        market = self.load()
        self.assertIsNone(market.estimate("Jefferson", 2, asOf="2024-02-28").amount)
        result = market.estimate("Jefferson", 2, asOf="2024-02-29")
        self.assertEqual(result.amount, 1350000)
        self.assertEqual(result.basisRecords[0].date, "2024-02")

    def testOneProjectSaleWithoutLocalAsksStandsAlone(self):
        self.add("Jefferson", 1500000, "sale", "2025-05-01", 2, PROJECT_PURCHASE)
        self.add("Jefferson", 175000, "sale", "2022-04-15", 1.0816)
        estimate = self.load().estimate("Jefferson", 2, asOf="2026-11-28")
        self.assertEqual((estimate.status, estimate.amount), ("hotel project sale references", 1500000))

    def testThinSalesAndAsks(self):
        self.add("Jefferson", 175000, "sale", "2022-04-15", 1.0816)
        self.add("Jefferson", 175000, "sale", "2021-11-01", 1.4369)
        self.add("Jefferson", 650000, acres=2.74)
        self.add("Jefferson", 1998500, acres=2.17)
        self.add("Jefferson", 2495000, acres=1.34)
        market = self.load()
        estimate = market.estimate("Jefferson", 2, asOf="2026-11-28")
        self.assertEqual((estimate.status, estimate.amount), ("local asking median", 1324250))
        self.assertEqual(len(estimate.basisRecords), 2)
        self.assertIn("midpoint", estimate.basisNote)
        self.assertIn("2 comparable closed", estimate.basisNote)
        self.assertEqual(estimate.basisRecords[0].kind, "listing")
        self.assertAlmostEqual(
            market.estimate("Jefferson", 2, selectedId="2", asOf="2026-11-28").amount, 2 * 175000 / 1.4369
        )
        self.assertEqual(market.estimate("Jefferson", 2, quote=0, asOf="2026-11-28").amount, 0)
        self.assertEqual(forecastLand(estimate, 2, 2030, 2026).amount, 1324250)

    def testDonorsHaveEqualWeightWithinNearestRing(self):
        self.add("Shelby", 200000, use=GENERAL)
        self.add("Shelby", 400000, use=GENERAL)
        self.add("Shelby", 900000, use=GENERAL)
        self.add("Oldham", 1200000, use=GENERAL)
        self.add("Harrison", 2000000, "sale", "2024-05-18")
        self.add("Franklin", 8000000, use=GENERAL)
        market = self.load()
        y = {"asOf": "2026-11-28"}
        estimate = market.estimate("Jefferson", 2, **y)
        self.assertEqual(estimate.amount, (400000 + 1200000) / 2)
        self.assertEqual(estimate.donorCounties, ("Oldham", "Shelby"))
        self.assertEqual(estimate.borderSteps, 1)
        self.assertEqual(estimate.status, "surrounding asking average")
        self.assertEqual(estimate.records, ())
        self.assertTrue(all(r.county in ("Oldham", "Shelby") for r in estimate.basisRecords))
        self.assertIn("excluded", estimate.basisNote)
        # A local submarket filter must never import a similarly named district in another county.
        self.assertIsNone(market.estimate("Jefferson", 2, submarket="Town", **y).amount)
        self.assertEqual(market.estimate("Shelby", 2, **y).status, "commercial asking")

    def testOneImmediateDonorAddsSecondRingOfSameBasis(self):
        self.add("Shelby", 200000)
        self.add("Franklin", 800000)
        estimate = self.load().estimate("Jefferson", 2, asOf="2026-11-28")
        self.assertEqual((estimate.amount, estimate.borderSteps), (500000, 2))
        self.assertEqual(estimate.donorCounties, ("Franklin", "Shelby"))
        self.assertIn("two county borders", estimate.basisNote)

    def testThinDirectSalesPrecedeNeighborProxy(self):
        self.add("Jefferson", 200000, "sale", "2024-01-01", 1)
        self.add("Jefferson", 900000, "sale", "2025-01-01", 3)
        self.add("Oldham", 1500000)
        estimate = self.load().estimate("Jefferson", 2, asOf="2026-11-28")
        self.assertEqual((estimate.amount, estimate.status), (500000, "sale reference"))
        self.assertEqual(estimate.donorCounties, ())

    def testBorderExpansionTemporalCutoffAndMetro(self):
        self.add("Franklin", 500000, "sale", "2023-06-01")
        self.add("Harrison", 500000, "listing", "2025-06-01")
        self.add("Oldham", 1400000, "listing", "2027-06-01")
        market = self.load()
        estimate = market.estimate("Carter", 2, asOf="2026-11-28")
        self.assertEqual(
            (estimate.borderSteps, estimate.donorCounties, estimate.amount), (4, ("Franklin",), 500000)
        )
        summary = market.metroBenchmark("Metro", 2, asOf="2026-11-28", projectYear=2029)
        self.assertEqual(
            (summary["borderSteps"], summary["donorCounties"], summary["saleCount"]), (1, ("Franklin",), 0)
        )
        self.assertEqual(summary["projectedAmount"], 500000)

    def testDonorForecastAndProxyDates(self):
        for year in range(2018, 2027):
            self.add("Oldham", 100000 * 1.1 ** (year - 2018), "sale", f"{year}-01-01")
        self.add("Shelby", 500000, "sale", "2023-01-01")
        market = self.load()
        estimate = market.estimate("Jefferson", 2, asOf="2026-11-28")
        future = forecastLand(estimate, 2, 2029, 2026)
        self.assertAlmostEqual(future.amount, (100000 * 1.1**11 + 500000) / 2)
        self.assertIn("Oldham", future.note)
        self.assertEqual(estimate.donorCounties, ("Oldham", "Shelby"))
        with self.assertRaisesRegex(ValueError, "available by the base year"):
            forecastLand(estimate, 2, 2029, 2023)
        metro = market.metroBenchmark("Metro", 2, asOf="2026-11-28", projectYear=2029)
        self.assertEqual(metro["forecastMethod"], "metro land regression")

    def testStaleAndDuplicateAsks(self):
        self.add("Shelby", 100000, day="2026-09-15", parcel="same")
        self.add("Shelby", 200000, day="2026-11-11", parcel="same")
        self.add("Oldham", 450000, day="2026-03-02", use=GENERAL)
        market = self.load()
        estimate = market.estimate("Jefferson", 2, asOf="2026-11-28")
        self.assertEqual((len(estimate.basisRecords), estimate.amount), (1, 200000))
        self.assertEqual(estimate.donorCounties, ("Shelby",))
        self.assertEqual(len(market.estimate("Shelby", 2, asOf="2026-11-28").references), 1)
