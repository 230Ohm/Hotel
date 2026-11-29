"""Local SQLite evidence for hotel construction, financial events, and room performance."""

import csv
from datetime import date
from math import isfinite
from pathlib import Path
import sqlite3

from historyInfo.researchFiles import hasResearchCsv, openResearchCsv
from pricing.developmentCosts import AMOUNT_LABELS
from historyInfo.manualHotels import mergeManualBuilds


DATABASE = "hotel_property_evidence.sqlite3"
BUILD_FILE = "Kentucky_build_area_evidence.csv"
FINANCE_FILE = "Kentucky_property_finance_evidence.csv"
MONTH_FILE = "Kentucky_monthly_hotel_performance.csv"
METRICS = {
    "loan_amount": "Loan", "loan_commitment": "Loan commitment", "loan_balance": "Loan balance",
    "bankruptcy_filing": "Bankruptcy filing", "seller_accounting_gain": "Seller's reported gain or loss on sale",
    "realized_profit": "Reported owner investment profit", "operating_income": "Operating income",
    "net_income": "Net income",
}
COST_TYPES = {"reported_cost": "Reported completed project cost", "budget": "Development budget",
              "eligible_cost": "Certified eligible cost"}
REPORT_TYPES = {"owner": "Owner disclosure"}
CONSTRUCTION_SCHEMA = """
    CREATE TABLE IF NOT EXISTS construction (
        project_id TEXT PRIMARY KEY, county TEXT NOT NULL, hotel TEXT NOT NULL, period TEXT NOT NULL,
        sqft INTEGER CHECK(sqft>0), cost_usd REAL NOT NULL CHECK(cost_usd>0), cost_high_usd REAL,
        cost_kind TEXT NOT NULL, benchmark INTEGER NOT NULL, area_scope TEXT NOT NULL,
        cost_scope TEXT NOT NULL, area_source TEXT NOT NULL, cost_source TEXT NOT NULL, locator TEXT NOT NULL)
"""
REQUIRED_HEADERS = {
    BUILD_FILE: "hotel county project_id period cost_usd cost_kind benchmark cost_scope cost_source locator",
    FINANCE_FILE: "hotel county metric event_date value unit basis source locator market_id",
    MONTH_FILE: "hotel county period scope market_id report_type source locator",
    "Kentucky_120_county_comparison.csv": "county",
    "Kentucky_hotel_new_builds.csv": "build_id county hotel_name opening_period documented_build_year documented_area_sqft opening_or_build_source_url site_id",
    "Kentucky_hotel_build_costs.csv": "cost_id build_id county hotel_name cost_basis cost_scope source_url",
    "Kentucky_county_hotel_performance.csv": "county county_fips geography_fips geography_evidence evidence_type market_name market_id year occupancy_pct room_rate_usd source report_type scope source_basis reported_revpar_usd",
    "Kentucky_sale_financials.csv": "eventId county hotel period price scope source",
}


