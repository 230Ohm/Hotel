"""Parse the three research CSVs and refresh their local SQLite snapshot."""

import csv
import re
from datetime import date
from math import isfinite
from pathlib import Path
import sqlite3

from historyInfo.researchFiles import openResearchCsv
from historyInfo.manualHotels import mergeManualSales


COUNTIES = "Kentucky_120_county_comparison.csv"
SITES = "Kentucky_hotel_directory.csv"
EVENTS = "Kentucky_property_values.csv"


def records(path, required, key):
    with openResearchCsv(path) as stream:
        reader = csv.DictReader(stream)
        missing = set(required) - set(reader.fieldnames or ())
        if missing:
            raise ValueError(f"{path.name}: missing columns {', '.join(sorted(missing))}")
        seen = set()
        for row in reader:
            if None in row or any(row[k] is None for k in required):
                raise ValueError(f"{path.name}, line {reader.line_num}: wrong number of fields")
            values = {k: row[k].strip() for k in required}
            identifier = values[key]
            if not identifier or identifier.startswith("local-") or identifier in seen:
                raise ValueError(f"{path.name}, line {reader.line_num}: invalid or repeated {key} {identifier!r}")
            seen.add(identifier)
            yield values


def number(text, *, integer=False):
    if not text:
        return None
    if integer:
        return int(text)
    value = float(text)
    if not isfinite(value):
        raise ValueError(f"Non-finite number {text!r}")
    return value


def transactionYear(period):
    """Retain the original period; use only dated transactions for year-based evaluation."""
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", period):
        return date.fromisoformat(period).year
    if re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2]|Q[1-4])|[0-9]{4}", period):
        return int(period[:4])
    return None


def importData(db, directory: Path):
    required = ("county_fips", "county", "tourism_region_2025")
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("PRAGMA defer_foreign_keys = ON")
        for r in records(directory / COUNTIES, required, "county_fips"):
            if not re.fullmatch(r"21[0-9]{3}", r["county_fips"]) or not r["county"]:
                raise ValueError(f"{COUNTIES}: invalid Kentucky county {r['county_fips']!r}")
            db.execute("""
                INSERT INTO counties (fips, name, region) VALUES (?, ?, ?)
                ON CONFLICT(fips) DO UPDATE SET name = excluded.name, region = excluded.region
            """, (r["county_fips"], r["county"], r["tourism_region_2025"]))

        required = ("site_id", "county_fips", "listed_name", "street", "city", "zip5", "other_listed_names")
        for r in records(directory / SITES, required, "site_id"):
            db.execute("""
                INSERT INTO sites (site_id, fips, name, street, city, zip5, aliases)
                VALUES (:site_id, :county_fips, :listed_name, :street, :city, :zip5, :other_listed_names)
                ON CONFLICT(site_id) DO UPDATE SET fips = excluded.fips, name = excluded.name,
                    street = excluded.street, city = excluded.city, zip5 = excluded.zip5, aliases = excluded.aliases
            """, r)

        # Keep user-entered sales attached when a source corrects a site's county.
        db.execute("""
            UPDATE events SET fips = (SELECT fips FROM sites WHERE sites.site_id = events.site_id)
            WHERE origin = 'manual' AND EXISTS (
                SELECT 1 FROM sites WHERE sites.site_id = events.site_id AND sites.fips != events.fips
            )
        """)

        # A site created interactively can later appear in the official directory.
        # Reconcile only an unambiguous name and address match in the same county.
        matches = db.execute("""
            SELECT m.site_id AS manual_id, min(s.site_id) AS published_id
            FROM sites m JOIN sites s ON s.fips = m.fips AND lower(s.street) = lower(m.street)
                AND lower(s.name) = lower(m.name)
            WHERE m.origin = 'manual' AND s.origin = 'import' AND m.street != ''
            GROUP BY m.site_id HAVING count(*) = 1
        """).fetchall()
        for match in matches:
            if db.execute("SELECT 1 FROM manual_hotel_profiles WHERE site_id=?", (match["manual_id"],)).fetchone():
                if db.execute("SELECT 1 FROM manual_hotel_profiles WHERE site_id=?", (match["published_id"],)).fetchone():
                    continue
                db.execute("UPDATE manual_hotel_profiles SET site_id=? WHERE site_id=?",
                           (match["published_id"], match["manual_id"]))
            db.execute("UPDATE events SET site_id = ? WHERE site_id = ?",
                       (match["published_id"], match["manual_id"]))
            db.execute("DELETE FROM sites WHERE site_id = ?", (match["manual_id"],))

        # The event CSV is a complete snapshot. A withdrawn source sale must leave training.
        db.execute("DELETE FROM events WHERE origin = 'import'")
        required = ("event_id", "site_id", "county_fips", "property_or_report_label", "street",
                    "period_or_date", "kind", "sale_price_usd", "estimated_sale_usd", "appraisal_usd",
                    "rooms_at_event", "reported_building_sqft", "source_url", "price_basis", "note")
        for r in records(directory / EVENTS, required, "event_id"):
            try:
                db.execute("""
                    INSERT INTO events (event_id, site_id, fips, label, street, period, sale_year, kind,
                        price, estimated_price, appraisal, rooms, sqft, source, price_basis, note)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (r["event_id"], r["site_id"] or None, r["county_fips"], r["property_or_report_label"],
                      r["street"], r["period_or_date"], transactionYear(r["period_or_date"]), r["kind"],
                      number(r["sale_price_usd"]), number(r["estimated_sale_usd"]),
                      number(r["appraisal_usd"]), number(r["rooms_at_event"], integer=True),
                      number(r["reported_building_sqft"], integer=True), r["source_url"],
                      r["price_basis"], r["note"]))
            except (ValueError, OverflowError, sqlite3.IntegrityError) as exc:
                raise ValueError(f"{EVENTS}, {r['event_id']}: {exc}") from exc
        mergeManualSales(db, directory)
