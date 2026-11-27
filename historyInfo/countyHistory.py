"""Historical Kentucky scenarios for a hypothetical limited-service hotel, in 2024 USD."""

import csv
from calendar import isleap, monthrange
from datetime import date
from math import isfinite
from statistics import median

from pricing.developmentCosts import CPI_NOTE, HVS_SOURCE, developmentBudget, developmentCostSensitivities, readDevelopmentEvidence, to2024Dollars
from pricing.hotelSaleHistory import readHotelSaleHistory
from historyInfo.countyPerformance import FIRST_YEAR, LAST_YEAR, REPORT_LABELS, countyMarkets, operatingObservation, readAnnualHistory


HISTORY_START, HISTORY_END = date(2016, 11, 26), date(2026, 11, 26)
SELLING_COST = 0.02
RESERVE = 0.04
VARIABLE_COST = 38
OVERHEAD_PER_ROOM = 13_000
CAP_RATE = 0.09


def exitComparables(counties, sales, *, atCompletion=False):
    """Select the latest eligible standalone sale per property inside the county."""
    categories = {"sale_at_completion"} if atCompletion else {"developer_operated_then_sold", "operating_resale"}
    comparisons = {}
    for county in counties:
        byHotel = {}
        for record in sorted(sales.get(county, []), key=lambda sale: (sale["year"], sale["period"])):
            if record["county"] != county:
                raise ValueError(f"Sale county does not match its group: {record['hotel']}, {county}")
            if not record["comparable"] or not record["standalone"] or record["category"] not in categories:
                continue
            perRoom = to2024Dollars(record["pricePerRoom"], record["year"])
            if perRoom is None or not isfinite(perRoom) or perRoom <= 0:
                continue
            propertyKey = record.get("siteId") or record.get("buildId") or record["hotel"].casefold()
            byHotel[propertyKey] = (perRoom, record)
        peers = sorted(byHotel.values(), key=lambda item: item[0])
        comparisons[county] = {
            "perRoom": median([price for price, _ in peers]) if peers else None,
            "level": "county", "place": county, "peers": peers,
        }
    return comparisons


def loadCountyHistory(directory):
    counties = {}
    with (directory / "Kentucky_120_county_comparison.csv").open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            spending = row.get("lodging_spend_2025_m")
            counties[row["county"]] = {
                "fips": row["county_fips"], "region": row["tourism_region_2025"],
                "spend": float(spending) if spending else None,
                "sites": int(row["directory_site_groups"]) if row.get("directory_site_groups") else None,
                "establishments": int(row["published_employer_hotel_motel_establishments_2023"]) if row.get("published_employer_hotel_motel_establishments_2023") else None,
                "builds": int(row.get("documented_new_build_projects_2016_11_26_to_2026_11_26") or 0),
                "costed": int(row.get("documented_new_build_projects_with_published_cost") or 0),
            }
    annual = readAnnualHistory(directory, counties)
    sales = readHotelSaleHistory(directory, HISTORY_START, HISTORY_END)
    costs = readDevelopmentEvidence(directory, HISTORY_START, HISTORY_END)
    comparisons = exitComparables(counties, sales)
    openingComparisons = exitComparables(counties, sales, atCompletion=True)
    for name, county in counties.items():
        county.update(annual=annual[name], sales=sales.get(name, []), costs=costs.get(name, []),
                      comps=comparisons[name], openingComps=openingComparisons[name], **countyMarkets(annual[name]))
    return counties


def operatingYear(market, year, rooms, *, closedMonths=0):
    closedDays = sum(monthrange(year, month)[1] for month in range(1, closedMonths + 1))
    nights = rooms * (365 + isleap(year) - closedDays) * market["occupancy"] / 100
    revenue = nights * market["rate2024"]
    return revenue, revenue * (1 - RESERVE) - nights * VARIABLE_COST - rooms * OVERHEAD_PER_ROOM


