"""Build-cost comparisons by floor area. The sale regression is fitted independently."""

from collections import defaultdict
from statistics import median

from datetime import date
from pricing.developmentCosts import to2024Dollars
from pricing.hotelSaleHistory import salePeriodBounds
from historyInfo.propertyEvidence import COST_TYPES


HISTORY_END = date.today()
HISTORY_START = date(HISTORY_END.year - 10, HISTORY_END.month, min(HISTORY_END.day, 28) if HISTORY_END.month == 2 else HISTORY_END.day)


def countyBuildBenchmarks(points, sqft):
    groups = defaultdict(list)
    for row in points:
        if not row["benchmark"]:
            continue
        start, end = salePeriodBounds(row["period"])
        if start < HISTORY_START or end > HISTORY_END:
            continue
        cost = to2024Dollars(row["cost_usd"], start.year)
        if cost is not None:
            groups[row["county"]].append((row["sqft"], cost / row["sqft"]))
    estimates = {}
    for county, group in groups.items():
        sizes = [size for size, _ in group]
        rate = median(rate for _, rate in group)
        estimates[county] = {"count": len(group), "rate": rate, "low": min(sizes), "high": max(sizes),
                             "estimate": rate * sqft if len(group) >= 2 else None}
    return estimates


def printBuildBenchmarks(points, sqft):
    print(f"\nConstruction evidence with matching floor area: {len(points)} distinct projects.")
    print(f"County build costs use the median cost per sq ft from comparable completed projects "
          f"dated {HISTORY_START} to {HISTORY_END}, in 2024 dollars.")
    for county, item in sorted(countyBuildBenchmarks(points, sqft).items()):
        count, low, high = item["count"], item["low"], item["high"]
        prefix = f"  {county}: ${item['rate']:,.2f}/sq ft"
        if item["estimate"] is None:
            print(f"{prefix} at one {low:,}-sq-ft project. Single-project reference.")
        else:
            qualifier = " (outside observed sizes)" if not low <= sqft <= high else ""
            print(f"{prefix} across {count} projects ({low:,}–{high:,} sq ft). "
                  f"Indicative build cost at {sqft:,} sq ft: ${item['estimate']:,.0f}{qualifier}.")


def plotBuildPoints(axis, points):
    styles = {"reported_cost": ("s", "#007869"), "budget": ("^", "#b56c12"),
              "eligible_cost": ("D", "#6b58a1")}
    byArtist = {}
    for kind, (marker, color) in styles.items():
        group = [row for row in points if row["cost_kind"] == kind]
        if not group:
            continue
        artist = axis.scatter([row["sqft"] for row in group], [row["cost_usd"] for row in group],
                              marker=marker, s=52, color=color, zorder=4, picker=5,
                              label=f"{COST_TYPES[kind]} ({len(group)})")
        byArtist[artist] = group
        for row in group:
            if row["cost_high_usd"] is not None:
                axis.vlines(row["sqft"], row["cost_usd"], row["cost_high_usd"], color=color)
    return byArtist
