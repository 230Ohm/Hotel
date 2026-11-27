import csv
import re
from calendar import isleap
from functools import partial

from historyInfo.countyPerformance import FIRST_YEAR, LAST_YEAR, REPORT_LABELS, operatingObservation, readAnnualHistory
from pricing.developmentCosts import developmentBudget

import storage


STUDY_ROOMS = 60
STABILIZATION_COST = 300_000
ANNUAL_OVERHEAD_PER_ROOM = 780_000 / STUDY_ROOMS


def readCountyPlotData(directory):
    """Join county demand and coverage to the documented construction costs."""
    counties = {}
    with (directory / "Kentucky_120_county_comparison.csv").open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            spending = row.get("lodging_spend_2025_m")
            builds = row.get("documented_new_build_projects_2016_11_26_to_2026_11_26")
            costed = row.get("documented_new_build_projects_with_published_cost")
            counties[row["county"]] = {
                "fips": row["county_fips"],
                "spend": float(spending) if spending else None,
                "builds": int(builds) if builds else None,
                "costed": int(costed) if costed else None,
                "costRecords": [],
            }

    costsPath = directory / "Kentucky_hotel_build_costs.csv"
    if costsPath.exists():
        with costsPath.open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                amounts = []
                for column, label in (("project_total_usd", "Project total"),
                                      ("certified_eligible_cost_usd", "Certified eligible cost"),
                                      ("hotel_component_usd", "Hotel component"),
                                      ("hard_building_usd", "Hard costs"),
                                      ("soft_cost_usd", "Soft costs"),
                                      ("ffe_usd", "Furniture, fixtures and equipment")):
                    if row.get(column):
                        amounts.append(f"{label} ${float(row[column]):,.0f}")
                if row.get("project_min_usd") and row.get("project_max_usd"):
                    amounts.append(f"Project range ${float(row['project_min_usd']):,.0f}"
                                   f"–${float(row['project_max_usd']):,.0f}")
                county = row["county"]
                if county not in counties:
                    raise ValueError(f"Unknown county in construction costs: {county}")
                counties[county]["costRecords"].append({
                    "hotel": row["hotel_name"], "amount": ", ".join(amounts),
                    "basis": row["cost_basis"], "scope": row["cost_scope"], "source": row["source_url"],
                })
    return counties


def readMarketInputs(directory, counties, period, scenario):
    """Use one complete, geographically verified group of hotels per county and year."""
    year = int(period.removeprefix("Calendar "))
    return marketInputsForYear(readAnnualHistory(directory, counties), year, scenario)


def marketInputsForYear(history, year, scenario):
    if scenario not in {"Base", "Occupancy down 10 points", "Hard costs up 15%", "Combined downside"}:
        raise ValueError(f"Unknown operating scenario: {scenario}")
    lowerOccupancy = scenario in {"Occupancy down 10 points", "Combined downside"}
    hardCostFactor = 1.15 if scenario in {"Hard costs up 15%", "Combined downside"} else 1.0
    markets = {}
    for county, years in history.items():
        record = operatingObservation(years.get(year))
        if record is not None:
            markets[county] = {"rate": record["rate2024"], "observedOccupancy": record["occupancy"],
                               "occupancy": max(0, record["occupancy"] - (10 if lowerOccupancy else 0)),
                               "hardCostFactor": hardCostFactor, "scope": record["scope"], "source": record["source"],
                               "reportType": REPORT_LABELS[record["report_type"]], "market": record["market_name"],
                               "segment": record["segment"], "year": year}
    return markets


def calculateMarkets(markets, rooms):
    fixed_cost = ANNUAL_OVERHEAD_PER_ROOM * rooms
    cost_per_occupied_night = 38
    reserve_rate = 0.04
    exit_cap_rate = 0.09
    selling_cost_rate = 0.02
    results = {}
    for county, market in markets.items():
        rate, occupancy_pct = market["rate"], market["occupancy"]
        cost = developmentBudget(rooms, hardCostFactor=market["hardCostFactor"])["stabilizedCost"]
        occupied_nights = rooms * (365 + isleap(market["year"])) * occupancy_pct / 100
        room_revenue = occupied_nights * rate
        noi = room_revenue * (1 - reserve_rate) - occupied_nights * cost_per_occupied_night - fixed_cost
        yield_on_cost = noi / cost
        value = noi / exit_cap_rate if noi > 0 else None
        sale_profit = value * (1 - selling_cost_rate) - cost if value is not None else None
        results[county] = {
            "yield": yield_on_cost, "noi": noi, "value": value, "profit": sale_profit,
            "cost": cost, **market,
        }
    return results


def printMarketTable(results, rooms, countyCount):
    def money(amount):
        if amount is None:
            return "n/a"
        return f"{'-' if amount < 0 else ''}${abs(amount):,.0f}"

    roomLabel = "room" if rooms == 1 else "rooms"
    print(f"\n{rooms:,} {roomLabel} | ranked by annual yield on cost")
    print(f"{'County':<14}{'Build budget':>16}{'Annual NOI':>14}{'Yield':>9}"
          f"{'Est. value':>16}{'Sale profit':>16}")

    for county, result in sorted(results.items(), key=lambda item: item[1]["yield"], reverse=True):
        print(f"{county:<14}{money(result['cost']):>16}{money(result['noi']):>14}{result['yield']:>9.2%}"
              f"{money(result['value']):>16}{money(result['profit']):>16}")

    print(f"{len(results)} of {countyCount} counties have comparable inputs.")