def purchaseScenario(inputs, rooms, years, operations, exitValue, *, purchasePrice, renovationBudget,
                     acquisitionCosts, closureMonths):
    """Buy an operating property and hold it, with optional first-year renovation downtime."""
    if purchasePrice is not None and (isinstance(purchasePrice, bool) or not isfinite(purchasePrice) or purchasePrice < 0):
        raise ValueError("Enter a nonnegative purchase price for the whole property.")
    for cost in (renovationBudget, acquisitionCosts):
        if isinstance(cost, bool) or not isfinite(cost) or cost < 0:
            raise ValueError("Renovations and buyer closing costs must be nonnegative amounts.")
    if isinstance(closureMonths, bool) or not isinstance(closureMonths, int) or not 0 <= closureMonths <= 12:
        raise ValueError("Enter 0 through 12 whole months closed during the first year.")

    buyOperations = operations.copy()
    firstYear = years.start
    if closureMonths == 12:
        buyOperations[firstYear] = (0.0, -rooms * OVERHEAD_PER_ROOM)
    elif closureMonths and firstYear in operations:
        buyOperations[firstYear] = operatingYear(inputs[firstYear], firstYear, rooms, closedMonths=closureMonths)
    buyNoi = sum(noi for _, noi in buyOperations.values()) if len(buyOperations) == len(years) else None

    purchase = exitValue if purchasePrice is None else purchasePrice
    source = "entered whole-hotel price" if purchasePrice is not None else "operating-sale benchmark"
    outlays = renovationBudget + acquisitionCosts
    buyBasis = purchase + outlays if purchase is not None else None
    netExit = exitValue * (1 - SELLING_COST) if exitValue is not None else None
    maxPurchase = buyNoi + netExit - outlays if netExit is not None and buyNoi is not None else None
    return {
        "purchase": purchase, "purchaseSource": source if purchase is not None else "unavailable",
        "renovationBudget": renovationBudget, "acquisitionCosts": acquisitionCosts, "closureMonths": closureMonths,
        "buyBasis": buyBasis, "buyOperations": buyOperations, "buyNoi": buyNoi, "netExit": netExit,
        "buyProfit": maxPurchase - purchase if maxPurchase is not None and purchase is not None else None,
        "buyBreakEven": max(0.0, (buyBasis - buyNoi) / (1 - SELLING_COST)) if buyBasis is not None and buyNoi is not None else None,
        "maxPurchase": maxPurchase,
    }


