import csv
from pathlib import Path
import tempfile
import unittest

from historyInfo.countyHistory import countyScenario
from historyInfo.countyPerformance import countyMarkets, readAnnualHistory


class CountyPerformanceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.counties = {"Jefferson": {"fips": "21111"}, "Graves": {"fips": "21083"}}
        self.writeCsv("Kentucky_120_county_comparison.csv", [
            {"county": name, "county_fips": county["fips"]} for name, county in self.counties.items()
        ])

    def writeCsv(self, name, rows):
        with (self.directory / name).open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=rows[0])
            writer.writeheader()
            writer.writerows(rows)

    def observation(self, year, market, kind="in_county_sample", report="star", **changes):
        return dict({
            "county": "Jefferson", "county_fips": "21111", "year": year,
            "period_start": f"{year}-01-01", "period_end": f"{year}-12-31", "market_id": market,
            "market_name": market, "segment": "All participating hotels", "report_type": report,
            "evidence_type": kind, "geography_fips": "21111", "geography_evidence": "Verified test geography",
            "scope": market, "source": "local report", "room_rate_usd": "140", "occupancy_pct": "60",
            "source_basis": "Published STAR table", "rate_method": "annual ADR", "occupancy_method": "annual occupancy",
        }, **changes)

    def readCounty(self, rows):
        self.writeCsv("Kentucky_county_hotel_performance.csv", rows)
        annual = readAnnualHistory(self.directory, self.counties)
        self.assertEqual(annual["Graves"], {})
        jefferson = annual["Jefferson"]
        return {"annual": jefferson, **countyMarkets(jefferson), "comps": {"perRoom": 100_000}}

    def testOneMarketThroughHoldAndNoOwnerOrAppraisalFallback(self):
        rows = [
            self.observation(2025, "All Jefferson", "countywide"),
            self.observation(2024, "Airport"),
            self.observation(2025, "Airport"),
            self.observation(2024, "Private hotel", "property", "owner"),
            self.observation(2024, "Appraisal sample", report="appraisal"),
        ]
        county = self.readCounty(rows)
        self.assertEqual(county["defaultMarket"], "All Jefferson")
        self.assertEqual(set(county["markets"]), {"All Jefferson", "Airport"})
        self.assertIsNone(countyScenario(county, 60, 2)["totalNoi"])
        self.assertIsNotNone(countyScenario(county, 60, 1)["totalNoi"])
        self.assertIsNotNone(countyScenario(county, 60, 2, marketId="Airport")["totalNoi"])

    def testIncompleteRowsStaySeparateAndZeroIsValid(self):
        rows = [
            self.observation(2025, "All Jefferson", "countywide", room_rate_usd=""),
            self.observation(2025, "Private hotel", "property", "owner", occupancy_pct=""),
            self.observation(2024, "All Jefferson", "countywide", occupancy_pct="0"),
        ]
        county = self.readCounty(rows)
        result = countyScenario(county, 60, 2)
        self.assertIsNone(result["totalNoi"])
        self.assertNotIn(2025, result["operations"])
        self.assertEqual(result["operations"][2024], (0, -780_000))

    def testCrossBorderOrUnverifiedGeographyIsRejected(self):
        for changes in ({"county_fips": "21083"}, {"geography_fips": "21111;21083"}, {"geography_evidence": ""}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.readCounty([self.observation(2025, "Market", **changes)])

    def testDistinctSegmentsCannotShareAnIdentifier(self):
        with self.assertRaises(ValueError):
            self.readCounty([self.observation(2024, "Market"), self.observation(2025, "Market", segment="Luxury")])

    def testMarketBenchmarkNeedsSourceAttribution(self):
        for kind in ("str", "star"):
            with self.subTest(reportType=kind), self.assertRaises(ValueError):
                self.readCounty([self.observation(2025, "Market", report=kind, source_basis="")])

    def testPartialYearAndRollingYearCannotStandInForCalendarYear(self):
        for dates in ({"period_end": "2025-09-30"}, {"period_start": "2024-10-01", "period_end": "2025-09-30"}):
            with self.subTest(dates=dates), self.assertRaises(ValueError):
                self.readCounty([self.observation(2025, "Market", **dates)])

    def testPrivateAnnualStarFileAddsASeparateCountyMarket(self):
        self.writeCsv("Kentucky_STAR_annual.csv", [self.observation(2025, "Airport")])
        county = self.readCounty([self.observation(2025, "All hotels", "countywide")])
        self.assertEqual(set(county["markets"]), {"Airport", "All hotels"})
        self.assertEqual(county["defaultMarket"], "All hotels")

    def testEndYearLimitsTheHoldToTheSelectedHistoricalMarket(self):
        county = self.readCounty([self.observation(2019, "Market"), self.observation(2020, "Market")])
        result = countyScenario(county, 60, 2, endYear=2020)
        self.assertEqual(set(result["operations"]), {2019, 2020})
        self.assertIsNotNone(result["totalNoi"])
        self.assertIsNone(countyScenario(county, 60, 2, endYear=2021)["totalNoi"])
        with self.assertRaises(ValueError):
            countyScenario(county, 60, 6, endYear=2020)
