"""Ordinal classification of whole-hotel sale prices from dated hotel features."""

from collections import Counter
from dataclasses import dataclass
from datetime import date
from math import asinh, exp, isfinite, log
from statistics import mean, pstdev


TIERS = ("Lower", "Middle", "Upper")


@dataclass(frozen=True)
class HotelSample:
    siteId: str
    county: str
    year: int | None
    price: float
    features: dict
    availableOn: date | None = None


def trainingCutoffs(prices):
    """Place both cuts near the training tertiles, leaving every price tie in one tier."""
    counts = Counter(prices)
    boundaries = sorted(counts)[:-1]
    if len(boundaries) < 2:
        raise ValueError("The classifier needs at least three distinct positive sale prices.")
    ranks = []
    total = 0
    for price in boundaries:
        total += counts[price]
        ranks.append(total)
    n = sum(counts.values())
    low = min(range(len(ranks) - 1), key=lambda i: abs(3 * ranks[i] - n))
    high = min(range(low + 1, len(ranks)), key=lambda i: abs(3 * ranks[i] - 2 * n))
    return boundaries[low], boundaries[high]


def tierIndex(price, cutoffs):
    return int(price > cutoffs[0]) + int(price > cutoffs[1])


def numeric(value):
    return isinstance(value, (float, int)) and isfinite(value)


@dataclass(frozen=True)
class FeatureSpec:
    key: str
    center: float = 0.0
    scale: float = 0.0
    values: tuple = ()
    presence: bool = False

    def encode(self, value):
        if self.values:
            return [float(value == known) for known in self.values]
        known = numeric(value)
        result = []
        if self.scale:
            standardized = (asinh(value) - self.center) / self.scale if known else 0.0
            result.append(max(-3.0, min(3.0, standardized)))
        if self.presence:
            result.append(float(known))
        return result

    def recognizes(self, value):
        return value in self.values if self.values else numeric(value)


def fitFeatures(samples, featureKeys):
    specs = []
    keys = sorted({key for sample in samples for key in sample.features})
    for key in keys:
        if featureKeys is not None and key not in featureKeys:
            continue
        observed = [sample.features.get(key) for sample in samples]
        numbers = [asinh(v) for v in observed if numeric(v)]
        strings = Counter(v for v in observed if isinstance(v, str) and v.strip())
        if numbers and strings:
            raise ValueError(f"Feature {key} mixes numbers with categorical labels.")
        if len(numbers) >= 2:
            scale = pstdev(numbers)
            presence = len(numbers) < len(samples) - 1
            if scale or presence:
                specs.append(FeatureSpec(key, mean(numbers), scale, presence=presence))
        elif strings:
            # A one-off category gives no evidence that transfers to another property.
            levels = tuple(sorted(v for v, count in strings.items() if 2 <= count < len(samples)))
            if levels:
                specs.append(FeatureSpec(key, values=levels))
    return tuple(specs)


def encodeFeatures(specs, features):
    return [x for spec in specs for x in spec.encode(features.get(spec.key))]


def sigmoid(score):
    if score >= 0:
        return 1.0 / (1.0 + exp(-score))
    odds = exp(score)
    return odds / (1.0 + odds)


@dataclass(frozen=True)
class TierPrediction:
    tier: str
    probabilities: dict
    usedFeatures: tuple


@dataclass(frozen=True)
class HotelClassifier:
    cutoffs: tuple
    specs: tuple
    weights: tuple
    intercepts: tuple
    trainCount: int

    @property
    def featureKeys(self):
        return tuple(spec.key for spec in self.specs)

    def predict(self, features):
        encoded = encodeFeatures(self.specs, features)
        score = sum(w * x for w, x in zip(self.weights, encoded))
        aboveLow, aboveMiddle = (sigmoid(score + intercept) for intercept in self.intercepts)
        probabilities = dict(zip(TIERS, (1 - aboveLow, aboveLow - aboveMiddle, aboveMiddle)))
        # The posterior median minimizes expected absolute distance on ordered tiers.
        tier = TIERS[int(aboveLow > 0.5) + int(aboveMiddle > 0.5)]
        used = tuple(spec.key for spec in self.specs if spec.recognizes(features.get(spec.key)))
        return TierPrediction(tier, probabilities, used)


def fitClassifier(samples, featureKeys=None):
    """Fit two cumulative logits with shared regularized slopes and ordered intercepts.

    The loss is mean binary log loss across both boundaries plus 0.08 * ||w||² / 2.
    The common slopes keep both cumulative probabilities ordered for every input.
    All preprocessing, feature selection and dollar boundaries use this sample only.
    """
    samples = list(samples)
    prices = [sample.price for sample in samples]
    if any(not numeric(price) or price <= 0 for price in prices):
        raise ValueError("Classifier training prices must be positive and finite.")
    cutoffs = trainingCutoffs(prices)
    specs = fitFeatures(samples, featureKeys)
    matrix = [encodeFeatures(specs, sample.features) for sample in samples]
    dimension = len(matrix[0])
    sparseRows = [[(k, value) for k, value in enumerate(row) if value] for row in matrix]
    targets = [(price > cutoffs[0], price > cutoffs[1]) for price in prices]
    n = len(samples)
    positives = [sum(t[j] for t in targets) for j in range(2)]
    intercepts = [log(count / (n - count)) for count in positives]
    weights = [0.0] * dimension
    penalty = 0.08
    meanNorm = mean(sum(value * value for _, value in row) for row in sparseRows)
    # Upper bound on the logistic gradient curvature for a fixed, convergent step.
    step = 1.0 / (penalty + 0.25 * (1.0 + meanNorm))
    for _ in range(500):
        slopeChange = [penalty * weight for weight in weights]
        interceptChange = [0.0, 0.0]
        for row, (yLow, yMiddle) in zip(sparseRows, targets):
            score = sum(weights[k] * x for k, x in row)
            lowError = (sigmoid(score + intercepts[0]) - yLow) / (2 * n)
            middleError = (sigmoid(score + intercepts[1]) - yMiddle) / (2 * n)
            interceptChange[0] += lowError
            interceptChange[1] += middleError
            for k, value in row:
                slopeChange[k] += (lowError + middleError) * value
        if max(abs(change) for change in interceptChange + slopeChange) < 1e-6:
            break
        weights = [w - step * g for w, g in zip(weights, slopeChange)]
        intercepts = [b - step * g for b, g in zip(intercepts, interceptChange)]
    return HotelClassifier(cutoffs, specs, tuple(weights), tuple(intercepts), n)