def countyScenario(county, rooms, holdYears, *, offerPerRoom=None, openingBudget=None,
                   purchasePrice=None, renovationBudget=0, acquisitionCosts=0, closureMonths=0,
                   marketId=None, endYear=LAST_YEAR):
    """Hold years replay the most recent N whole operating years in the study."""
    if isinstance(rooms, bool) or not isinstance(rooms, int) or rooms < 1:
        raise ValueError("Rooms must be a positive whole number.")
    if type(endYear) is not int or not FIRST_YEAR <= endYear <= LAST_YEAR:
        raise ValueError(f"Choose an ending year from {FIRST_YEAR} through {LAST_YEAR}.")
    if type(holdYears) is not int or not 1 <= holdYears <= endYear - FIRST_YEAR + 1:
        raise ValueError(f"Choose a hold that fits within {FIRST_YEAR} through {endYear}.")
    for amount in (offerPerRoom, openingBudget):
        if amount is not None and (not isfinite(amount) or amount <= 0):
            raise ValueError("Custom offers and budgets must be positive amounts.")
    budget = developmentBudget(rooms)
    atOpening = budget["openingCost"] if openingBudget is None else openingBudget
    stabilized = atOpening + budget["stabilization"]
    years = range(endYear - holdYears + 1, endYear + 1)
    market = county.get("defaultMarket") if marketId is None else marketId
    if marketId is not None and marketId not in county.get("markets", {}):
        raise ValueError(f"Market is unavailable in the selected county: {marketId}")
    series = county["marketHistory"].get(market, {}) if "marketHistory" in county else county["annual"]
    inputs = {year: record for year in years if (record := operatingObservation(series.get(year))) is not None}
    operations = {year: operatingYear(record, year, rooms) for year, record in inputs.items()}
    totalNoi = sum(noi for _, noi in operations.values()) if len(operations) == holdYears else None
    comps = county["comps"]
    exitValue = rooms * comps["perRoom"] if comps["perRoom"] is not None else None
    holdProfit = totalNoi + exitValue * (1 - SELLING_COST) - stabilized if totalNoi is not None and exitValue is not None else None
    offer = offerPerRoom * rooms if offerPerRoom is not None else None
    openingPeer = county.get("openingComps", {}).get("perRoom")
    terminalNoi = operations.get(endYear, (None, None))[1]
    capValue = terminalNoi / CAP_RATE if terminalNoi is not None and terminalNoi > 0 else None
    return {
        **purchaseScenario(inputs, rooms, years, operations, exitValue, purchasePrice=purchasePrice,
                           renovationBudget=renovationBudget, acquisitionCosts=acquisitionCosts,
                           closureMonths=closureMonths),
        "budget": budget, "atOpening": atOpening, "stabilized": stabilized,
        "breakEven": atOpening / (1 - SELLING_COST), "offer": offer,
        "openingPeerValue": rooms * openingPeer if openingPeer is not None else None,
        "openingProfit": offer * (1 - SELLING_COST) - atOpening if offer is not None else None,
        "operations": operations, "totalNoi": totalNoi, "exit": exitValue, "holdProfit": holdProfit,
        "marketId": market, "marketName": county.get("markets", {}).get(market),
        "operatingInputs": inputs, "endYear": endYear,
        "holdBreakEven": max(0, (stabilized - totalNoi) / (1 - SELLING_COST)) if totalNoi is not None else None,
        "capCheck": capValue,
        "capProfit": totalNoi + capValue * (1 - SELLING_COST) - stabilized if totalNoi is not None and capValue is not None else None,
    }


def money(value):
    if value is None:
        return "unavailable"
    return f"{'-' if value < 0 else ''}${abs(value):,.0f}"


