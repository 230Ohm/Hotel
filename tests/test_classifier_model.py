import unittest
from dataclasses import replace
from datetime import date

from classifier.classifierModel import HotelSample, TIERS, evaluateClassifier, evaluateRecentYears, fitClassifier


def example(index, year=2020, siteId=None):
    sqft = 12_000 + index * 6_000
    return HotelSample(siteId or str(index), "Hart", year, sqft * 100,
                       {"sqft": sqft, "rooms": 18 + 9 * index, "county": "Hart"})


class ClassifierModelTests(unittest.TestCase):
    def testOrderedProbabilitiesAndSparseUnseenValues(self):
        samples = [example(i) for i in range(15)]
        samples[0].features["oneOff"] = 500
        for sample in samples[:7]:
            sample.features["brand"] = "Brand A"
        model = fitClassifier(samples)
        self.assertEqual(model.featureKeys, ("brand", "rooms", "sqft"))
        rates = []
        for value in (2_000, 35_000, 68_000, 999_999):
            pred = model.predict({"sqft": value, "brand": "Unseen"})
            self.assertEqual(pred.usedFeatures, ("sqft",))
            self.assertEqual(tuple(pred.probabilities), TIERS)
            self.assertAlmostEqual(sum(pred.probabilities.values()), 1)
            self.assertTrue(all(0 <= p <= 1 for p in pred.probabilities.values()))
            rates.append(pred.probabilities["Upper"])
        self.assertEqual(rates, sorted(rates))
        self.assertEqual(model.predict({}), model.predict({"sqft": float("nan"), "brand": "Unseen"}))

    def testTiedPricesKeepThreeSupportedTiers(self):
        samples = [HotelSample(str(i), "Hart", 2020, price, {}) for i, price in enumerate([1] * 12 + [2, 3])]
        model = fitClassifier(samples)
        self.assertEqual(model.cutoffs, (1, 2))
        self.assertEqual(model.predict({}).tier, "Lower")
        self.assertEqual(model.featureKeys, ())
        with self.assertRaisesRegex(ValueError, "three distinct"):
            fitClassifier(samples[:-1])
        with self.assertRaisesRegex(ValueError, "positive"):
            fitClassifier([HotelSample("s", "Hart", 2020, float("inf"), {})])

    def testHoldoutUsesOnlyEarlierOtherPropertiesForBothFitsAndCutoffs(self):
        training = [example(i) for i in range(12)]
        overlap = example(50, year=2021, siteId="future-sale")
        tests = [example(99, year=2022, siteId="future-sale"), example(4, year=2022, siteId="held")]
        tests[1].features.pop("sqft")
        undated = example(75, year=None, siteId="undated")
        future = example(45, year=2023, siteId="future")
        report = evaluateClassifier(training + [overlap, undated, future] + tests, 2022)
        self.assertEqual(report.trainCount, len(training))
        self.assertEqual(report.testCount, 2)
        self.assertEqual(report.cutoffs, fitClassifier(training).cutoffs)
        self.assertEqual(sum(report.support.values()), 2)
        self.assertEqual(report.knownAreaTestCount, 1)
        self.assertTrue(0 <= report.full.meanTierError <= 2)
        self.assertTrue(0 <= report.full.balancedAccuracy <= 1)
        self.assertIsNotNone(report.fullKnownArea)
        self.assertIsNotNone(report.areaOnlyKnownArea)
        self.assertEqual(evaluateClassifier(training + tests).year, 2022)
        with self.assertRaisesRegex(ValueError, "holdout"):
            evaluateClassifier(training + tests, 2020)

    def testWalkForwardUsesBoundedYearsAndWeightsScoresBySaleCount(self):
        earlier = [example(i, 2017) for i in range(6)]
        beforeWindow = [example(30, 2019, "repeat")]
        firstYear = [example(i, 2020, f"early-{i}") for i in range(20, 26)]
        lastYear = [example(4, 2024, "repeat")]
        future = [example(50, 2025, "outside")]
        rows = earlier + beforeWindow + firstYear + lastYear + future
        report = evaluateRecentYears(rows, 2024)
        self.assertEqual(report.years, (2020, 2024))
        self.assertEqual(report.skippedYears, (2021, 2022, 2023))
        self.assertEqual(report.testCount, 7)
        first, last = report.folds
        self.assertEqual(first.testCount, 6)
        self.assertEqual(first.trainCount, len(earlier) + len(beforeWindow))
        self.assertEqual(last.trainCount, len(earlier) + len(firstYear))
        self.assertNotEqual(first.cutoffs, last.cutoffs)
        for name in ("full", "areaOnly", "majority"):
            a, b, combined = (getattr(item, name) for item in (first, last, report))
            self.assertAlmostEqual(combined.accuracy, (6 * a.accuracy + b.accuracy) / 7)
            self.assertAlmostEqual(combined.meanTierError, (6 * a.meanTierError + b.meanTierError) / 7)
        with self.assertRaisesRegex(ValueError, "No eligible holdouts"):
            evaluateRecentYears(rows, 2005)

    def testPublicationDateLimitsHistoricalTrainingOnly(self):
        earlier = [example(i, 2019) for i in range(6)]
        known = replace(example(26, 2018, "known"), availableOn=date(2021, 12, 31))
        newYearsDay = replace(example(27, 2018, "on-cutoff"), availableOn=date(2022, 1, 1))
        late = replace(example(29, 2018, "late"), availableOn=date(2024, 4, 1))
        laterSale = replace(example(28, 2022, "new-site"), availableOn=date(2023, 6, 1))
        rows = earlier + [known, newYearsDay, late, laterSale]
        single = evaluateClassifier(rows, 2022)
        self.assertEqual(single.trainCount, 7)
        self.assertEqual(single.testCount, 1)
        self.assertEqual(single.cutoffs, fitClassifier(earlier + [known]).cutoffs)
        self.assertEqual(evaluateRecentYears(rows, 2022, span=1).folds, (single,))


if __name__ == "__main__":
    unittest.main()