def promptMarketYear(db, directory):
    counties = {row["name"]: {"fips": row["fips"]} for row in storage.counties(db)}
    history = readAnnualHistory(directory, counties)
    years = sorted({year for annual in history.values() for year, row in annual.items() if operatingObservation(row)})
    default = years[-1] if years else LAST_YEAR
    if years:
        print("Years with a matched in-county STR benchmark: " + ", ".join(map(str, years)))
    else:
        print("No matched in-county STR market benchmark is available.")
    while True:
        text = input(f"Calendar year or inclusive range (e.g. {FIRST_YEAR}-{LAST_YEAR}, Enter for {default}): ").strip()
        if not text:
            return default
        match = re.fullmatch(r"([0-9]{4})(?:\s*(?:[-–—]|to)\s*([0-9]{4}))?", text, re.IGNORECASE)
        if match:
            first = int(match[1])
            last = int(match[2]) if match[2] else first
            if FIRST_YEAR <= first <= last <= LAST_YEAR:
                return first if first == last else (first, last)
        print(f"Enter one year from {FIRST_YEAR} to {LAST_YEAR}, or an ascending range such as {FIRST_YEAR}-{LAST_YEAR}.")


def compareMarkets(db, directory, *, rooms=STUDY_ROOMS, year=2024, scenario="Base", showPlot=False):
    """Return a county table or room-count lookup for each requested calendar year.

    A single year retains the original return type. A range returns a dictionary
    keyed by year, including years for which the county table is empty.
    """
    bounds = rooms if isinstance(rooms, tuple) else (rooms, rooms)
    if len(bounds) != 2 or any(isinstance(n, bool) or not isinstance(n, int) or n < 1 for n in bounds):
        raise ValueError("Enter a positive whole room count or a pair of positive whole counts.")
    low, high = bounds
    if low > high:
        raise ValueError("The beginning of a room range must be at or below the end.")

    yearBounds = year if isinstance(year, tuple) else (year, year)
    if (len(yearBounds) != 2 or any(type(value) is not int for value in yearBounds)
            or not FIRST_YEAR <= yearBounds[0] <= yearBounds[1] <= LAST_YEAR):
        raise ValueError(f"Choose a calendar year or an ascending range within {FIRST_YEAR}–{LAST_YEAR}.")
    firstYear, lastYear = yearBounds
    counties = {row["name"]: {"fips": row["fips"]} for row in storage.counties(db)}
    history = readAnnualHistory(directory, counties)
    inputsByYear = {y: marketInputsForYear(history, y, scenario) for y in range(firstYear, lastYear + 1)}

    def resultsForYearRooms(calendarYear, count):
        if type(calendarYear) is not int or calendarYear not in inputsByYear:
            raise ValueError(f"Choose a calendar year from {firstYear} through {lastYear}.")
        if isinstance(count, bool) or not isinstance(count, int) or not low <= count <= high:
            raise ValueError(f"Choose a whole room count between {low:,} and {high:,}.")
        return calculateMarkets(inputsByYear[calendarYear], count)

    if low != high:
        print(f"Room range {low:,} to {high:,} inclusive. The tables show both endpoints.")
    print("Hotel inputs are county-specific. Budgets and expense assumptions use 2024 dollars.")
    print(f"Annual overhead is assumed at ${ANNUAL_OVERHEAD_PER_ROOM:,.0f} per room. "
          f"Land and ${STABILIZATION_COST:,} in stabilization costs stay fixed per project.")
    resultsByYear = {}
    for calendarYear, markets in inputsByYear.items():
        lookup = partial(resultsForYearRooms, calendarYear)
        table = lookup(low)
        resultsByYear[calendarYear] = table if low == high else lookup
        print(f"\nCalendar {calendarYear} | {scenario}")
        if not markets:
            print("No matched in-county STR benchmark for this year.")
            continue
        for county, market in markets.items():
            print(f"  {county}: {market['market']} | {market['segment']} | {market['reportType']} | {market['source']}")
        printMarketTable(table, low, len(counties))
        if low != high:
            printMarketTable(lookup(high), high, len(counties))

    if showPlot:
        from matplotlib import pyplot as plt
        from historyInfo.countyPlot import plotCountyComparison

        plotCountyComparison(readCountyPlotData(directory), resultsForYearRooms(firstYear, low),
                            year=firstYear, scenario=scenario, rooms=low,
                            roomRange=bounds if low != high else None, resultsForRooms=partial(resultsForYearRooms, firstYear),
                            yearRange=yearBounds if firstYear != lastYear else None, resultsForYearRooms=resultsForYearRooms)
        plt.show()
    return resultsByYear if firstYear != lastYear else resultsByYear[firstYear]
