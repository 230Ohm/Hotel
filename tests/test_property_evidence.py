import csv
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import tempfile
import unittest
import sqlite3
from unittest.mock import Mock

from pricing.constructionPricing import countyBuildBenchmarks, plotBuildPoints
from historyInfo.propertyEvidence import BUILD_FILE, DATABASE, FINANCE_FILE, MONTH_FILE, constructionPoints, openEvidence, refreshEvidence
from historyInfo.propertyLookup import printPropertyEvidence
from classifier.storage import connect, saveSale


class PropertyEvidenceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.evidence = openEvidence(self.folder)
        self.addCleanup(self.evidence.close)
        self.writeRows("Kentucky_120_county_comparison.csv", [{"county": "Hart"}, {"county": "Fayette"}])

    def writeRows(self, filename, rows):
        with (self.folder / filename).open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)

    def buildRow(self):
        return dict(project_id="new", county="Hart", hotel="New Hotel", period="2021", sqft="50000",
                    cost_usd="10000000", cost_high_usd="", cost_kind="reported_cost", benchmark="yes",
                    area_scope="whole hotel", cost_scope="whole project", area_source="area record",
                    cost_source="cost record", locator="p. 1")

    def report(self, hotel, county="Hart", scope="subject"):
        text = StringIO()
        with redirect_stdout(text):
            printPropertyEvidence(self.evidence, county, hotel, scope)
        return text.getvalue()

    def testBuildCanBePlottedWithoutSale(self):
        self.writeRows(BUILD_FILE, [self.buildRow()])
        refreshEvidence(self.evidence, self.folder)
        axis = Mock()
        plotted = plotBuildPoints(axis, constructionPoints(self.evidence))
        self.assertEqual(axis.scatter.call_args.args, ([50000], [10000000]))
        self.assertEqual(plotted[axis.scatter.return_value][0]["hotel"], "New Hotel")
        self.assertIn("No linked sale in the available records", self.report("New Hotel"))

    def testBuildEstimateUsesOnlyComparableRecentProjectsInSameCounty(self):
        def point(county, sqft, cost, period="2024", eligible=True):
            return dict(county=county, sqft=sqft, cost_usd=cost, period=period, benchmark=eligible)

        points = [point("Hart", 50_000, 10_000_000), point("Hart", 60_000, 18_000_000),
                  point("Hart", 30_000, 30_000_000, "2016-04"), point("Hart", 40_000, 50_000_000, eligible=False),
                  point("Fayette", 20_000, 8_000_000)]
        estimates = countyBuildBenchmarks(points, 55_000)
        self.assertEqual(estimates["Hart"], dict(count=2, low=50_000, high=60_000, rate=250, estimate=13_750_000))
        self.assertEqual(estimates["Fayette"]["rate"], 400)
        self.assertIsNone(estimates["Fayette"]["estimate"])

    def testCostWithoutVerifiedAreaStaysInLookupOnly(self):
        costOnly = dict(self.buildRow(), project_id="cost-only", hotel="River Hotel", cost_usd="19900000",
                        benchmark="no", sqft="", area_scope="", area_source="", cost_scope="Private investment")
        self.writeRows(BUILD_FILE, [costOnly, self.buildRow()])
        refreshEvidence(self.evidence, self.folder)
        report = self.report("River Hotel")
        self.assertIn("$19,900,000  |  floor area unknown", report)
        self.assertIn("Private investment", report)
        self.assertEqual([p["project_id"] for p in constructionPoints(self.evidence)], ["new"])
        self.writeRows(BUILD_FILE, [dict(costOnly, benchmark="yes")])
        with self.assertRaisesRegex(ValueError, "verified floor area"):
            refreshEvidence(self.evidence, self.folder)

    def testUpgradeRetainsPreviouslyPairedRows(self):
        legacy = self.folder / "old"
        legacy.mkdir()
        with sqlite3.connect(legacy / DATABASE) as old:
            old.execute("""CREATE TABLE construction (
                project_id TEXT PRIMARY KEY, county TEXT, hotel TEXT, period TEXT, sqft INTEGER NOT NULL,
                cost_usd REAL, cost_high_usd REAL, cost_kind TEXT, benchmark INTEGER, area_scope TEXT,
                cost_scope TEXT, area_source TEXT, cost_source TEXT, locator TEXT)""")
            old.execute("""INSERT INTO construction VALUES
                ('old','Hart','Old Hotel','2018',12345,1500000,NULL,'reported_cost',1,'Hotel','Project','A','C','p 2')""")
        old.close()
        migrated = openEvidence(legacy)
        self.addCleanup(migrated.close)
        self.assertEqual(constructionPoints(migrated)[0]["sqft"], 12345)
        with migrated:
            migrated.execute("UPDATE construction SET sqft=NULL,benchmark=0")
        self.assertEqual(constructionPoints(migrated), [])
        self.assertEqual(migrated.execute("SELECT hotel FROM entities").fetchone()[0], "Old Hotel")

    def testMalformedCsvHeaderPreservesEarlierSnapshot(self):
        self.writeRows(BUILD_FILE, [self.buildRow()])
        refreshEvidence(self.evidence, self.folder)
        for header in ("", "hotel,county\n", "hotel,hotel\n", "hotel,,county\n", '"hotel\n'):
            with self.subTest(header=header):
                (self.folder / BUILD_FILE).write_text(header, encoding="utf-8")
                with self.assertRaises(ValueError):
                    refreshEvidence(self.evidence, self.folder)
                self.assertEqual(len(constructionPoints(self.evidence)), 1)

    def testAliasLinksExactSaleAndDatedBorrowerWithoutDuplicatingPrice(self):
        sales = connect(self.folder / "sales.sqlite")
        self.addCleanup(sales.close)
        with sales:
            sales.execute("INSERT INTO counties VALUES ('21099','Hart','Central')")
            sales.executemany("INSERT INTO sites(site_id,fips,name,street,city,zip5) VALUES (?, '21099','Inn',?,'','')",
                              [("s1", "1 Main"), ("s2", "2 Main")])
        for siteId, street, price in (("s1", "1 Main", 3500000), ("s2", "2 Main", 4500000)):
            saveSale(sales, site_id=siteId, fips="21099", name="Inn", street=street,
                     period="2018-01-10", price=price, sqft=32000, source="deed")
        self.writeRows("Kentucky_sale_financials.csv", [
            dict(eventId="review", siteId="s1", county="Hart", hotel="Old Inn", period="2018-01-10",
                 price=3500000, scope="Whole hotel", source="filing"),
            dict(eventId="later", siteId="s1", county="Hart", hotel="Old Inn", period="2024-04-01",
                 price=6500000, scope="Whole hotel", source="seller report"),
        ])
        base = dict(hotel="Old Inn", county="Hart", metric="loan_amount", event_date="2015-02-03",
                    period_end="", value="4000000", unit="USD", basis="Prior Owner LLC construction loan",
                    source="lender filing", locator="note 2", market_id="subject", site_id="s1")
        self.writeRows(FINANCE_FILE, [base, dict(base, metric="bankruptcy_filing", event_date="2017-03-17",
                       value="", unit="filing", basis="Prior Owner LLC filed", source="court record")])
        refreshEvidence(self.evidence, self.folder, sales)
        report = self.report("Old Inn")
        self.assertEqual(report.count("$3,500,000"), 1)
        self.assertIn("$6,500,000", report)
        self.assertNotIn("$4,500,000", report)
        self.assertIn("2015-02-03", report)
        self.assertIn("Prior Owner LLC construction loan", report)
        self.assertIn("2017-03-17", report)
        self.assertIn("Current status is unknown", report)
        self.assertIn("Total realized owner investment profit unknown", report)

    def testMissingSubjectMonthDoesNotBorrowMarketOrOtherCounty(self):
        base = dict(hotel="River Inn", county="Hart", period="2024-04", scope="in_county_market",
                    market_id="market", occupancy_pct="63", adr_usd="100", revpar_usd="",
                    report_type="other", source="local tourism bureau", locator="monthly release")
        self.writeRows(MONTH_FILE, [base, dict(base, county="Fayette", scope="subject", adr_usd="230"),
                                   dict(base, period="2024-05", scope="subject", market_id="hotel",
                                        occupancy_pct="0", adr_usd="", report_type="owner")])
        refreshEvidence(self.evidence, self.folder)
        hotel = self.report("River Inn")
        self.assertIn("2024-05", hotel)
        self.assertIn("Occupancy 0%  |  ADR unknown", hotel)
        self.assertNotIn("2024-04", hotel)
        self.assertNotIn("$230", hotel)
        market = self.report("River Inn", scope="in_county_market")
        self.assertIn("2024-04", market)
        self.assertIn("Occupancy 63%  |  ADR $100.00  |  RevPAR $63.00 (derived)", market)
        self.assertNotIn("2024-05", market)

    def testInvalidLaterImportRollsBackEarlierTableReplacement(self):
        self.writeRows(BUILD_FILE, [self.buildRow()])
        refreshEvidence(self.evidence, self.folder)
        self.writeRows(BUILD_FILE, [dict(self.buildRow(), cost_usd="12000000")])
        self.writeRows(MONTH_FILE, [dict(hotel="New Hotel", county="Hart", period="2024-13",
                       scope="subject", market_id="subject", occupancy_pct="50", adr_usd="100", revpar_usd="",
                       report_type="owner", source="owner report", locator="p. 2")])
        with self.assertRaisesRegex(ValueError, "row 2"):
            refreshEvidence(self.evidence, self.folder)
        self.assertEqual(constructionPoints(self.evidence)[0]["cost_usd"], 10000000)
        self.assertEqual(self.evidence.execute("SELECT count(*) FROM monthly_performance").fetchone()[0], 0)
