"""Local research records and field corrections used by the desktop editor and study readers."""

import csv
import hashlib
import io
import json
import re
import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import date
from math import isfinite
from pathlib import Path


from historyInfo import identityReviews


def kyFile(stem):
    return "Kentucky_" + stem + ".csv"


DIRECTORY = kyFile("hotel_directory")
WEBSITE_CHECKS = kyFile("hotel_website_checks")
EVENTS = kyFile("property_values")
PROJECTS = kyFile("hotel_new_builds")
COSTS = kyFile("hotel_build_costs")
AREAS = kyFile("build_area_evidence")
REVIEWS = kyFile("build_cost_reviews")
SOURCE_ROWS = kyFile("hotel_source_records")
SALE_AREAS = kyFile("hotel_sale_area_review")
BRANDS = kyFile("hotel_sale_brands")
SALES = kyFile("sale_financials")
FINANCE = kyFile("property_finance_evidence")
REPORTS = kyFile("hotel_report_sources")
MONTHLY = kyFile("monthly_hotel_performance")
ANNUAL = kyFile("county_hotel_performance")
FAYETTE = "Fayette_hotel_sales.csv"
MAP = kyFile("OSM_hotel_map_records")
COUNTIES = kyFile("120_county_comparison")
SOURCE_DATES = kyFile("classifier_source_dates")
COUNTY_SITE_ID = "@county"
TAX = kyFile("property_tax_rates")
LAND = kyFile("land_prices")
INDEX = kyFile("construction_price_index")
MARKET_SITE_ID = "@market"
MAP_SITE_ID = "@map"

