import csv
from collections import defaultdict
from datetime import date
from pathlib import Path
import tempfile
import unittest

from classifier.classifierCosts import addCostEvidence
from classifier.classifierFeatures import HotelFeatureStore


class ClassifierCostTests(unittest.TestCase):
    def testScopedCostsAndZeroAreDatedAndDisagreementsStayUnknown(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            builds = [dict(build_id="new", county="Hart", site_id="site", opening_period="2021–2022",
                           documented_build_year="", reviewed_through="2024-11-30")]
            source = dict(cost_id="private", build_id="new", county="Hart", source_url="report",
                          classifier_scope="hotel", classifier_cost_basis="budget",
                          land_usd="0", hard_building_usd="10000", soft_cost_usd="500",
                          ffe_usd="1000", project_total_usd="", hotel_component_usd="")
            costs = [source, source, dict(source, cost_id="mixed", classifier_scope="mixed", soft_cost_usd="90000"),
                     dict(source, cost_id="conflict", source_url="second", soft_cost_usd="700"),
                     dict(source, cost_id="mixed-breakout", classifier_scope="hotel_component",
                          hotel_component_usd="12000", project_total_usd="99000")]
            for name, rows in (("Kentucky_hotel_new_builds.csv", builds), ("Kentucky_hotel_build_costs.csv", costs)):
                with (folder / name).open("w", encoding="utf-8", newline="") as out:
                    writer = csv.DictWriter(out, fieldnames=rows[0])
                    writer.writeheader()
                    writer.writerows(rows)
            store = HotelFeatureStore.__new__(HotelFeatureStore)
            store.sites = {"site": {"county": "Hart", "city": "Horse Cave"}}
            store.counties, store.countyMarkets, store.marketCities = {"Hart"}, set(), {}
            store.observations, store.opened = defaultdict(list), defaultdict(set)
            store.countyCosts, store.listedRooms = defaultdict(list), {}
            store.readDate = date(2025, 8, 1)
            store.releaseDates = {"report": date(2023, 2, 1), "second": date(2024, 7, 1)}
            addCostEvidence(store, folder)
            self.assertFalse(any(k.startswith("budget") for k in store.featuresFor("Hart", date(2022, 3, 1), "site")))
            self.assertFalse(any(k.startswith("budget") for k in store.featuresFor("Hart", date(2023, 1, 15), "site")))
            early = store.featuresFor("Hart", date(2023, 4, 1), "site")
            self.assertEqual((early["budgetLand"], early["budgetFfe"], early["budgetSoftCost"]), (0, 1000, 500))
            self.assertEqual(early["budgetHotelComponent"], 12000)
            self.assertNotIn("buildCost", early)
            self.assertNotIn("buildBudget", early)
            later = store.featuresFor("Hart", date(2025, 1, 1), "site")
            self.assertNotIn("budgetSoftCost", later)
            self.assertEqual(later["budgetHardCost"], 10000)
