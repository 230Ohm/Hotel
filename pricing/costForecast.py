"""Nominal year-of-project land and construction scenarios for the Kentucky estimator."""

import csv
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from itertools import combinations
from math import exp, expm1, isfinite, log
from pathlib import Path
from statistics import fmean, median


from historyInfo.researchFiles import openResearchCsv, researchSnapshot, researchVersion


INDEX_FILE = "Kentucky_construction_price_index.csv"
INDEX_SERIES = "PCU2365002365002"
INDEX_SOURCE = "https://fred.stlouisfed.org/series/PCU2365002365002"


@dataclass(frozen=True)
class CostForecast:
    amount: float | None
    factor: float | None
    annualPct: float | None
    method: str
    note: str
    count: int = 0
    startYear: int | None = None
    endYear: int | None = None


def checkYears(projectYear, baseYear):
    base = date.today().year if baseYear is None else baseYear
    values = []
    for value in (projectYear, base):
        if isinstance(value, bool):
            raise ValueError("Enter a four-digit whole calendar year.")
        try:
            year = int(str(value).strip())
        except (ValueError, TypeError):
            raise ValueError("Enter a four-digit whole calendar year.") from None
        if not 1000 <= year <= 9999:
            raise ValueError("Enter a four-digit whole calendar year.")
        values.append(year)
    return tuple(values)


def fitLogTrend(yearly):
    """Theil–Sen line in log prices, centered to keep the intercept interpretable."""
    center = max(yearly)
    points = sorted((year - center, log(value)) for year, value in yearly.items())
    slope = median((b - a) / (j - i) for (i, a), (j, b) in combinations(points, 2))
    intercept = median(value - slope * year for year, value in points)
    return center, intercept, slope


def validationNote(yearly):
    """Sequential forecasts using only previous years; includes gaps between available years."""
    prior = {}
    errors = []
    for year, actual in sorted(yearly.items()):
        if len(prior) >= 4:
            center, intercept, slope = fitLogTrend(prior)
            predicted = exp(intercept + slope * (year - center))
            errors.append(abs(predicted - actual) / actual)
        prior[year] = actual
    if not errors:
        return ""
    return (
        f" Historical forward tests on {len(errors)} annual observations had "
        f"{median(errors):.0%} median absolute percentage error."
    )


def forecastLand(estimate, acres, projectYear, baseYear=None):
    """Use the already filtered LandMarket result, obtained as of the base date."""
    project, base = checkYears(projectYear, baseYear)
    status = estimate.status
    amount = estimate.amount
    if status == "owner quote":
        return CostForecast(
            amount, 1.0, None, status, f"Owner's parcel price is treated as a {project} dollar amount."
        )
    records = getattr(estimate, "basisRecords", ()) or estimate.records
    if any(int(r.date[:4]) > base for r in records):
        raise ValueError("Select land evidence available by the base year.")
    if project < base:
        return CostForecast(
            None,
            None,
            None,
            status,
            f"Land records selected as of {base} cannot establish a {project} historical budget.",
        )
    details = getattr(estimate, "basisNote", "")
    donors = getattr(estimate, "donorEstimates", ())
    if donors:
        projections = [forecastLand(donor, acres, project, base) for donor in donors]
        total = fmean(row.amount for row in projections)
        trendNames = [donor.county for donor, row in zip(donors, projections) if row.annualPct is not None]
        if trendNames:
            details += (
                f" {project} adjusts independently supported donor trends for " + ", ".join(trendNames) + "."
            )
            details += " Other donor values are held flat." if len(trendNames) != len(donors) else ""
        else:
            details += f" The donor allowance is held flat in {project} dollars; no supported sale trend."
        return CostForecast(total, None, None, status, details, len(records))
    metro = getattr(estimate, "metroMembers", ())
    area = estimate.county if metro else f"{estimate.county} County"
    allowed = set(metro) if metro else {estimate.county}
    sales = [r for r in records if r.kind == "sale" and r.county in allowed]
    prices = defaultdict(list)
    for record in sales:
        prices[int(record.date[:4])].append(record.pricePerAcre)
    count = len(sales)
    start, end = min(prices, default=None), max(prices, default=None)
    if status in {"listing scenario", "local asking median", "commercial asking"}:
        note = (details + " " if details else "") + (
            f"Asking allowance held at face value in {project}. Availability and future price are unconfirmed."
        )
    elif status in {"sale reference", "commercial sale reference", "hotel project sale references"}:
        note = (details + " " if details else f"{area} has {count} qualifying closed sale(s). ") + (
            "Sale reference held at face value."
            if amount is not None
            else "Choose a local parcel reference or enter its price."
        )
    elif amount is None:
        note = f"Local land price needed for {area}."
    elif len(prices) < 4 or count < 5 or base - end > 2 or project - end > end - start:
        note = (
            f"{area} land benchmark from {count} completed comparable sales in {start}–{end}."
            if project == base
            else f"{area} has {count} eligible sales across {len(prices)} years. Available "
            f"history does not support a trend to {project}; the historical benchmark is held flat."
        )
    else:
        yearly = {year: median(values) for year, values in prices.items()}
        center, intercept, slope = fitLogTrend(yearly)
        factor = exp(slope * (project - base))
        perAcre = exp(intercept + slope * (project - center))
        projected = perAcre * float(acres)
        annual = 100 * expm1(slope)
        note = (
            f"{area} land regression uses {count} closed sales in {len(yearly)} years "
            f"({start}–{end}), fitting annual median prices per acre. Trend {annual:+.1f}% per year. "
            f"{project} estimate ${perAcre:,.0f}/acre. The unadjusted historical site benchmark is "
            f"${amount:,.0f}." + validationNote(yearly)
        )
        method = "metro land regression" if metro else "county land regression"
        if len(metro) > 1:
            note += " Metro observations may reflect changes in which counties sold parcels in each year."
        return CostForecast(projected, factor, annual, method, note, count, start, end)
    return CostForecast(amount, 1.0 if amount is not None else None, None, status, note, count, start, end)