def printCountyEvidence(name, county, rooms, holdYears, result):
    print(f"\n{name} County | {rooms:,} rooms | 2024 purchasing power | {holdYears} operating years")
    print("  " + CPI_NOTE)
    print("\nBuy an existing hotel, operate it, then resell")
    print(f"  Purchase price {money(result['purchase'])} ({result['purchaseSource']}). Renovations {money(result['renovationBudget'])}. "
          f"Buyer closing costs {money(result['acquisitionCosts'])}. Total invested {money(result['buyBasis'])}.")
    print(f"  First-year closure {result['closureMonths']} months starting in January. Annual fixed overhead continues during closure.")
    for year, (revenue, noi) in sorted(result["buyOperations"].items()):
        print(f"    {year} | modeled room revenue {money(revenue)} | operating income {money(noi)}")
    print(f"  Cumulative operating income {money(result['buyNoi'])}. Gross resale {money(result['exit'])}. "
          f"Proceeds after selling costs {money(result['netExit'])}. Buy-and-resell profit {money(result['buyProfit'])}.")
    print(f"  Break-even purchase price {money(result['maxPurchase'])}. Gross resale needed to break even {money(result['buyBreakEven'])}.")
    print("  Purchase and resale initially use the same comparable price per room in constant dollars. Resale uses county transactions from the full 2016–26 study, including when replaying earlier operating years.")
    print("\nBuild a hotel from the ground up")
    budget = result["budget"]
    for label, key in (("Land", "land"), ("Hard construction and site work", "hard"), ("Soft costs", "soft"),
                       ("Furniture, fixtures and equipment", "ffe"), ("Pre-opening and working capital", "preOpening"),
                       ("Developer fee", "developerFee"), ("Opening budget before any override", "openingCost"),
                       ("Post-opening stabilization allowance", "stabilization")):
        print(f"  {label:<39} {money(budget[key]):>15}")
    print(f"  Opening budget used {money(result['atOpening'])}. Opening break-even bid {money(result['breakEven'])}.")
    openingComps = county["openingComps"]
    print(f"  Verified eligible sales at completion in the {openingComps['place']} pool: {len(openingComps['peers'])}. "
          f"Comparable opening price for this design: {money(result['openingPeerValue'])}.")
    print(f"  Hold budget through stabilization {money(result['stabilized'])}. Operating sale break-even bid {money(result['holdBreakEven'])}.")
    print(f"  HVS 2025 limited-service survey (2024 budgets): {HVS_SOURCE}")
    print("  Same hotel design and land allowance across counties. Construction price checks below retain the published scope.")
    for item in developmentCostSensitivities(county["costs"], rooms):
        print(f"  {item['hotel']} | {item['year']} | scaled cost check {money(item['costLow'])} to {money(item['costHigh'])}")
        print(f"    {item['note']} | {item['source']}")
        print(f"    If that entire scope covered opening, break-even bids would be {money(item['costLow'] / (1 - SELLING_COST))} "
              f"to {money(item['costHigh'] / (1 - SELLING_COST))}.")
        if result["holdProfit"] is not None:
            beforeOpeningCosts = result["holdProfit"] + result["atOpening"]
            print(f"    The same cost substitution gives hold profit of {money(beforeOpeningCosts - item['costHigh'])} "
                  f"to {money(beforeOpeningCosts - item['costLow'])}.")
    for item in county["costs"]:
        print(f"  {item['hotel']} | published nominal {item['amount']} | {item['basis']} | {item['scope']}\n    {item['source']}")
    print("\nLocal hotel evidence by calendar year. ADR and RevPAR here use dollars of that year.")
    print("  Operating benchmark: " + (result["marketName"] or "No eligible STR market selected"))
    endYear = result["endYear"]
    for year in range(endYear - holdYears + 1, endYear + 1):
        market = county["annual"].get(year)
        if market is None:
            print(f"  {year} | no verified hotel performance in {name} County")
            continue
        modeled = result["operatingInputs"].get(year)
        for record in market["observations"]:
            rate, occupancy = record["rateNominal"], record["occupancy"]
            occText = "unavailable" if occupancy is None else f"{occupancy:.1f}%"
            rateText = "unavailable" if rate is None else f"${rate:,.2f}"
            revpar = record.get("reportedRevpar")
            revparBasis = "reported"
            if revpar is None and rate is not None and occupancy is not None:
                revpar = rate * occupancy / 100
                revparBasis = "derived"
            revparText = f"${revpar:,.2f} ({revparBasis})" if revpar is not None else "unavailable"
            print(f"  {year} | {record['scope']} | occupancy {occText} | ADR {rateText} | RevPAR {revparText}")
            print(f"    {REPORT_LABELS[record['report_type']]} | {record['market_name']} | {record['segment']} | {record['source']}")
        if modeled is None:
            print("    Operating estimate unavailable. The selected in-county STR market needs both metrics for this year.")
        else:
            revenue, noi = result["operations"][year]
            print(f"    Replay uses {modeled['scope']} | room revenue {money(revenue)} | modeled NOI {money(noi)} in 2024 dollars")
    print(f"  Cumulative NOI {money(result['totalNoi'])}. Gross operating resale {money(result['exit'])}. Hold profit {money(result['holdProfit'])}.")
    print(f"  Income-based sale cross-check at a 9% cap on positive final-year NOI: {money(result['capCheck'])}. "
          f"Hold profit under that exit: {money(result['capProfit'])}.")
    if county.get("spend") and LAST_YEAR in result["operations"]:
        nominalRoomRevenue = result["operations"][LAST_YEAR][0] / to2024Dollars(1, LAST_YEAR)
        print(f"  The prototype's {LAST_YEAR} room sales equal {nominalRoomRevenue / (county['spend'] * 1e6):.1%} of county lodging spending, which includes second homes.")
    comps = county["comps"]
    print(f"\nOperating exit median {money(comps['perRoom'])}/room | {comps['level']} pool, {comps['place']} | {len(comps['peers'])} distinct hotels")
    if comps["peers"] and result["totalNoi"] is not None:
        profits = [result["totalNoi"] + rate * rooms * (1 - SELLING_COST) - result["stabilized"] for rate, _ in comps["peers"]]
        print(f"  Applying the lowest and highest sale per room puts hold profit between {money(min(profits))} and {money(max(profits))}.")
    for perRoom, sale in comps["peers"]:
        print(f"  {sale['period']} | {sale['county']} | {sale['hotel']} | {money(perRoom)}/room in 2024 dollars\n"
              f"    {sale['scope']} | {sale['source']}")
    print(f"\nCounty sale evidence, {HISTORY_START} through {HISTORY_END}. Published transaction amounts below are nominal.")
    for record in county["sales"]:
        print(f"  {record['period']} | {record['hotel']} | {record['category'].replace('_',' ')} | {money(record['price'])} | {record['scope']}")
        for financial in record["financials"]:
            print(f"    {financial}")
        print(f"    {record['note']}\n    {record['source']}")
        for source in record["additionalSources"]:
            print(f"    {source}")
    if not county["sales"]:
        print("  No qualifying sale record in this county in the study.")


