"""Classify a hotel by floor area, then price it using sales in the predicted tier."""

from dataclasses import dataclass
from math import ceil, log
from statistics import mean, median

from regression import Line, Sale, fit


TIERS = ("Lower", "Middle", "Upper")


def priceTier(price, cutoffs):
    lower, upper = cutoffs
    if price <= lower:
        return "Lower"
    if price <= upper:
        return "Middle"
    return "Upper"


@dataclass(frozen=True)
class Specialist:
    center: float  # Mean log floor area of the training sales in this price tier.
    count: int
    line: Line | None


@dataclass(frozen=True)
class Prediction:
    tier: str
    price: float
    global_price: float
    fallback: str = ""


@dataclass(frozen=True)
class TierModel:
    global_line: Line
    cutoffs: tuple[float, float]
    specialists: dict[str, Specialist]

    def predict(self, sqft: float) -> Prediction:
        global_price = self.global_line.predict(sqft)  # Also validates the input.
        log_area = log(sqft)
        tier = min(self.specialists, key=lambda t: abs(log_area - self.specialists[t].center))
        line = self.specialists[tier].line
        if line is None:
            reason = "too few distinct properties or floor areas in the predicted tier"
        elif not line.min_sqft <= sqft <= line.max_sqft:
            reason = "floor area outside the predicted tier's training range"
        else:
            return Prediction(tier, line.predict(sqft), global_price)
        return Prediction(tier, global_price, global_price, reason)


def fitTwoStage(sales: list[Sale]) -> TierModel:
    global_line = fit(sales)
    prices = sorted(s.price for s in sales)
    cutoffs = (prices[ceil(len(prices) / 3) - 1], prices[ceil(2 * len(prices) / 3) - 1])
    specialists = {}
    for tier in TIERS:
        group = [s for s in sales if priceTier(s.price, cutoffs) == tier]
        if not group:
            continue  # Equal prices stay together, so a tier can be empty.
        center = mean(log(s.sqft) for s in group)
        enough_data = len({s.site_id for s in group}) >= 3 and len({s.sqft for s in group}) >= 2
        specialists[tier] = Specialist(center, len(group), fit(group) if enough_data else None)
    return TierModel(global_line, cutoffs, specialists)


@dataclass(frozen=True)
class TestResult:
    sale: Sale
    actual_tier: str
    prediction: Prediction
    benchmark: float


@dataclass(frozen=True)
class Evaluation:
    model: TierModel
    median_price_per_sqft: float
    results: list[TestResult]

    @property
    def two_stage_mae(self):
        return mean(abs(r.prediction.price - r.sale.price) for r in self.results)

    @property
    def global_mae(self):
        return mean(abs(r.prediction.global_price - r.sale.price) for r in self.results)

    @property
    def benchmark_mae(self):
        return mean(abs(r.benchmark - r.sale.price) for r in self.results)


def evaluate(sales: list[Sale], year: int = 2025) -> Evaluation:
    """Fit cutoffs, classifier, specialists and both benchmarks on earlier properties only."""
    held_out = [s for s in sales if s.year == year]
    if not held_out:
        raise ValueError(f"No eligible dated sales for the {year} holdout.")
    held_out_sites = {s.site_id for s in held_out}
    earlier = [s for s in sales if s.year is not None and s.year < year
               and s.site_id not in held_out_sites]
    model = fitTwoStage(earlier)
    unit_price = median(s.price / s.sqft for s in earlier)
    results = [TestResult(s, priceTier(s.price, model.cutoffs), model.predict(s.sqft), unit_price * s.sqft)
               for s in held_out]
    return Evaluation(model, unit_price, results)
