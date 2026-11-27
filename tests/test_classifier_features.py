import csv
from datetime import date
from pathlib import Path
import tempfile
import unittest

from classifier.classifierFeatures import HotelFeatureStore
from historyInfo.propertyEvidence import openEvidence
from classifier.storage import connect


class ClassifierFeaturesTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.db = connect(self.folder / "sales.sqlite")
        self.evidence = openEvidence(self.folder)
        self.addCleanup(self.db.close)
        self.addCleanup(self.evidence.close)
        self.db.executemany("INSERT INTO counties VALUES(?,?,'')", [("21001", "Adair"), ("21067", "Fayette")])
        self.db.executemany("""INSERT INTO sites(site_id,fips,name,street,city,zip5) VALUES (?,?,?,?,?,'')""",
                            [("a", "21001", "Hotel A", "A street", "Columbia"), ("b", "21067", "Hotel B", "B street", "Lexington")])

    def writeCsv(self, name, rows):
        with (self.folder / name).open("w", newline="", encoding="utf8") as stream:
            writer = csv.DictWriter(stream, rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)

    def addSale(self, identifier, period, price, source):
        self.db.execute("""INSERT INTO events
            (event_id,site_id,fips,label,street,period,kind,price,source,price_basis,note)
            VALUES (?,'a','21001','Hotel A','A street',?,'Reported sale',?,?,'County deed','')""",
                        (identifier, period, price, source))

    def readStore(self):
        return HotelFeatureStore(self.db, self.evidence, self.folder)

    def testEarlierPriceAndLabelNeedPublicRelease(self):
        self.addSale("old", "2010-03-10", 1000000, "old source")
        self.addSale("recent", "2018-12-10", 2000000, "recent source")
        self.addSale("current", "2020-01-31", 3200000, "current source")
        self.writeCsv("Kentucky_classifier_source_dates.csv", [
            {"source": "old source", "available_by": "2012-06-30"},
            {"source": "recent source", "available_by": "2021-12-31"},
            {"source": "current source", "available_by": "2022-01-01"},
        ])
        store = self.readStore()
        self.assertEqual([s.price for s in store.trainingSamples(date(2020, 6, 1))], [1000000])
        self.assertNotIn("priorSaleAmount", store.featuresFor("Adair", date(2011, 1, 1), "a"))
        current = store.trainingSamples(date(2023, 1, 1))[-1]
        self.assertEqual(current.features["priorSaleAmount"], 1000000)
        self.assertAlmostEqual(current.features["yearsSincePriorSale"], 9.90, places=1)
        self.assertNotIn("sqft", current.features)
        self.assertNotIn("priorSaleAmount", store.featuresFor("Fayette", date(2023, 1, 1), "b"))
        with self.assertRaises(ValueError):
            store.featuresFor("Fayette", date(2023, 1, 1), "a")

    def testGroupedAndUndatedTransactionsCannotBecomeLabels(self):
        self.addSale("bundle", "2020-01-31", 3200000, "deed")
        self.addSale("announcement", "2020-02 announcement", 3000000, "deed")
        self.addSale("closed", "2020-03-01", 2600000, "deed")
        self.writeCsv("Kentucky_property_values.csv", [{"event_id": "bundle", "transaction_group_id": "multiple hotels"}])
        samples = self.readStore().trainingSamples(date(2021, 1, 1))
        self.assertEqual([s.price for s in samples], [2600000])
        self.assertNotIn("priorSaleAmount", samples[0].features)

    def testCompletedUnsoldPropertyGetsPhysicalAttributes(self):
        self.writeCsv("Kentucky_hotel_new_builds.csv", [dict(build_id="a1", site_id="a",county="Adair",hotel_name="Hotel A",
            opening_period="2018-06",documented_build_year="",rooms="125",documented_area_sqft="",opening_or_build_source_url="builder")])
        self.writeCsv("Kentucky_classifier_source_dates.csv", [dict(source="builder", available_by="2018-07-01")])
        self.evidence.execute("INSERT INTO construction VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                              ("a1","Adair","Hotel A","2018-06",70000,39000000,None,"reported_cost",1,
                               "hotel","completed project","builder","builder","p.5"))
        store = self.readStore()
        self.assertNotIn("buildCost", store.featuresFor("Adair", date(2018, 5, 1), "a"))
        features = store.featuresFor("Adair", date(2019, 1, 1), "a")
        self.assertEqual((features["rooms"], features["sqft"], features["buildCost"]), (125,70000,39000000))
        self.assertEqual(store.trainingSamples(), [])

    def testLocalCalendarMonthRequiresReleasedMatchingGeography(self):
        self.writeCsv("Kentucky_classifier_source_dates.csv", [dict(source="market release", available_by="2024-05-25")])
        self.evidence.execute("INSERT INTO monthly_performance VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                              ("Fayette","Fayette hotel market","2024-04","in_county_market","fy",70,125,None,
                               "star","market release","p.2"))
        annual = dict(county="Fayette",county_fips="21067",geography_fips="21067",geography_evidence="entire county",
                      evidence_type="countywide",year="2023",period_start="2023-01-01",period_end="2023-12-31",
                      market_id="fy",source="market release",room_rate_usd="110",occupancy_pct="60")
        self.writeCsv("Kentucky_STAR_annual.csv", [annual])
        store = self.readStore()
        self.assertNotIn("marketMonthlyAdr", store.featuresFor("Fayette", date(2024, 5, 20), "b"))
        f = store.featuresFor("Fayette", date(2024, 5, 26), "b")
        self.assertEqual((f["marketAdr"],f["marketOccupancy"],f["marketMonthlyAdr"],f["marketMonthlyOccupancy"]), (110,60,125,70))
        self.assertNotIn("hotelMonthlyAdr", f)
        self.assertNotIn("marketMonthlyAdr", store.featuresFor("Adair", date(2024, 5, 26), "a"))

    def testCurrentDirectoryRoomsRequireUnambiguousSiteAndCurrentValuation(self):
        clean = dict(site_id="a", county="Adair", listed_rooms="70", identity_review="")
        self.writeCsv("Kentucky_hotel_directory.csv", [clean, dict(clean, site_id="b", county="Fayette",
                                                                   identity_review="multiple hotel names")])
        store = self.readStore()
        self.assertEqual(store.featuresFor("Adair", store.readDate, "a")["rooms"], 70)
        self.assertNotIn("rooms", store.featuresFor("Adair", date(2015, 1, 1), "a"))
        self.assertNotIn("rooms", store.featuresFor("Fayette", store.readDate, "b"))
