"""Browse sourced property finances and room performance in the evidence database."""

from historyInfo.countyPerformance import REPORT_LABELS
from historyInfo.propertyEvidence import COST_TYPES, METRICS, REPORT_TYPES


def subjectAliases(evidence, county, hotel):
    """Connect names through explicit property keys inside the same county."""
    rows = evidence.execute("""
        SELECT hotel, 'market/' || market_id AS identity FROM financial_events WHERE county = ?
        UNION SELECT hotel, 'market/' || market_id FROM annual_subject WHERE county = ?
        UNION SELECT hotel, 'market/' || market_id FROM monthly_performance WHERE county = ? AND scope = 'subject'
        UNION SELECT hotel, 'project/' || project_id FROM construction WHERE county = ?
        UNION SELECT hotel, 'project/' || project_id FROM project_register WHERE county = ?
        UNION SELECT hotel, 'project/' || project_id FROM project_costs WHERE county = ?
        UNION SELECT hotel, 'site/' || TRIM(site_id) FROM project_register WHERE county = ?
        UNION SELECT hotel, 'site/' || TRIM(site_id) FROM sale_snapshot WHERE county = ?
        UNION SELECT hotel, 'site/' || TRIM(site_id) FROM property_sites WHERE county = ?
    """, (county,) * 9)
    keysByName, namesByKey = {}, {}
    for name, key in rows:
        if key and not key.endswith("/"):
            keysByName.setdefault(name.casefold(), set()).add(key)
            namesByKey.setdefault(key, set()).add(name.casefold())
    pending = [hotel.casefold()]
    aliases = set(pending)
    while pending:
        for key in keysByName.get(pending.pop(), ()):
            newNames = namesByKey[key] - aliases
            aliases.update(newNames)
            pending.extend(newNames)
    return aliases


def dollarText(value):
    if value is None:
        return "unknown"
    return f"{'-' if value < 0 else ''}${abs(value):,.0f}"


def roomMetrics(occupancy, rate, revpar):
    occupied = f"{occupancy:g}%" if occupancy is not None else "unknown"
    dailyRate = f"${rate:,.2f}" if rate is not None else "unknown"
    if revpar is not None:
        roomYield = f"${revpar:,.2f} (reported)"
    elif occupancy is not None and rate is not None:
        roomYield = f"${rate * occupancy / 100:,.2f} (derived)"
    else:
        roomYield = "unknown"
    return f"Occupancy {occupied}  |  ADR {dailyRate}  |  RevPAR {roomYield}"


