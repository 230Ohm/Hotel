"""Check that corrections reach the normal build/sale readers without changing source files."""

from contextlib import closing
import csv
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from classifier import storage
from historyInfo.csv_import import importData
from historyInfo.hotelCatalog import readCatalogRecords, saveCatalogRecord
from historyInfo.propertyEvidence import constructionPoints, openEvidence, refreshEvidence
from pricing.costForecast import forecastConstruction, INDEX_FILE, INDEX_SERIES
from pricing.localCosts import readTaxRates
from pricing.taxProjection import estimateCountyTax
from pricing.estimatorService import historicalSamples, loadEstimator
from pricing.hotelSaleHistory import readHotelSaleHistory


class CatalogIntegrationTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.write("Kentucky_120_county_comparison.csv", dict(
            county="Jefferson", county_fips="21111", tourism_region_2025="Louisville"))
        self.write("Kentucky_hotel_directory.csv", dict(
            site_id="site-A", county="Jefferson", county_fips="21111", listed_name="Market Inn",
            street="15 Market St", city="Louisville", zip5="40202", other_listed_names=""))
        self.write("Kentucky_property_values.csv", dict(
            event_id="sale-A", site_id="site-A", county="Jefferson", county_fips="21111",
            property_or_report_label="Market Inn", street="15 Market St", period_or_date="2019-05-01",
            kind="Reported sale", sale_price_usd="4000000", estimated_sale_usd="", appraisal_usd="",
            rooms_at_event="50", reported_building_sqft="45000", source_url="Deed book", price_basis="County recorded price", note=""))
        self.write("Kentucky_build_area_evidence.csv", dict(
            project_id="project-A", site_id="site-A", county="Jefferson", hotel="Market Inn",
            period="2016", sqft="45000", cost_usd="3000000", cost_high_usd="", cost_kind="reported_cost",
            benchmark="yes", area_scope="Whole building", cost_scope="Whole project",
            area_source="Architect plan", cost_source="Certified final account", locator="Page 1"))

    def write(self, filename, fields):
        with (self.folder / filename).open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, list(fields))
            writer.writeheader()
            writer.writerow(fields)

    def record(self, filename):
        return next(r for r in readCatalogRecords(self.folder, "site-A") if r["source"] == filename)

    def testAreaGraphSaleModelAndHistoricalReplayUseCorrectVersions(self):
        prices = self.folder / "Kentucky_property_values.csv"
        original = prices.read_bytes()
        app = loadEstimator(self.folder, sync=True)
        self.assertEqual(app.samples[0].price, 4_000_000)
        saveCatalogRecord(self.folder, self.record(prices.name), {"sale_price_usd": "5250000"})
        saveCatalogRecord(self.folder, self.record("Kentucky_build_area_evidence.csv"), {"cost_usd": "3500000"})
        app = loadEstimator(self.folder, sync=True)
        self.assertEqual(prices.read_bytes(), original)
        self.assertEqual(app.samples[0].price, 5_250_000)
        self.assertEqual(loadEstimator(self.folder, date.today() - timedelta(days=1)).samples[0].price, 4_000_000)
        self.assertEqual(historicalSamples(self.folder)(2021)[0].price, 4_000_000)
        # The user can also reopen the study using the DB after its ingested CSVs are moved.
        for source in self.folder.glob("*.csv"):
            source.rename(source.with_suffix(".archived"))
        self.assertEqual(loadEstimator(self.folder, sync=True).samples[0].price, 5_250_000)
        history = readHotelSaleHistory(self.folder, date.min, date.max)
        self.assertEqual(history["Jefferson"][0]["price"], 5_250_000)
        with closing(storage.connect(self.folder / "hotels.sqlite3")) as db, closing(openEvidence(self.folder)) as evidence:
            importData(db, self.folder)
            refreshEvidence(evidence, self.folder, db)
            self.assertEqual([row.price for row in storage.trainingSales(db)], [5_250_000])
            self.assertEqual([row["cost_usd"] for row in constructionPoints(evidence)], [3_500_000])

    def testLocalTaxAndConstructionIndexCachesRefreshAfterCorrection(self):
        taxFile = "Kentucky_property_tax_rates.csv"
        columns = ("county", "year", "id", "kind", "name", "realRate", "tangibleRate", "source", "notes")
        with (self.folder / taxFile).open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(columns)
            for kind, name, rate in (("state", "State", 10), ("county", "Countywide total", 20),
                                     ("school", "General Jefferson County", 50)):
                writer.writerow(("Jefferson", 2023, kind, kind, name, rate, rate, "Book", ""))
        with (self.folder / INDEX_FILE).open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(("series", "period", "index", "source"))
            for year, index in ((2022, 100), (2023, 130)):
                writer.writerow((INDEX_SERIES, f"{year}-01-01", index, "Regional index"))
        loadEstimator(self.folder, sync=True)
        basis = {"mode": "build", "realAssessment": 100_000, "tangibleAssessment": 0}
        self.assertEqual(estimateCountyTax(self.folder, "Jefferson", 2023, basis)["amount"], 800)
        self.assertEqual(forecastConstruction(self.folder, 2023, 2022).factor, 1.3)
        taxes = readCatalogRecords(self.folder, "@county:" + taxFile)
        county = next(row for row in taxes if row["values"]["kind"] == "county")
        saveCatalogRecord(self.folder, county, {"realRate": "35"})
        index = next(row for row in readCatalogRecords(self.folder, "@county:" + INDEX_FILE)
                     if row["values"]["period"] == "2023-01-01")
        saveCatalogRecord(self.folder, index, {"index": "145"})
        self.assertEqual(estimateCountyTax(self.folder, "Jefferson", 2023, basis)["amount"], 950)
        self.assertIn(35, [row["realRate"] for row in readTaxRates(self.folder, "Jefferson")])
        self.assertEqual(forecastConstruction(self.folder, 2023, 2022).factor, 1.45)
        self.assertEqual(forecastConstruction(self.folder, 2023, 2022, asOf=date(2024, 1, 1)).factor, 1.3)