# Natural source identifiers are based on the unmodified source row. A correction never
# changes its ID. County context is also cached for the app's database-only directory.
SOURCES = {
    DIRECTORY: ("Hotel directory", "site_id"),
    WEBSITE_CHECKS: ("Hotel website check", "source_id"),
    SOURCE_ROWS: ("Directory source", "source source_id"),
    EVENTS: ("Property transaction or appraisal", "event_id"),
    SALES: ("Sale and financial details", "eventId"),
    SALE_AREAS: ("Sale floor-area review", "event_id"),
    BRANDS: ("Sale brand review", "eventId"),
    PROJECTS: ("Construction project", "build_id"),
    COSTS: ("Construction cost", "cost_id"),
    AREAS: ("Construction cost and area", "project_id"),
    REVIEWS: ("Construction cost review", "cost_id"),
    FINANCE: ("Property financial evidence", "county hotel metric event_date period_end source locator"),
    MONTHLY: ("Monthly performance", "county scope market_id period"),
    ANNUAL: ("Annual performance", "county market_id year"),
    REPORTS: ("Document reference", "county hotel source locator"),
    FAYETTE: ("Fayette sale report entry", "sale_date address report_label report_page"),
    MAP: ("Map feature (unverified property)", "map_geometry osm_feature_id"),
    COUNTIES: ("County directory", "county_fips"),
    SOURCE_DATES: ("Source publication dates", "source"),
}
REGIONAL = {
    COUNTIES: SOURCES[COUNTIES],
    SOURCE_DATES: SOURCES[SOURCE_DATES],
    kyFile("state_hotel_performance"): ("Kentucky statewide hotel performance", "state_fips year geography brand"),
    TAX: ("Property tax rates", "county year id"),
    LAND: ("Commercial land prices", "record_id"),
    kyFile("land_geography"): ("Land geography and assessment sources", "fips"),
    kyFile("2_acre_land_estimates"): ("Two-acre land estimates", "area_type area requested_acres as_of"),
    INDEX: ("Construction price index", "series period"),
    kyFile("county_market_history"): ("County market history", "county_fips year"),
    kyFile("county_neighbors"): ("Neighboring counties", "county neighbor"),
    kyFile("hotel_sales_coverage"): ("Annual sale coverage", "year"),
    kyFile("market_scenarios"): ("Market scenarios", "county market period scenario"),
    kyFile("permit_jurisdictions"): ("Permit jurisdictions", "county"),
    "Lexington_district_inputs.csv": ("Lexington district inputs", "district"),
    "Lexington_scenario_checks.csv": ("Lexington scenario calculations", "district case_name"),
}
SOURCES.update(REGIONAL)
REGIONAL_GROUPS = sorted((label, COUNTY_SITE_ID + ":" + source) for source, (label, _) in REGIONAL.items())
catalogFiles = tuple(SOURCES)
LINK_FIELDS = set(
    (
        "site_id siteId event_id eventId project_id build_id buildId cost_id market_id county county_fips "
        "fips geography_fips transaction_group_id source_id osm_feature_id map_geometry source_ids event_ids"
    ).split()
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS catalog_sources (
 source TEXT PRIMARY KEY, columns_json TEXT NOT NULL, file_digest TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS catalog_records (
 source TEXT NOT NULL, record_id TEXT NOT NULL, original_json TEXT NOT NULL, site_id TEXT, active INTEGER NOT NULL,
 position INTEGER NOT NULL, version INTEGER NOT NULL DEFAULT 1, PRIMARY KEY(source,record_id));
CREATE INDEX IF NOT EXISTS catalog_site ON catalog_records(site_id,active);
CREATE TABLE IF NOT EXISTS catalog_corrections (
 source TEXT NOT NULL, record_id TEXT NOT NULL, version INTEGER NOT NULL, entered_on TEXT NOT NULL,
 overrides_json TEXT NOT NULL, PRIMARY KEY(source,record_id,version),
 FOREIGN KEY(source,record_id) REFERENCES catalog_records(source,record_id));
"""


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def openCatalog(directory, writable=False):
    path = Path(directory).resolve() / "hotels.sqlite3"
    if not writable and not path.is_file():
        return None
    db = sqlite3.connect(path if writable else path.as_uri() + "?mode=ro", uri=not writable, timeout=15)
    db.row_factory = sqlite3.Row
    if writable:
        db.execute("PRAGMA foreign_keys=ON")
    return db


def tableExists(db, name):
    return (
        db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None
    )


def sourceId(source, row):
    fields = SOURCES[source][1].split()
    parts = [row.get(key, "").strip() for key in fields]
    if len(parts) == 1:
        if not parts[0]:
            raise ValueError(f"{source} has a row without its {fields[0]}.")
        return parts[0]
    if not any(parts):
        raise ValueError(f"{source} has a row without its record identifiers.")
    if source == FAYETTE:
        # The published register repeats one closing and explicitly labels the second appearance.
        parts.append("repeat" if "repeated report entry" in row.get("review_note", "").casefold() else "")
    return encode(parts)


def readSource(source, data):
    reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
    headers = reader.fieldnames or []
    if not headers or len(set(headers)) != len(headers) or not all(headers):
        raise ValueError(f"{source} has missing or repeated column names.")
    rows = {}
    for row in reader:
        if None in row or None in row.values():
            raise ValueError(f"{source}, line {reader.line_num}: wrong number of fields.")
        key = sourceId(source, row)
        if key in rows:
            raise ValueError(f"{source}, line {reader.line_num}: repeated research identifier {key}.")
        rows[key] = row
    return headers, rows


def normalize(value):
    return " ".join(re.findall(r"[a-z0-9]+", str(value or "").casefold()))


def streetKey(value):
    terms = {
        "street": "st",
        "road": "rd",
        "avenue": "ave",
        "drive": "dr",
        "lane": "ln",
        "parkway": "pkwy",
        "boulevard": "blvd",
        "court": "ct",
        "circle": "cir",
    }
    return " ".join(terms.get(word, word) for word in normalize(value).split())


def oneSite(index, key):
    sites = index.get(key, ())
    return next(iter(sites)) if len(sites) == 1 else None


def relinkCatalog(db):
    # Regional datasets have no individual hotel identity. Updating these in SQL avoids
    # decoding thousands of tax rates every time an independent hotel source refreshes.
    db.executemany(
        "UPDATE catalog_records SET site_id=? WHERE source=? AND active=1 AND site_id IS NOT ?",
        ((COUNTY_SITE_ID, source, COUNTY_SITE_ID) for source in REGIONAL),
    )
    rows = [
        (r[0], r[1], json.loads(r[2]))
        for r in db.execute(
            "SELECT source,record_id,original_json FROM catalog_records WHERE active=1 AND site_id IS NOT ?",
            (COUNTY_SITE_ID,),
        )
    ]
    directories = {key: row for source, key, row in rows if source == DIRECTORY}
    names, streets, events, projects, costs, dates = (defaultdict(set) for _ in range(6))

    def directId(row):
        site = row.get("site_id") or row.get("siteId")
        if site not in directories:
            return None
        a = normalize(row.get("county"))
        b = normalize(directories[site].get("county"))
        return site if not a or not b or a == b else None

    for source, key, row in rows:
        site = directId(row)
        if not site or source == WEBSITE_CHECKS:
            continue
        county = normalize(directories[site].get("county") or row.get("county"))
        for field in ("listed_name", "hotel", "hotel_name", "other_listed_names"):
            for text in re.split(r"[|;]", row.get(field, "")):
                if normalize(text):
                    names[county, normalize(text)].add(site)
        if source == DIRECTORY and row.get("street"):
            streets[county, streetKey(row["street"])].add(site)
        if source in (EVENTS, SALES, BRANDS, SALE_AREAS):
            events[key].add(site)
        if source == PROJECTS:
            projects[key].add(site)
        if source == EVENTS and row.get("street") and row.get("period_or_date"):
            dates[county, streetKey(row["street"]), row["period_or_date"]].add(site)
    for source, key, row in rows:
        if source == COSTS:
            site = oneSite(projects, row.get("build_id"))
            if site:
                costs[key].add(site)

    def resolve(source, key, row):
        if source == MAP:
            return MAP_SITE_ID
        if (source == ANNUAL and row.get("evidence_type") != "property") or (
            source == MONTHLY and row.get("scope") != "subject"
        ):
            return MARKET_SITE_ID
        if row.get("site_id") or row.get("siteId"):
            return directId(row)
        if source in (EVENTS, SALES, BRANDS, SALE_AREAS):
            return oneSite(events, key)
        if source in (COSTS, AREAS):
            linked = oneSite(projects, row.get("build_id") or row.get("project_id"))
            if not linked and source == AREAS:
                linked = oneSite(names, (normalize(row.get("county")), normalize(row.get("hotel"))))
            return linked
        if source == REVIEWS:
            return oneSite(costs, key)
        if source == FAYETTE and row.get("address"):
            address = streetKey(row["address"])
            return oneSite(dates, ("fayette", address, row.get("sale_date"))) or oneSite(
                streets, ("fayette", address)
            )
        if source in (FINANCE, REPORTS, MONTHLY, ANNUAL):
            return oneSite(
                names, (normalize(row.get("county")), normalize(row.get("hotel") or row.get("market_name")))
            )
        return None

    db.executemany(
        "UPDATE catalog_records SET site_id=? WHERE source=? AND record_id=?",
        ((resolve(source, key, row), source, key) for source, key, row in rows),
    )
    identityReviews.applyReviews(db, directories)


def syncCatalog(directory):
    """Import changed local sources atomically. A missing file keeps its last saved copy."""
    directory = Path(directory)
    available = {
        source: (directory / source).read_bytes() for source in SOURCES if (directory / source).is_file()
    }
    if not available and not (directory / "hotels.sqlite3").is_file():
        return
    fingerprints = {source: hashlib.sha256(data).hexdigest() for source, data in available.items()}
    with closing(openCatalog(directory, True)) as db:
        if not tableExists(db, "catalog_sources"):
            db.executescript(SCHEMA)
        reviews = identityReviews.publishedReviews()

        def changedFiles():
            old = dict(db.execute("SELECT source,file_digest FROM catalog_sources"))
            return [s for s in available if fingerprints[s] != old.get(s)]

        if not changedFiles() and not identityReviews.reviewsChanged(db, reviews):
            return
        with db:
            db.execute("BEGIN IMMEDIATE")
            for source in changedFiles():
                path = directory / source
                if not path.is_file():
                    continue
                data = path.read_bytes()
                fingerprints[source] = hashlib.sha256(data).hexdigest()
                headers, rows = readSource(source, data)
                db.execute(
                    "INSERT OR REPLACE INTO catalog_sources VALUES(?,?,?)",
                    (source, encode(headers), fingerprints[source]),
                )
                # Keep withdrawn originals and edits for audit; only active rows enter the model.
                old = {
                    r[0]: (r[1], r[2])
                    for r in db.execute(
                        "SELECT record_id,original_json,active FROM catalog_records WHERE source=?", (source,)
                    )
                }
                db.executemany(
                    "UPDATE catalog_records SET active=0,version=version+1 WHERE source=? AND record_id=? AND active=1",
                    ((source, key) for key in old.keys() - rows.keys()),
                )
                for i, (key, row) in enumerate(rows.items()):
                    raw = encode(row)
                    if key not in old:
                        db.execute(
                            "INSERT INTO catalog_records(source,record_id,original_json,active,position) VALUES(?,?,?,1,?)",
                            (source, key, raw, i),
                        )
                    else:
                        db.execute(
                            "UPDATE catalog_records SET original_json=?,active=1,position=?,version=version+? "
                            "WHERE source=? AND record_id=?",
                            (raw, i, int(old[key] != (raw, 1)), source, key),
                        )
            if identityReviews.reviewsChanged(db, reviews):
                identityReviews.replaceReviews(db, reviews)
            relinkCatalog(db)


def hasCatalogDataset(directory, filename):
    if filename not in SOURCES:
        return False
    db = openCatalog(directory)
    if db is None:
        return False
    with closing(db):
        return (
            tableExists(db, "catalog_sources")
            and db.execute("SELECT 1 FROM catalog_sources WHERE source=?", (filename,)).fetchone() is not None
        )


def hasCatalogEdits(directory):
    db = openCatalog(directory)
    if db is None:
        return False
    with closing(db):
        return (
            tableExists(db, "catalog_corrections")
            and db.execute("SELECT 1 FROM catalog_corrections LIMIT 1").fetchone() is not None
        )


def effectiveRows(db, where, parameters, asOf=None):
    # Pick the latest saved patch for each row, or the original for earlier snapshots.
    cutoff = " AND e.entered_on<=?" if asOf is not None else ""
    params = ([asOf.isoformat()] if asOf is not None else []) + list(parameters)
    return db.execute(
        """SELECT r.*, (SELECT e.overrides_json FROM catalog_corrections e
        WHERE e.source=r.source AND e.record_id=r.record_id"""
        + cutoff
        + """
        ORDER BY e.version DESC LIMIT 1) AS edits FROM catalog_records r WHERE """
        + where
        + " ORDER BY r.source,r.position",
        params,
    )


def valuesOf(record):
    values = json.loads(record["original_json"])
    if record["edits"]:
        values.update({k: v for k, v in json.loads(record["edits"]).items() if k in values})
    return values


def readCatalogDataset(directory, filename, *, asOf=None):
    """Return current (or vintage) values with original CSV headers and row order."""
    if filename not in SOURCES:
        return None
    db = openCatalog(directory)
    if db is None:
        return None
    with closing(db):
        db.execute("BEGIN")
        if not tableExists(db, "catalog_sources"):
            return None
        schema = db.execute("SELECT columns_json FROM catalog_sources WHERE source=?", (filename,)).fetchone()
        if not schema:
            return None
        rows = effectiveRows(db, "r.active=1 AND r.source=?", (filename,), asOf)
        return json.loads(schema[0]), [valuesOf(row) for row in rows]


def listCatalogSites(directory, term=""):
    db = openCatalog(directory)
    if db is None:
        return []
    with closing(db):
        db.execute("BEGIN")
        sites = {}
        if tableExists(db, "sites") and tableExists(db, "counties"):
            # Include manually created sites. Keep legacy DB-only directories discoverable.
            for (
                row
            ) in db.execute("""SELECT s.site_id AS siteId,s.name,s.street,s.city,s.aliases,c.name AS county,
                s.origin FROM sites s JOIN counties c ON s.fips=c.fips"""):
                sites[row["siteId"]] = dict(row)
        if tableExists(db, "catalog_records"):
            for record in effectiveRows(db, "r.source=? AND r.active=1", (DIRECTORY,)):
                row = valuesOf(record)
                site = record["record_id"]
                county = row.get("county") or sites.get(site, {}).get("county", "")
                sites[site] = dict(
                    siteId=site,
                    name=row.get("listed_name", ""),
                    county=county,
                    city=row.get("city", ""),
                    street=row.get("street", ""),
                    aliases=row.get("other_listed_names", ""),
                    rooms=row.get("listed_rooms", "") if row.get("listed_rooms", "").isdigit() else "",
                )
            # A source explicitly withdrawn from an available directory does not stay discoverable
            # solely because a historical importer kept its "sites" foreign-key target.
            if tableExists(db, "manual_hotel_profiles"):
                protected = {r[0] for r in db.execute("SELECT site_id FROM manual_hotel_profiles")}
            else:
                protected = set()
            for row in db.execute(
                "SELECT record_id FROM catalog_records WHERE source=? AND active=0", (DIRECTORY,)
            ):
                if row[0] not in protected:
                    sites.pop(row[0], None)
        if tableExists(db, "manual_hotel_profiles"):
            for row in db.execute("SELECT site_id,name,street,city,rooms,sqft FROM manual_hotel_profiles"):
                site = sites.get(row["site_id"])
                if site:
                    for key in ("name", "street", "city", "rooms", "sqft"):
                        if row[key] not in ("", None):
                            site[key] = row[key]
        if identityReviews.hasReviewTable(db):
            for siteId, name in db.execute("""SELECT DISTINCT target_site,hotel_name FROM catalog_identity_reviews
                    WHERE applicable=1 AND target_site IS NOT NULL"""):
                if siteId in sites and name:
                    sites[siteId]["aliases"] = (sites[siteId].get("aliases", "") + " | " + name).strip(" |")
    words = normalize(term).split()
    return sorted(
        (
            r
            for r in sites.values()
            if all(
                word
                in normalize(
                    " ".join(str(r.get(key) or "") for key in ("name", "county", "city", "street", "aliases"))
                )
                for word in words
            )
        ),
        key=lambda r: (r["name"].casefold(), r["county"].casefold(), r["siteId"]),
    )


def toRecord(row):
    source = row["source"]
    original = json.loads(row["original_json"])
    values = valuesOf(row)
    locked = LINK_FIELDS.union(REGIONAL[source][1].split()) if source in REGIONAL else LINK_FIELDS
    if source == WEBSITE_CHECKS:
        locked = (set(values) if original.get("status") == "Audit summary"
                  else locked.union({"summary_rooms", "summary_sqft"}))
    editable = [key for key in values if key not in locked]
    return dict(
        source=source,
        id=row["record_id"],
        label=SOURCES[source][0],
        siteId=row["site_id"],
        original=original,
        values=values,
        editableFields=editable,
        version=row["version"],
        active=bool(row["active"]),
    )


def readCatalogRecords(directory, siteId=None, term="", limit=None):
    db = openCatalog(directory)
    records = []
    source = None
    if siteId and siteId.startswith(COUNTY_SITE_ID + ":"):
        source = siteId.partition(":")[2]
        if source not in REGIONAL:
            return records
        siteId = COUNTY_SITE_ID
    if db is not None:
        with closing(db):
            if tableExists(db, "catalog_records"):
                where = "r.active=1 AND r.site_id IS ?"
                params = [siteId]
                if source:
                    where += " AND r.source=?"
                    params.append(source)
                reviews = identityReviews.reviewsForSite(db, siteId)
                words = normalize(term).split()
                for row in effectiveRows(db, where, params):
                    if limit is not None and len(records) >= limit:
                        break
                    record = toRecord(row)
                    review = reviews.get((record["source"], record["id"]))
                    if review:
                        record["identityReview"] = review
                    if words:
                        searchable = normalize(
                            " ".join([record["label"], record["source"], *record["values"].values()])
                        )
                        if not all(word in searchable for word in words):
                            continue
                    records.append(record)
    if siteId is not None and siteId not in (MARKET_SITE_ID, MAP_SITE_ID, COUNTY_SITE_ID):
        from historyInfo.localSaleRecords import readLocalSales

        records.extend(readLocalSales(directory, siteId))
    return records


def readCatalogVersion(directory, filename, *, asOf=None):
    if filename not in SOURCES:
        return None
    db = openCatalog(directory)
    if db is None:
        return None
    with closing(db):
        if not tableExists(db, "catalog_sources"):
            return None
        cutoff = " AND entered_on<=?" if asOf is not None else ""
        params = ([asOf.isoformat()] if asOf is not None else []) + [filename]
        row = db.execute(
            "SELECT file_digest, (SELECT max(rowid) FROM catalog_corrections e "
            "WHERE e.source=s.source" + cutoff + ") FROM catalog_sources s WHERE source=?",
            params,
        ).fetchone()
        return tuple(row) if row else None


INTEGER_FIELDS = set(
    (
        "rooms rooms_at_cost rooms_at_event rooms_sale_period rooms_directory listed_rooms listed_stories stories "
        "source_count source_records sqft area_period_year age_at_sale year opened_year documented_build_year "
        "cost_year later_area_tax_year"
    ).split()
)
DATE_FIELDS = {
    "availableBy",
    "brandKnownBy",
    "source_date",
    "reviewed_through",
    "sale_date",
    "period_start",
    "period_end",
}
MONEY_FIELDS = set(
    (
        "price hotelRevenue hotelOperatingExpenses hotelOperatingIncome hotelNetIncome hotelEbitdaMultiple "
        "sellerNetProceeds sellerAccountingGain latitude longitude"
    ).split()
)


UNIT_FIELDS = set(
    (
        "index acres requested_acres realRate tangibleRate occupancy annual_yield break_even_occupancy_operations "
        "occupancy_for_8pct_yield pct_of_jefferson_2025_lodging required_revenue_pct_of_county_lodging_2025"
    ).split()
)
USD_FIELDS = set(
    (
        "price hotelRevenue hotelOperatingExpenses hotelOperatingIncome hotelNetIncome sellerNetProceeds sellerAccountingGain "
        "adr land_budget room_revenue sale_costs conditional_build_and_sell_profit development_through_stabilization "
        "operating_income_after_reserve county_price_proxy operating_hotel_exit_scenario break_even_gross_exit_price "
        "required_proceeds_above_county_proxy"
    ).split()
)


def numericField(source, key):
    if key in INTEGER_FIELDS or key.endswith("_sqft"):
        return "integer"
    if (
        key in MONEY_FIELDS
        or key in UNIT_FIELDS
        or key in USD_FIELDS
        or key.endswith(("_usd", "_pct"))
        or key == "value"
        and source == FINANCE
    ):
        return "number"
    return None


def inputValue(source, key, value, row):
    text = "" if value is None else str(value)
    kind = numericField(source, key)
    if not kind:
        return text
    text = text.strip()
    if not text:
        return text
    isUsd = (
        key in USD_FIELDS
        or key.endswith("_usd")
        or (source == FINANCE and key == "value" and row.get("unit") == "USD")
    )
    if "$" in text and isUsd:
        if not re.fullmatch(r"[+-]?\$[\d,.]+|\$[+-]?[\d,.]+", text):
            raise ValueError(f"Enter a valid dollar amount for {key}.")
        text = text.replace("$", "")
    if "," in text:
        if not re.fullmatch(r"[+-]?\d{1,3}(,\d{3})+(\.\d+)?", text):
            raise ValueError(f"Check the thousands separators in {key}.")
        text = text.replace(",", "")
    if text.endswith("%") and ("_pct" in key or key == "occupancy"):
        text = text[:-1].strip()
        if key == "occupancy":
            text = str(float(text) / 100)
    return text


def validateChanges(source, values, changes):
    """Reject malformed input before it can become a shared model input."""
    from historyInfo import propertyEvidence

    for key in changes:
        value = values[key].strip()
        if not value:
            continue
        if key in {"comparable", "standalone"} and value not in ("true", "false"):
            raise ValueError(f"{key} accepts true or false.")
        if key in DATE_FIELDS:
            date.fromisoformat(value)
        numeric = numericField(source, key)
        integer = numeric == "integer"
        if numeric:
            try:
                number = int(value) if integer else float(value)
            except ValueError as exc:
                raise ValueError(f"Enter a valid {'whole number' if integer else 'number'} for {key}.") from exc
            if not isfinite(number):
                raise ValueError(f"{key} must be finite.")
            if "occupancy" in key and key.endswith("_pct") and not 0 <= number <= 100:
                raise ValueError("Occupancy must be between 0 and 100 percent.")
            if (
                key == "latitude"
                and not -90 <= number <= 90
                or key == "longitude"
                and not -180 <= number <= 180
            ):
                raise ValueError("Coordinates must be within valid latitude and longitude limits.")
            signed = any(
                word in key.lower() for word in ("profit", "gain", "income", "noi", "yield", "cash_proceeds")
            )
            if (
                not signed
                and (
                    integer
                    or key.endswith("_usd")
                    or key in ("price", "hotelRevenue", "hotelOperatingExpenses", "realRate", "tangibleRate")
                )
                and number < 0
            ):
                raise ValueError(f"{key} cannot be negative.")
    if source == LAND:
        from pricing.landMarkets import observationDate

        if not values.get("source_url") or values.get("kind") not in {"listing", "sale"}:
            raise ValueError("Include the land sale or listing and its document reference.")
        if float(values.get("price") or 0) <= 0 or (values.get("acres") and float(values["acres"]) <= 0):
            raise ValueError("Enter a positive land price and positive acreage when known.")
        observationDate(values["date"])
    if source == TAX and any(not values.get(k, "").strip() for k in ("realRate", "tangibleRate", "kind")):
        raise ValueError("Enter both assessed tax rates and their jurisdiction type.")
    if source == INDEX and float(values.get("index") or 0) <= 0:
        raise ValueError("Enter a positive construction price index.")
    if source == SOURCE_DATES:
        date.fromisoformat(values.get("available_by", ""))
    if source.startswith("Lexington_") and "occupancy" in changes and not 0 <= float(values["occupancy"]) <= 1:
        raise ValueError("Enter occupancy as a fraction from 0 to 1 in this worksheet.")
    parsers = {
        AREAS: propertyEvidence.buildRow,
        FINANCE: propertyEvidence.financeRow,
        MONTHLY: propertyEvidence.monthlyRow,
        ANNUAL: propertyEvidence.annualRow,
        PROJECTS: propertyEvidence.registerRow,
        COSTS: propertyEvidence.projectCostRow,
    }
    if source in parsers:
        parsers[source](values)
    if source == DIRECTORY and not values.get("listed_name", "").strip():
        raise ValueError("Enter the hotel name.")
    if source == BRANDS:
        if not values.get("source") or not values.get("availableBy"):
            raise ValueError("Include the brand source and its available date.")
        if values.get("brandKnownBy") and not values.get("priorBrandSource"):
            raise ValueError("Include the prior brand document for the dated brand.")
        if values.get("sqft") and (int(values["sqft"]) <= 0 or not values.get("areaSource")):
            raise ValueError("Include a positive floor area and its source.")
    if source == REVIEWS:
        from pricing.developmentCosts import CPI

        if int(values.get("cost_year") or 0) not in CPI:
            raise ValueError("Use a published cost year with an available price index.")
        if int(values.get("rooms_at_cost") or 0) <= 0:
            raise ValueError("Enter a positive room count for this construction comparison.")
    if source == COSTS:
        low, high = values.get("project_min_usd"), values.get("project_max_usd")
        if low and high and float(low) > float(high):
            raise ValueError("The lower cost cannot exceed the upper cost.")
    if source in (EVENTS, SALES) and any(k in changes for k in ("period_or_date", "period", "openingPeriod")):
        from pricing.hotelSaleHistory import salePeriodBounds

        for key in changes.keys() & {"period_or_date", "period", "openingPeriod"}:
            if values[key] and not (
                salePeriodBounds(values[key]) or re.fullmatch(r"\d{4}-Q[1-4]", values[key])
            ):
                raise ValueError("Enter a closing period as a year, month, quarter or calendar date.")


def syncProfile(db, site, old, new, changes):
    if not tableExists(db, "manual_hotel_profiles"):
        return
    for key, column in (
        ("listed_name", "name"),
        ("city", "city"),
        ("street", "street"),
        ("listed_rooms", "rooms"),
    ):
        if key in changes:
            prior, value = old[key], new[key]
            if column == "rooms":
                prior = int(prior) if prior.isdigit() else None
                value = int(value) if value.isdigit() else None
                db.execute(
                    "UPDATE manual_hotel_profiles SET rooms=?,facts_date=? WHERE site_id=? AND rooms IS ?",
                    (value, date.today().isoformat(), site, prior),
                )
            else:
                db.execute(
                    f"UPDATE manual_hotel_profiles SET {column}=? WHERE site_id=? AND {column} IS ?",
                    (value, site, prior),
                )


def saveCatalogRecord(directory, record, values):
    """Save sparse corrections against the version the editor opened, retaining source data."""
    from historyInfo import localSaleRecords

    if record["source"] == localSaleRecords.LOCAL_SALES:
        return localSaleRecords.saveLocalSale(directory, record, values)
    source, key = record["source"], record["id"]
    if not isinstance(values, dict) or source not in SOURCES:
        raise ValueError("Select an imported record to edit.")
    if not (Path(directory) / "hotels.sqlite3").is_file():
        raise ValueError("The hotel database could not be found.")
    with closing(openCatalog(directory, True)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = effectiveRows(db, "r.source=? AND r.record_id=? AND r.active=1", (source, key)).fetchone()
        if row is None or row["version"] != record["version"]:
            raise ValueError("This record changed. Reopen it before saving your correction.")
        current = toRecord(row)
        old = current["values"]
        original = current["original"]
        edited = {k: v for k, v in values.items() if k not in old or str(v if v is not None else "") != old[k]}
        if edited and source == WEBSITE_CHECKS and original.get("status") == "Audit summary":
            raise ValueError("The dated audit summary is read-only. Correct the individual website check.")
        supplied = {
            k: v if k in original and v == original[k] else inputValue(source, k, v, old)
            for k, v in edited.items()
        }
        changes = {k: v for k, v in supplied.items() if k not in old or old[k] != v}
        if set(changes) - set(current["editableFields"]):
            raise ValueError("Source identifiers and geographic links are read-only.")
        if not changes:
            return current
        updated = {**old, **changes}
        overrides = {k: v for k, v in updated.items() if v != original[k]}
        # A source can legitimately report multiple conflicting room counts in one field.
        # Restoring its exact text must also work after a user resolves that field temporarily.
        if overrides:
            validateChanges(source, updated, {k: v for k, v in changes.items() if k in overrides})
        version = row["version"] + 1
        db.execute(
            "INSERT INTO catalog_corrections VALUES(?,?,?,?,?)",
            (source, key, version, date.today().isoformat(), encode(overrides)),
        )
        db.execute(
            "UPDATE catalog_records SET version=? WHERE source=? AND record_id=?", (version, source, key)
        )
        if source == DIRECTORY:
            syncProfile(db, key, old, updated, changes)
        if identityReviews.hasReviewTable(db):
            review = db.execute("SELECT anchors FROM catalog_identity_reviews WHERE source=? AND record_id=?",
                                (source, key)).fetchone()
            if review and changes.keys() & json.loads(review["anchors"]).keys():
                relinkCatalog(db)
                current["siteId"] = db.execute("SELECT site_id FROM catalog_records WHERE source=? AND record_id=?",
                                               (source, key)).fetchone()[0]
        current.update(version=version, values=updated)
        return current