def openEvidence(directory):
    db = sqlite3.connect(Path(directory) / DATABASE, timeout=10)
    db.row_factory = sqlite3.Row
    with db:
        db.execute("BEGIN IMMEDIATE")
        previous = db.execute("PRAGMA table_info(construction)").fetchall()
        migrate = any(col["name"] == "sqft" and col["notnull"] for col in previous)
        if migrate:
            db.execute("CREATE TEMP TABLE saved_construction AS SELECT * FROM construction")
            db.execute("DROP TABLE construction")
        db.execute(CONSTRUCTION_SCHEMA)
        if migrate:
            db.execute("INSERT INTO construction SELECT * FROM saved_construction")
            db.execute("DROP TABLE temp.saved_construction")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS financial_events (
            county TEXT, hotel TEXT, metric TEXT, event_date TEXT, period_end TEXT, value REAL, unit TEXT,
            basis TEXT, source TEXT, locator TEXT, market_id TEXT,
            PRIMARY KEY(county,hotel,metric,event_date,period_end,source,locator));
        CREATE TABLE IF NOT EXISTS monthly_performance (
            county TEXT, hotel TEXT, period TEXT, scope TEXT, market_id TEXT, occupancy_pct REAL,
            adr_usd REAL, revpar_usd REAL, report_type TEXT, source TEXT, locator TEXT,
            PRIMARY KEY(county,scope,market_id,period));
        CREATE TABLE IF NOT EXISTS report_sources (
            county TEXT, hotel TEXT, source TEXT, locator TEXT, note TEXT, PRIMARY KEY(county,hotel,source,locator));
        CREATE TABLE IF NOT EXISTS project_register (
            project_id TEXT PRIMARY KEY, county TEXT, hotel TEXT, opening TEXT, area INTEGER, source TEXT, site_id TEXT);
        CREATE TABLE IF NOT EXISTS project_costs (
            cost_id TEXT PRIMARY KEY, project_id TEXT, county TEXT, hotel TEXT, amounts TEXT, basis TEXT, scope TEXT, source TEXT);
        CREATE TABLE IF NOT EXISTS annual_subject (
            county TEXT, hotel TEXT, market_id TEXT, year INTEGER, occupancy REAL, adr REAL, source TEXT,
            report_type TEXT, scope TEXT, source_basis TEXT, revpar REAL,
            PRIMARY KEY(county,market_id,year));
        CREATE TABLE IF NOT EXISTS sale_snapshot (
            event_id TEXT PRIMARY KEY, site_id TEXT, county TEXT, hotel TEXT, period TEXT,
            sqft INTEGER, price REAL, price_basis TEXT, source TEXT);
        CREATE TABLE IF NOT EXISTS property_sites (
            county TEXT, hotel TEXT, site_id TEXT, PRIMARY KEY(county,hotel,site_id));
        CREATE VIEW IF NOT EXISTS entities AS
          SELECT county,hotel,'subject' AS scope FROM construction
          UNION SELECT county,hotel,'subject' FROM financial_events
          UNION SELECT county,hotel,scope FROM monthly_performance
          UNION SELECT county,hotel,'subject' FROM report_sources
          UNION SELECT county,hotel,'subject' FROM project_register
          UNION SELECT county,hotel,'subject' FROM project_costs
          UNION SELECT county,hotel,'subject' FROM annual_subject
          UNION SELECT county,hotel,'subject' FROM sale_snapshot;
    """)
    return db


def readRows(path):
    with openResearchCsv(path) as stream:
        reader = csv.DictReader(stream, strict=True)
        try:
            fields = reader.fieldnames or []
        except csv.Error as exc:
            raise ValueError(f"{path.name}: malformed CSV header: {exc}") from exc
        if not fields or any(not field.strip() for field in fields) or len(fields) != len(set(fields)):
            raise ValueError(f"{path.name}: missing, empty or duplicate CSV headers.")
        missing = set(REQUIRED_HEADERS.get(path.name, "").split()) - set(fields)
        if missing:
            raise ValueError(f"{path.name}: missing columns {', '.join(sorted(missing))}.")
        if path.name == MONTH_FILE and not {"occupancy_pct", "adr_usd", "revpar_usd"}.intersection(fields):
            raise ValueError(f"{path.name}: missing room performance columns.")
        try:
            for row in reader:
                if None in row or None in row.values():
                    raise ValueError(f"{path.name}, row {reader.line_num}: wrong number of columns.")
                yield row
        except csv.Error as exc:
            raise ValueError(f"{path.name}, row {reader.line_num}: malformed CSV: {exc}") from exc


def amount(text):
    if text is None or not text.strip():
        return None
    value = float(text)
    if not isfinite(value):
        raise ValueError("Expected a finite amount.")
    return value


def isoPeriod(text):
    """Retain year or month precision when validating a published date."""
    expanded = text + {4: "-01-01", 7: "-01"}.get(len(text), "")
    if len(expanded) != 10 or date.fromisoformat(expanded).isoformat() != expanded:
        raise ValueError(f"Invalid period {text!r}")
    return text


def requireFields(row, fields):
    for name in fields.split():
        if not row.get(name, "").strip():
            raise ValueError(f"Missing {name}")


def buildRow(row):
    requireFields(row, "hotel project_id cost_scope cost_source locator")
    sqft = int(row["sqft"]) if (row.get("sqft") or "").strip() else None
    if sqft is not None:
        requireFields(row, "area_scope area_source")
        if sqft <= 0:
            raise ValueError("Construction floor area must be positive.")
    cost, high = amount(row["cost_usd"]), amount(row.get("cost_high_usd"))
    kind = row["cost_kind"]
    if kind not in COST_TYPES or cost is None or cost <= 0 or (high is not None and high < cost):
        raise ValueError("Invalid construction cost range or basis.")
    if row["benchmark"] not in {"yes", "no"}:
        raise ValueError("Choose yes/no for the completed-hotel cost benchmark.")
    eligible = row["benchmark"] == "yes"
    if eligible and (kind != "reported_cost" or high is not None or sqft is None):
        raise ValueError("The cost benchmark requires one reported completed project amount and verified floor area.")
    return (row["project_id"], row["county"], row["hotel"], isoPeriod(row["period"]), sqft,
            cost, high, kind, eligible, row.get("area_scope", ""), row["cost_scope"], row.get("area_source", ""),
            row["cost_source"], row["locator"])


def financeRow(row):
    requireFields(row, "hotel market_id basis source locator")
    value, metric = amount(row["value"]), row["metric"]
    if metric not in METRICS:
        raise ValueError(f"Unknown financial metric {metric!r}")
    if metric == "bankruptcy_filing":
        if row["unit"] != "filing" or value is not None:
            raise ValueError("A bankruptcy filing is a dated event.")
    elif value is None or row["unit"] != "USD" or (metric.startswith("loan_") and value < 0):
        raise ValueError("Invalid financial amount or unit.")
    start = isoPeriod(row["event_date"])
    end = isoPeriod(row["period_end"]) if row.get("period_end") else ""
    if end and end < start:
        raise ValueError("Financial period ends before its start.")
    return (row["county"], row["hotel"], metric, start, end, value, row["unit"],
            row["basis"], row["source"], row["locator"], row["market_id"])


def monthlyRow(row):
    if row["scope"] != "subject" or row["report_type"] != "owner":
        return None
    requireFields(row, "hotel market_id source locator")
    period = isoPeriod(row["period"])
    if len(period) != 7:
        raise ValueError("Expected a calendar month, a verified local scope and a report type.")
    occ, rate, revpar = (amount(row.get(key)) for key in ("occupancy_pct", "adr_usd", "revpar_usd"))
    if (all(value is None for value in (occ, rate, revpar)) or occ is not None and not 0 <= occ <= 100
            or any(value is not None and value < 0 for value in (rate, revpar))):
        raise ValueError("Invalid monthly hotel metric.")
    return (row["county"], row["hotel"], period, row["scope"], row["market_id"],
            occ, rate, revpar, row["report_type"], row["source"], row["locator"])


def registerRow(row):
    return (row["build_id"], row["county"], row["hotel_name"], row["opening_period"] or row["documented_build_year"],
            int(row["documented_area_sqft"]) if row["documented_area_sqft"] else None, row["opening_or_build_source_url"],
            row["site_id"])


def projectCostRow(row):
    fields = {**AMOUNT_LABELS, "project_min_usd": "Lower reported cost", "project_max_usd": "Upper reported cost"}
    amounts = [f"{label} ${amount(row[key]):,.0f}" for key, label in fields.items() if row.get(key)]
    return (row["cost_id"], row["build_id"], row["county"], row["hotel_name"], ", ".join(amounts),
            row["cost_basis"], row["cost_scope"], row["source_url"])


def annualRow(row):
    if row["evidence_type"] == "property" and row["report_type"] == "owner":
        if row["county_fips"] != row["geography_fips"] or not row["geography_evidence"].strip():
            raise ValueError("Single-property evidence needs verified county geography.")
        return (row["county"], row["market_name"], row["market_id"], int(row["year"]),
                amount(row["occupancy_pct"]), amount(row["room_rate_usd"]), row["source"], row["report_type"],
                row["scope"], row["source_basis"], amount(row["reported_revpar_usd"]))


def copySales(evidence, salesDb, directory):
    rows = salesDb.execute("""
        SELECT e.event_id, e.site_id, c.name,
               COALESCE(s.name, e.label) || ' · ' || COALESCE(NULLIF(s.street,''), NULLIF(e.street,''),e.event_id),
               e.period, e.sqft, e.price, e.price_basis, e.source
        FROM events e JOIN counties c ON c.fips=e.fips LEFT JOIN sites s ON s.site_id=e.site_id AND s.fips=e.fips
        WHERE e.kind='Reported sale' AND e.price>0
        ORDER BY e.origin,e.event_id""")
    evidence.execute("DELETE FROM sale_snapshot")
    seen = set()
    for row in rows:
        key = (row[1] or row[0], row[4], row[6])
        if key not in seen:
            evidence.execute("INSERT INTO sale_snapshot VALUES(?,?,?,?,?,?,?,?,?)", tuple(row))
            seen.add(key)
    detailPath = Path(directory) / "Kentucky_sale_financials.csv"
    if hasResearchCsv(detailPath):
        for row in readRows(detailPath):
            if not all(row.get(key) for key in ("eventId", "siteId", "county", "hotel", "period", "price", "scope", "source")):
                continue
            price = amount(row["price"])
            key = (row["siteId"], row["period"], price)
            if price <= 0 or key in seen:
                continue
            site = salesDb.execute("""SELECT s.name,s.street FROM sites s JOIN counties c ON s.fips=c.fips
                                      WHERE s.site_id=? AND c.name=?""", (row["siteId"],row["county"])).fetchone()
            if site is None:
                raise ValueError(f"Unmatched site on reviewed sale {row['eventId']}")
            hotel = f"{site[0]} · {site[1] or row['eventId']}"
            evidence.execute("INSERT OR IGNORE INTO sale_snapshot VALUES (?,?,?,?,?,?,?,?,?)",
                             (row["eventId"],row["siteId"],row["county"],hotel,row["period"],None,
                              price,row["scope"],row["source"]))
            seen.add(key)
    # A later independent area disclosure can complete the retrospective property display.
    # The classifier uses the disclosure's availability date for historical predictions.
    for row in salesDb.execute("""SELECT x.event_id,f.sqft,f.source_note,f.available_by
            FROM manual_sale_areas x JOIN manual_hotel_facts f USING(observation_id) WHERE f.sqft>0"""):
        note = f" Floor area documented by {row['available_by']}: {row['source_note']}"
        evidence.execute("""UPDATE sale_snapshot SET sqft=?,price_basis=COALESCE(price_basis,'') || ?
                            WHERE event_id=? AND (sqft IS NULL OR sqft<=0)""",(row["sqft"],note,row["event_id"]))
    from pricing.hotelComparables import readBrandReviews
    for eventId,review in readBrandReviews(directory).items():
        if review["sqft"] and review["availableBy"]<=date.today():
            note=f" Floor area documented by {review['availableBy']}: {review['areaSource']}"
            evidence.execute("""UPDATE sale_snapshot SET sqft=?,price_basis=COALESCE(price_basis,'') || ?
                WHERE event_id=? AND site_id=? AND county=? AND sqft IS NULL""",
                (review["sqft"],note,eventId,review["siteId"],review["county"]))


def refreshEvidence(db, directory, salesDb=None):
    """Each present CSV replaces its own snapshot. A failed import rolls back all changes."""
    directory = Path(directory)
    counties = {r["county"] for r in readRows(directory / "Kentucky_120_county_comparison.csv")}
    imports = (
        (BUILD_FILE, "construction", buildRow), (FINANCE_FILE, "financial_events", financeRow),
        (MONTH_FILE, "monthly_performance", monthlyRow),
        ("Kentucky_hotel_new_builds.csv", "project_register", registerRow),
        ("Kentucky_hotel_build_costs.csv", "project_costs", projectCostRow),
        ("Kentucky_county_hotel_performance.csv", "annual_subject", annualRow),
    )
    with db:
        db.execute("BEGIN IMMEDIATE")
        # Purge legacy market statistics from working snapshots even when source files are absent.
        db.execute("DELETE FROM report_sources")
        db.execute("DELETE FROM monthly_performance WHERE scope <> 'subject' OR report_type <> 'owner'")
        db.execute("DELETE FROM annual_subject WHERE report_type <> 'owner'")
        for filename, table, parseRow in imports:
            path = directory / filename
            if not hasResearchCsv(path):
                continue
            db.execute(f"DELETE FROM {table}")
            for line, row in enumerate(readRows(path), 2):
                try:
                    if row.get("county") not in counties:
                        raise ValueError("Unknown Kentucky county")
                    values = parseRow(row)
                    if values is not None:
                        placeholders = ",".join("?" for value in values)
                        db.execute(f"INSERT INTO {table} VALUES ({placeholders})", values)
                except (KeyError, ValueError, TypeError, AttributeError, sqlite3.IntegrityError) as exc:
                    raise ValueError(f"{filename}, row {line}: {exc}") from exc
        # Link only explicit source IDs or an exact, unique directory identity within this county.
        db.execute("DELETE FROM property_sites")
        if salesDb is not None:
            copySales(db, salesDb, directory)
            names = salesDb.execute("""
                SELECT c.name, s.name, min(s.site_id) FROM sites s JOIN counties c ON s.fips=c.fips
                GROUP BY c.name, lower(s.name) HAVING count(*)=1""")
            db.executemany("INSERT OR IGNORE INTO property_sites VALUES (?,?,?)", names)
        for filename, siteField in (("Kentucky_sale_financials.csv","siteId"),
                                    (MONTH_FILE,"site_id"), (FINANCE_FILE,"site_id"), (BUILD_FILE,"site_id")):
            path = directory / filename
            if hasResearchCsv(path):
                links = ((r["county"],r["hotel"],r[siteField]) for r in readRows(path)
                         if r.get(siteField) and r["county"] in counties and
                         (filename != MONTH_FILE or (r.get("scope") == "subject" and r.get("report_type") == "owner")))
                db.executemany("INSERT OR IGNORE INTO property_sites VALUES (?,?,?)", links)
        if salesDb is not None:
            mergeManualBuilds(db, salesDb)


def constructionPoints(db):
    return db.execute("SELECT * FROM construction WHERE sqft IS NOT NULL ORDER BY county,hotel").fetchall()