@dataclass(frozen=True)
class TierMetrics:
    accuracy: float
    meanTierError: float
    balancedAccuracy: float


def scorePredictions(actual, predicted):
    if not actual:
        return None
    misses = [abs(a - b) for a, b in zip(actual, predicted)]
    recalls = [mean(a == b for a, b in zip(actual, predicted) if a == tier) for tier in sorted(set(actual))]
    return TierMetrics(mean(distance == 0 for distance in misses), mean(misses), mean(recalls))


@dataclass(frozen=True)
class ClassifierEvaluation:
    year: int
    trainCount: int
    testCount: int
    support: dict
    cutoffs: tuple
    full: TierMetrics
    areaOnly: TierMetrics
    majority: TierMetrics
    knownAreaTestCount: int
    fullKnownArea: TierMetrics | None
    areaOnlyKnownArea: TierMetrics | None


def eligibleFolds(dated, years, samplesForYear=None):
    for year in years:
        snapshot = samplesForYear(year) if samplesForYear is not None else dated
        testing = [sample for sample in snapshot if sample.year == year and sample.siteId]
        testSites = {s.siteId for s in testing}
        cutoff = date(year, 1, 1)
        # A dated sale can enter historical training only after its price became public.
        training = [s for s in snapshot if s.year is not None and s.year < year and s.siteId and s.siteId not in testSites
                    and (getattr(s, "availableOn", None) is None or s.availableOn < cutoff)]
        if testing and len({s.price for s in training}) >= 3:
            yield year, training, testing


def evaluateFold(year, training, testing):
    model = fitClassifier(training)
    areaModel = fitClassifier(training, featureKeys={"sqft"})
    counts = Counter(tierIndex(s.price, model.cutoffs) for s in training)
    majorityTier = max((1, 0, 2), key=counts.get)
    actual = [tierIndex(s.price, model.cutoffs) for s in testing]
    full = [TIERS.index(model.predict(s.features).tier) for s in testing]
    area = [TIERS.index(areaModel.predict(s.features).tier) for s in testing]
    known = [i for i, s in enumerate(testing) if numeric(s.features.get("sqft")) and s.features["sqft"] > 0]
    actualKnown = [actual[i] for i in known]
    return ClassifierEvaluation(
        year, len(training), len(testing), {tier: actual.count(i) for i, tier in enumerate(TIERS)},
        model.cutoffs, scorePredictions(actual, full), scorePredictions(actual, area),
        scorePredictions(actual, [majorityTier] * len(actual)), len(known),
        scorePredictions(actualKnown, [full[i] for i in known]), scorePredictions(actualKnown, [area[i] for i in known]),
    )


def evaluateClassifier(samples, holdoutYear=None, *, samplesForYear=None):
    """Evaluate a later calendar year, removing every test property from training."""
    dated = [sample for sample in samples if sample.year is not None and sample.siteId]
    years = [holdoutYear] if holdoutYear is not None else sorted({s.year for s in dated}, reverse=True)
    fold = next(eligibleFolds(dated, years, samplesForYear), None)
    if fold is None:
        raise ValueError("No eligible holdout with later sales and three earlier distinct prices at other properties.")
    return evaluateFold(*fold)


@dataclass(frozen=True)
class WalkForwardEvaluation:
    years: tuple
    skippedYears: tuple
    testCount: int
    full: TierMetrics
    areaOnly: TierMetrics
    majority: TierMetrics
    folds: tuple


def evaluateRecentYears(samples, endYear=None, span=5, *, samplesForYear=None):
    """Score each year's sales against that year's earlier training data and cutoffs."""
    if endYear is None:
        endYear = date.today().year - 1
    if not isinstance(endYear, int) or not isinstance(span, int) or not 1 <= span <= endYear:
        raise ValueError("Choose a calendar end year and a positive span in years.")
    dated = [sample for sample in samples if sample.year is not None and sample.siteId]
    window = range(endYear - span + 1, endYear + 1)
    folds = tuple(evaluateFold(*fold) for fold in eligibleFolds(dated, window, samplesForYear))
    if not folds:
        raise ValueError(f"No eligible holdouts in {window.start}–{endYear}. Each needs sales that year "
                         "and three distinct earlier prices at other properties.")
    years = tuple(fold.year for fold in folds)
    total = sum(fold.testCount for fold in folds)

    def weightedMetrics(model):
        # Class recall is balanced within a year, then weighted by its test size.
        weighted = [(fold.testCount / total, getattr(fold, model)) for fold in folds]
        return TierMetrics(sum(w * m.accuracy for w, m in weighted),
                           sum(w * m.meanTierError for w, m in weighted),
                           sum(w * m.balancedAccuracy for w, m in weighted))

    return WalkForwardEvaluation(years, tuple(year for year in window if year not in years), total,
                                 weightedMetrics("full"), weightedMetrics("areaOnly"),
                                 weightedMetrics("majority"), folds)