@lru_cache(maxsize=4)
def readIndex(path, version):
    observed = {}
    with openResearchCsv(path) as stream:
        for row in csv.DictReader(stream):
            if row["series"] != INDEX_SERIES:
                continue
            period = date.fromisoformat(row["period"])
            value = float(row["index"])
            key = period.year, period.month
            if key in observed or not isfinite(value) or value <= 0:
                raise ValueError(f"Check the construction price index for {period:%Y-%m}.")
            observed[key] = value
    return observed


def forecastConstruction(dataDir, projectYear, baseYear=None, asOf=None):
    """Scale a base-year hard construction or site-work quote by the regional output trend."""
    project, base = checkYears(projectYear, baseYear)
    if project == base:
        return CostForecast(
            None,
            1.0,
            None,
            "base-year budget",
            f"Hard construction and site work use their {base} budget amounts.",
        )
    unavailable = "construction forecast unavailable"
    path = Path(dataDir) / INDEX_FILE
    when = date.fromisoformat(asOf) if isinstance(asOf, str) else asOf or date.today()
    with researchSnapshot(path.parent, path.parent, when):
        version = researchVersion(path)
        if version is None:
            return CostForecast(
                None,
                None,
                None,
                unavailable,
                "South Census Region construction price history is missing. Use a project-year quote.",
            )
        observed = readIndex(path, version)
    periods = [key for key in observed if key <= (when.year, when.month)]
    if not periods:
        return CostForecast(
            None,
            None,
            None,
            unavailable,
            f"No regional construction prices available through {when:%Y-%m}. Use a project-year quote.",
        )
    endYear, month = max(periods)
    monthLabel = date(endYear, month, 1).strftime("%B")
    if max(base, project) <= endYear:
        if (base, month) not in observed or (project, month) not in observed:
            return CostForecast(
                None,
                None,
                None,
                unavailable,
                f"Observed {monthLabel} construction index missing for {base} or {project}.",
            )
        factor = observed[project, month] / observed[base, month]
        note = (
            f"Observed BLS South Census Region nonresidential construction index change from "
            f"{monthLabel} {base} to {monthLabel} {project}: {(factor - 1):+.1%}. Series {INDEX_SERIES}."
        )
        return CostForecast(
            None, factor, None, "observed regional index", note, 2, min(base, project), max(base, project)
        )
    if project < base or base <= endYear and (base, month) not in observed:
        return CostForecast(
            None,
            None,
            None,
            unavailable,
            "Construction index unavailable for the requested budget base. Use a project-year quote.",
        )
    yearly = {
        year: observed[year, month] for year in range(endYear - 9, endYear + 1) if (year, month) in observed
    }
    start = min(yearly)
    if len(yearly) < 4 or when.year - endYear > 2 or project - endYear > endYear - start:
        return CostForecast(
            None,
            None,
            None,
            unavailable,
            f"Regional construction history ({start}–{endYear}) is insufficient for {project}. "
            "Use a project-year construction quote.",
            len(yearly),
            start,
            endYear,
        )
    _, _, slope = fitLogTrend(yearly)
    annual = 100 * expm1(slope)
    observedFactor = observed[endYear, month] / observed[base, month] if base <= endYear else 1.0
    factor = observedFactor * exp(slope * (project - max(base, endYear)))
    bridge = (
        f"Observed change from {base} to {endYear}: {(observedFactor - 1):+.1%}. " if base < endYear else ""
    )
    note = (
        f"BLS South Census Region new nonresidential building price index, {INDEX_SERIES}. "
        f"Regression uses {len(yearly)} {monthLabel} observations, {start}–{endYear}: {annual:+.1f}%/year. "
        + bridge
        + f"A {base} hard construction or site-work budget changes by {(factor - 1):+.1%} for {project}."
        + validationNote(yearly)
    )
    return CostForecast(
        None, factor, annual, "regional construction regression", note, len(yearly), start, endYear
    )
