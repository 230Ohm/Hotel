"""Limited-service prototype and ten-year Kentucky construction evidence."""

import csv
import re
from calendar import monthrange
from datetime import date
from math import isfinite
from pathlib import Path


HVS_SOURCE = "https://www.hvs.com/article/10219-hvs-us-hotel-development-cost-survey-2025"
CPI_SOURCE = "https://www.bls.gov/regions/mid-atlantic/data/ConsumerPriceIndexAnnualandSemiAnnual_Table.htm"
# HVS 2025 survey, Exhibit 6. National category averages from 2024 project budgets.
PER_ROOM = {"hard": 111_549, "soft": 18_975, "ffe": 16_233, "preOpening": 3_538, "developerFee": 6_755}
CPI = {
    2016: 240.007, 2017: 245.120, 2018: 251.107, 2019: 255.657, 2020: 258.811,
    2021: 270.970, 2022: 292.655, 2023: 304.702, 2024: 313.689, 2025: 321.943,
    2026: 330.724,  # Published January–June average. Full-year 2026 was unavailable at the cutoff.
}
CPI_NOTE = "U.S. all-items CPI-U, annual averages through 2025. 2026 uses the January–June average."
AMOUNT_LABELS = {
    "project_total_usd": "Project total",
    "certified_eligible_cost_usd": "Certified eligible cost",
    "hotel_component_usd": "Hotel component",
    "hard_building_usd": "Hard construction",
    "soft_cost_usd": "Soft costs",
    "ffe_usd": "Furniture, fixtures and equipment",
    "acquisition_usd": "Acquisition",
    "land_usd": "Land",
    "working_capital_usd": "Working capital",
    "financing_cost_usd": "Financing costs",
    "carry_cost_usd": "Carry",
    "electronic_processing_equipment_usd": "Electronic equipment",
    "other_equipment_usd": "Other equipment",
    "other_startup_usd": "Other startup",
}


def to2024Dollars(amount, year):
    """Express an amount in 2024 purchasing power. An unavailable period stays missing."""
    if amount is None or year not in CPI:
        return None
    return amount * (CPI[2024] / CPI[year])


def developmentBudget(rooms, *, land=1_000_000, hardCostFactor=1.0):
    """Itemize 2024-dollar development cash outlays through opening and stabilization."""
    if isinstance(rooms, bool) or not isinstance(rooms, int) or rooms < 1:
        raise ValueError("A development budget needs a positive whole room count.")
    if not isfinite(land) or land < 0 or not isfinite(hardCostFactor) or hardCostFactor <= 0:
        raise ValueError("Invalid site or hard-cost assumption.")
    items = {name: amount * rooms for name, amount in PER_ROOM.items()}
    items["hard"] *= hardCostFactor
    openingCost = sum(items.values()) + land
    return {**items, "land": land, "stabilization": 300_000,
            "openingCost": openingCost, "stabilizedCost": openingCost + 300_000}


def readCostRows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def buildDateBounds(build):
    """Retain the reported date precision, including a two-year opening range."""
    period = (build["opening_period"] or build["documented_build_year"]).strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", period):
        beginning = end = date.fromisoformat(period)
    elif re.fullmatch(r"\d{4}-\d{2}", period):
        year, month = map(int, period.split("-"))
        beginning, end = date(year, month, 1), date(year, month, monthrange(year, month)[1])
    elif re.fullmatch(r"\d{4}(?:\s*[-–—]\s*\d{4})?", period):
        years = [int(value) for value in re.findall(r"\d{4}", period)]
        beginning, end = date(years[0], 1, 1), date(years[-1], 12, 31)
    else:
        return None
    # A source reviewed by this date already documents the completed building/opening.
    if build.get("reviewed_through"):
        end = min(end, date.fromisoformat(build["reviewed_through"]))
    return (beginning, end) if beginning <= end else None


def readDevelopmentEvidence(directory, startDate=None, endDate=None):
    """Group sourced costs for builds known to fall within the inclusive study window.

    Reports can cover one opening more than once. Each record retains its own scope.
    """
    endDate = endDate or date(2026, 11, 26)
    startDate = startDate or date(endDate.year - 10, endDate.month,
                                  min(endDate.day, monthrange(endDate.year - 10, endDate.month)[1]))
    if startDate > endDate:
        raise ValueError("The beginning of the development study must precede the end.")
    directory = Path(directory)
    buildsPath = directory / "Kentucky_hotel_new_builds.csv"
    costsPath = directory / "Kentucky_hotel_build_costs.csv"
    if not (buildsPath.exists() and costsPath.exists()):
        return {}
    builds = {}
    for build in readCostRows(buildsPath):
        bounds = buildDateBounds(build)
        if bounds and startDate <= bounds[0] and bounds[1] <= endDate:
            builds[build["build_id"]] = build

    reviews = {}
    reviewFile = "Kentucky_build_cost_reviews.csv"
    for path in dict.fromkeys((Path(__file__).with_name(reviewFile), directory / reviewFile)):
        if path.exists():
            reviews.update({row["cost_id"]: row for row in readCostRows(path)})

    counties = {}
    for cost in readCostRows(costsPath):
        build = builds.get(cost["build_id"])
        if build is None:
            continue
        if build["county"] != cost["county"]:
            raise ValueError(f"County mismatch for cost observation {cost['cost_id']}.")
        values = {field: float(cost[field]) for field in AMOUNT_LABELS if cost.get(field)}
        low = float(cost["project_min_usd"]) if cost.get("project_min_usd") else None
        high = float(cost["project_max_usd"]) if cost.get("project_max_usd") else None
        amounts = [f"{AMOUNT_LABELS[field]} ${value:,.0f}" for field, value in values.items()]
        if low is not None and high is not None:
            amounts.append(f"Project range ${low:,.0f}–${high:,.0f}")
        record = {
            "hotel": cost["hotel_name"], "basis": cost["cost_basis"], "scope": cost["cost_scope"],
            "source": cost["source_url"], "amount": ", ".join(amounts), "values": values,
            "buildId": cost["build_id"], "costId": cost["cost_id"], "notes": cost.get("notes", ""),
            "opening": build["opening_period"] or build["documented_build_year"],
        }
        review = reviews.get(cost["cost_id"])
        if review:
            year = int(review["cost_year"])
            originalRooms = int(review["rooms_at_cost"] or build["rooms"])
            if "project_total_usd" in values:
                low = high = values["project_total_usd"]
            if year not in CPI or originalRooms < 1 or low is None or high is None or not 0 < low <= high:
                raise ValueError(f"Invalid reviewed cost comparison for {cost['cost_id']}.")
            record["sensitivity"] = {
                "hotel": record["hotel"], "year": year, "roomsAtCost": originalRooms,
                "service": review["service"], "source": record["source"], "note": review["note"],
                "perRoomLow": to2024Dollars(low, year) / originalRooms,
                "perRoomHigh": to2024Dollars(high, year) / originalRooms,
            }
        counties.setdefault(build["county"], []).append(record)
    return counties


def developmentCostSensitivities(records, rooms):
    """Return stand-alone 2024-dollar project scopes scaled to a proposed room count.

    Each amount replaces the *entire reported scope* for sensitivity analysis.
    It is unsuitable for adding to the HVS line items; land inclusion varies by source.
    """
    if isinstance(rooms, bool) or not isinstance(rooms, int) or rooms < 1:
        raise ValueError("Historical cost comparisons need a positive whole room count.")
    return [
        {**obs, "costLow": obs["perRoomLow"] * rooms, "costHigh": obs["perRoomHigh"] * rooms}
        for record in records if (obs := record.get("sensitivity"))
    ]
