"""Whole-hotel sale-price regression. All prices are nominal US dollars."""

from dataclasses import dataclass
from math import fsum, isfinite


@dataclass(frozen=True)
class Sale:
    event_id: str
    site_id: str
    year: int | None
    county: str
    sqft: int
    price: float


@dataclass(frozen=True)
class Line:
    intercept: float
    slope: float
    count: int
    min_sqft: int
    max_sqft: int

    def predict(self, sqft: float) -> float:
        if not isfinite(sqft) or sqft <= 0:
            raise ValueError("Floor area must be a positive, finite number.")
        return self.intercept + self.slope * sqft


def fit(sales: list[Sale]) -> Line:
    """Minimize the sum of squared dollar errors using centered observations."""
    if len(sales) < 2:
        raise ValueError("The model needs at least two sales with different floor areas.")
    mean_area = fsum(s.sqft for s in sales) / len(sales)
    mean_price = fsum(s.price for s in sales) / len(sales)
    area_variation = fsum((s.sqft - mean_area) ** 2 for s in sales)
    if area_variation == 0:
        raise ValueError("The model needs at least two distinct floor areas.")
    covariance_sum = fsum((s.sqft - mean_area) * (s.price - mean_price) for s in sales)
    slope = covariance_sum / area_variation
    areas = [s.sqft for s in sales]
    return Line(mean_price - slope * mean_area, slope, len(sales), min(areas), max(areas))