def compareCountyHistory(directory, rooms, *, showPlot=True, holdYears=10, endYear=LAST_YEAR):
    low, high = rooms if isinstance(rooms, tuple) else (rooms, rooms)
    if not 1 <= low <= high:
        raise ValueError("Enter a positive room count or an ascending range.")
    counties = loadCountyHistory(directory)
    total = sum(len(county["annual"]) for county in counties.values())
    paired = sum(operatingObservation(record) is not None for county in counties.values() for record in county["annual"].values())
    print(f"\n{total:,} county-years have local hotel observations. {paired} have paired room rate and occupancy from a default in-county STR market.")
    for size in dict.fromkeys((low, high)):
        results = {name: countyScenario(c, size, holdYears, endYear=endYear) for name, c in counties.items()}
        priced = [name for name, result in results.items() if result["holdProfit"] is not None]
        print(f"\n{size:,} rooms | {holdYears} operating years ending {endYear} | modeled hold-and-sell profit for {len(priced)}/{len(results)} counties")
        print("Constant 2024 dollars, before tax and debt, undiscounted. Room rates and occupancy come from hotels in each county. Costs are prototype assumptions.")
        for name in ("Jefferson", "Fayette"):
            if name in results:
                row = results[name]
                print(f"{name:<12} Build: opening break-even bid {money(row['breakEven'])} | operating NOI over the hold {money(row['totalNoi'])} | "
                      f"gross resale {money(row['exit'])} | build, hold and sell profit {money(row['holdProfit'])}")
                print(f"{'':<12} Buy existing: purchase {money(row['purchase'])} | buy-and-resell profit {money(row['buyProfit'])} | "
                      f"break-even purchase price {money(row['maxPurchase'])}")
        for field, label in (("buyProfit", "buy existing"), ("holdProfit", "build, hold and sell")):
            ranked = {name: row[field] for name, row in results.items() if row[field] is not None}
            if not ranked:
                print(f"No county has sufficient local evidence for a {holdYears}-year {label} ranking.")
                continue
            best = max(ranked.values())
            leaders = [name for name, profit in ranked.items() if abs(profit - best) < 0.01]
            print(f"Highest among {len(ranked)} counties with sufficient inputs for {label}: {money(best)} | {', '.join(leaders)}")
            first = leaders[0]
            county = counties[first]
            print(f"  {first} uses {len(results[first]['operations'])}/{holdYears} paired hotel years and "
                  f"{len(county['comps']['peers'])} distinct comparable hotels in {first} County.")
    if showPlot:
        from historyInfo.historyPlot import plotHistoryComparison
        from matplotlib import pyplot as plt
        plotHistoryComparison(counties, low, high, holdYears, endYear=endYear)
        plt.show()
    return results
