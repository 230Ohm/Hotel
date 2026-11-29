"""Kentucky operating evidence for an optional, explicitly selected room-revenue scenario."""

import csv
from datetime import date
from math import isfinite
from pathlib import Path

from historyInfo.hotelCatalog import ANNUAL, SOURCE_DATES, readCatalogDataset, readCatalogRecords


STATE = "Kentucky_state_hotel_performance.csv"
SCOPES = {"property": "Subject hotel", "countywide": "County hotel market", "in_county_sample": "In-county hotel sample"}
# Names used by the source's operating table. A historical sale or a current directory
# flag alone cannot establish that another hotel operated under the flag during that year.
SUBJECT_BRANDS = {
    ("ac-nulu-subject", "AC Hotel Louisville Downtown"): ("AC Hotels", "AC Hotel", "AC Hotels by Marriott"),
    ("home2-lex-uk-subject", "Home2 Suites Lexington University/Medical Center"): ("Home2 Suites", "Home2 Suites by Hilton"),
    ("best-western-central-city-subject", "Best Western Central City"): ("Best Western",),
}
RANK = {label: i for i, label in enumerate(("Subject hotel", "Local same-brand hotel example",
        "County hotel market", "In-county hotel sample", "Kentucky statewide"))}
ROOT = Path(__file__).resolve().parents[1]


def sourceRows(directory, name, asOf):
    cached = readCatalogDataset(directory, name, asOf=asOf)
    if cached is not None:
        return cached[1]
    path = Path(directory) / name
    if path.is_file():
        with path.open(encoding="utf-8-sig", newline="") as stream:
            return list(csv.DictReader(stream))
    return []


def operatingPair(row):
    try:
        occupancy = float(row["occupancy_pct"])
        adr = float(row["room_rate_usd"])
    except (TypeError, ValueError, KeyError):
        return None
    return (occupancy, adr) if 0 <= occupancy <= 100 and isfinite(adr) and adr >= 0 else None


def kentuckyBenchmarks(directory, county, *, siteId=None, brand=None, asOf=None):
    """Latest full-year observed pair per eligible local sample; state evidence stays explicitly separate."""
    if not directory or not county:
        return []
    when = asOf or date.today()
    released = {r["source"]: r["available_by"] for folder,name in (
        (ROOT, "classifierSourceDates.csv"), (directory, SOURCE_DATES))
        for r in sourceRows(folder, name, when)}
    subjects = {r["values"].get("market_id") for r in readCatalogRecords(directory, siteId)
                if r["source"] == ANNUAL} if siteId else set()
    latest = {}
    for source in (ANNUAL, STATE):
        for row in sourceRows(directory, source, when):
            pair = operatingPair(row)
            year = row.get("year", "")
            if not pair or not (year.isascii() and year.isdigit() and len(year) == 4):
                continue
            if (row.get("period_start") != year + "-01-01" or row.get("period_end") != year + "-12-31"
                    or row["period_end"] >= when.isoformat() or not row.get("source")):
                continue
            published = row.get("available_by") or released.get(row["source"]) or date.today().isoformat()
            if published > when.isoformat():
                continue
            if source == STATE:
                if row.get("geography") != "Kentucky" or row.get("state_fips") != "21":
                    continue
                brandName = row.get("brand", "").strip()
                if brandName and brandName.casefold() != str(brand or "").strip().casefold():
                    continue
                name = "Kentucky statewide · " + (brandName or "all brands")
                scope = "Kentucky statewide"
                note = "Statewide historical scenario in nominal dollars; individual hotels and counties can differ."
            else:
                if (row.get("county") != county or not row.get("county_fips", "").startswith("21") or
                        row.get("geography_fips") != row["county_fips"]):
                    continue
                scope = SCOPES.get(row.get("evidence_type"))
                if not scope:
                    continue
                if scope == "Subject hotel" and row.get("market_id") not in subjects:
                    flags = SUBJECT_BRANDS.get((row.get("market_id"), row.get("market_name")), ())
                    if str(brand or "").strip().casefold() not in {flag.casefold() for flag in flags}:
                        continue
                    scope = "Local same-brand hotel example"
                if row.get("report_type") not in ("local", "star", "str", "owner", "appraisal"):
                    continue
                name = row.get("market_name") or row.get("scope")
                if not name:
                    continue
                flags = SUBJECT_BRANDS.get((row.get("market_id"), row.get("market_name")), ())
                brandName = flags[0] if flags else ""
                note = row.get("scope", "")
                if scope == "Local same-brand hotel example":
                    note = f"Observed at another {brandName} property in {county} County. {note}"
            identity = (scope, row.get("market_id") or name)
            if identity in latest and latest[identity]["period"] >= year:
                continue
            latest[identity] = dict(label=f"{name} ({year})", county=county if source == ANNUAL else "",
                                    scope=scope, period=year, occupancy=pair[0], adr=pair[1],
                                    source=row.get("source_basis") or row["source"], url=row["source"],
                                    note=note, brand=brandName)
    return sorted(latest.values(), key=lambda r: (RANK[r["scope"]], -int(r["period"]), r["label"]))