def printPropertyEvidence(evidence, county, hotel, scope="subject"):
    if scope not in {"subject", "in_county_market"}:
        raise ValueError(f"Unrecognized evidence scope {scope!r}.")
    subject = scope == "subject"
    names = subjectAliases(evidence, county, hotel) if subject else {hotel.casefold()}
    sources = {}

    def reference(url, locator=""):
        if not url:
            return ""
        key = (url, locator or "")
        if key not in sources:
            sources[key] = len(sources) + 1
        return f"[{sources[key]}]"

    def matchRows(table, order):
        # table and order are fixed by the source-specific callers below.
        rows = evidence.execute(f"SELECT * FROM {table} WHERE county = ? ORDER BY {order}", (county,))
        return [row for row in rows if row["hotel"].casefold() in names]

    print(f"\n{hotel}  |  {county} County  |  {'Individual property' if subject else 'In-county hotel market'}")
    if subject:
        print("\nConstruction and opening")
        projects = matchRows("project_register", "opening, hotel")
        costs = matchRows("project_costs", "project_id, cost_id")
        builds = matchRows("construction", "period, project_id")
        for row in projects:
            area = f"{row['area']:,} sq ft" if row["area"] else "area unknown"
            print(f"  Opening/build period {row['opening'] or 'unknown'}  |  {area}  {reference(row['source'])}")
        for row in costs:
            print(f"  {row['basis']}  |  {row['amounts'] or 'amount unknown'}  {reference(row['source'])}")
            print(f"    {row['scope']}")
        for row in builds:
            price = dollarText(row["cost_usd"])
            if row["cost_high_usd"] is not None:
                price += " to " + dollarText(row["cost_high_usd"])
            area = f"{row['sqft']:,} sq ft" if row["sqft"] is not None else "floor area unknown"
            print(f"  {row['period']}  |  {COST_TYPES[row['cost_kind']]} {price}  |  {area}")
            if row["sqft"] is not None:
                print(f"    Area covers {row['area_scope']}  {reference(row['area_source'], row['locator'])}")
            print(f"    Cost covers {row['cost_scope']}  {reference(row['cost_source'], row['locator'])}")
        if not costs and not builds:
            print("  Construction cost unknown.")

        print("\nRecorded sales in nominal dollars")
        sales = matchRows("sale_snapshot", "period, event_id")
        seenEvents = set()
        for row in sales:
            if row["event_id"] in seenEvents:
                continue
            seenEvents.add(row["event_id"])
            area = f"{row['sqft']:,} sq ft" if row["sqft"] is not None else "area unknown"
            print(f"  {row['period'] or 'Date unknown'}  |  {dollarText(row['price'])}  |  {area}  {reference(row['source'])}")
            if row["price_basis"]:
                print(f"    {row['price_basis']}")
        if not sales:
            print("  No linked sale in the available records.")

        print("\nLoans, earnings and legal filings")
        events = matchRows("financial_events", "event_date, metric")
        metrics = {row["metric"] for row in events}
        for row in events:
            period = row["event_date"]
            if row["period_end"]:
                period += " through " + row["period_end"]
            amount = " " + dollarText(row["value"]) if row["value"] is not None else ""
            print(f"  {period}  |  {METRICS[row['metric']]}{amount}  {reference(row['source'], row['locator'])}")
            print(f"    {row['basis']}")
        if not metrics.intersection({"loan_amount", "loan_commitment", "loan_balance"}):
            print("  Financing amount unknown.")
        if "bankruptcy_filing" in metrics:
            print("  The filing identifies the debtor on that date. Current status is unknown.")
        else:
            print("  Bankruptcy filing history unknown.")
        if "realized_profit" not in metrics:
            print("  Total realized owner investment profit unknown.")

    print("\nMonthly room performance in nominal dollars")
    monthly = [row for row in matchRows("monthly_performance", "period, market_id") if row["scope"] == scope]
    for row in monthly:
        kind = REPORT_TYPES[row["report_type"]]
        figures = roomMetrics(row["occupancy_pct"], row["adr_usd"], row["revpar_usd"])
        print(f"  {row['period']}  |  {row['hotel']}  |  {kind}  |  {figures}  {reference(row['source'], row['locator'])}")
    if not monthly:
        print("  No verified monthly figures for this selection.")

    if subject:
        print("\nAnnual property room performance in nominal dollars")
        annual = matchRows("annual_subject", "year, market_id")
        for row in annual:
            figures = roomMetrics(row["occupancy"], row["adr"], row["revpar"])
            kind = REPORT_LABELS.get(row["report_type"], row["report_type"])
            print(f"  {row['year']}  |  {row['hotel']}  |  {kind}  |  {figures}  {reference(row['source'], row['source_basis'])}")
            print(f"    {row['scope']}")
        if not annual:
            print("  No verified annual property figures.")
        leads = matchRows("report_sources", "hotel, locator")
        if leads:
            print("\nWhere hotel reports are documented")
            for row in leads:
                print(f"  {row['note']}  {reference(row['source'], row['locator'])}")

    if sources:
        print("\nSources")
        for (url, locator), number in sources.items():
            print(f"  [{number}] {url}")
            if locator:
                print(f"      {locator}")


def browsePropertyEvidence(evidence):
    term = input("Hotel name or county (Enter lists all, /back returns to menu): ").strip()
    if term.casefold() == "/back":
        return
    search = term.casefold().removesuffix(" county").strip()
    matches, seen = [], set()
    for row in evidence.execute("SELECT county, hotel, scope FROM entities ORDER BY county, hotel, scope"):
        name, county, scope = row["hotel"].casefold(), row["county"], row["scope"]
        if (search not in county.casefold() and search not in name) or (county, name, scope) in seen:
            continue
        matches.append(row)
        if scope == "subject":
            seen.update((county, alias, scope) for alias in subjectAliases(evidence, county, row["hotel"]))
    if not matches:
        print("No matching property or hotel market in the evidence database.")
        return
    if len(matches) == 1:
        picked = matches[0]
    else:
        for number, row in enumerate(matches, 1):
            kind = "individual property" if row["scope"] == "subject" else "in-county hotel market"
            print(f"  {number:>3}. {row['hotel']}  |  {row['county']} County  |  {kind}")
        choice = input("Selection number (Enter returns to menu): ").strip()
        if not choice:
            return
        if not choice.isascii() or not choice.isdigit() or len(choice) > len(str(len(matches))) or not 1 <= int(choice) <= len(matches):
            print(f"Choose a number from 1 through {len(matches)} when you open the lookup.")
            return
        picked = matches[int(choice)-1]
    printPropertyEvidence(evidence, picked["county"], picked["hotel"], picked["scope"])
