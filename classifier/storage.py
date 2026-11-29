"""Local hotel inventory and transaction storage."""

import sqlite3
from pathlib import Path
from uuid import uuid4

from regression import Sale
from historyInfo.manualHotels import SCHEMA as MANUAL_SCHEMA
from pricing.hotelSaleHistory import salePeriodBounds


def connect(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS counties (
            fips TEXT PRIMARY KEY, name TEXT NOT NULL, region TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS sites (
            site_id TEXT PRIMARY KEY, fips TEXT NOT NULL REFERENCES counties(fips),
            name TEXT NOT NULL, street TEXT NOT NULL, city TEXT NOT NULL,
            zip5 TEXT NOT NULL, aliases TEXT NOT NULL DEFAULT '',
            origin TEXT NOT NULL DEFAULT 'import',
            UNIQUE (site_id, fips)
        );
        CREATE TABLE IF NOT EXISTS events (
            event_id TEXT PRIMARY KEY, site_id TEXT, fips TEXT NOT NULL REFERENCES counties(fips),
            label TEXT NOT NULL, street TEXT NOT NULL,
            period TEXT NOT NULL, sale_year INTEGER, kind TEXT NOT NULL,
            price REAL, estimated_price REAL, appraisal REAL, rooms INTEGER, sqft INTEGER,
            source TEXT NOT NULL, price_basis TEXT NOT NULL, note TEXT NOT NULL,
            origin TEXT NOT NULL DEFAULT 'import',
            FOREIGN KEY (site_id, fips) REFERENCES sites(site_id, fips)
        );
        CREATE INDEX IF NOT EXISTS events_site_period ON events(site_id, period);
    """)
    db.executescript(MANUAL_SCHEMA)
    return db


def counties(db):
    return db.execute("SELECT fips, name FROM counties ORDER BY name").fetchall()


def findSites(db, fips, term):
    return db.execute("""
        SELECT site_id, name, street, city FROM sites
        WHERE fips = ? AND (instr(lower(name), lower(?)) > 0
            OR instr(lower(street), lower(?)) > 0 OR instr(lower(aliases), lower(?)) > 0)
        ORDER BY name, street, site_id
    """, (fips, term, term, term)).fetchall()


def saveSale(db, *, site_id, fips, name, street, period, price, sqft, source):
    """Save the site and sale together, rechecking duplicates under a write lock."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        if site_id is None:
            match = db.execute("""
                SELECT site_id FROM sites WHERE fips = ? AND lower(street) = lower(?)
            """, (fips, street)).fetchone()
            if match:
                raise ValueError("This address is already in the directory. Select its existing site.")
            site_id = f"local-site-{uuid4().hex}"
            db.execute("""
                INSERT INTO sites (site_id, fips, name, street, city, zip5, origin)
                VALUES (?, ?, ?, ?, '', '', 'manual')
            """, (site_id, fips, name, street))
        duplicate = db.execute("""
            SELECT event_id FROM events WHERE site_id = ? AND kind = 'Reported sale'
                AND (period = ? OR (price = ? AND length(period) >= 7
                     AND substr(period, 1, 7) = substr(?, 1, 7)
                     AND substr(period, 8, 1) IN ('', ' ')))
        """, (site_id, period, price, period)).fetchone()
        if duplicate:
            raise ValueError(f"Possible duplicate of {duplicate['event_id']}. Sale was not added.")
        event_id = f"local-sale-{uuid4().hex}"
        db.execute("""
            INSERT INTO events (event_id, site_id, fips, label, street, period, sale_year,
                kind, price, sqft, source, price_basis, note, origin)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'Reported sale', ?, ?, ?, 'User-reported closed sale', '', 'manual')
        """, (event_id, site_id, fips, name, street, period, int(period[:4]), price, sqft, source))
        return event_id


def trainingSales(db, *, asOf=None, manualCutoff=None):
    """Read unique sales, using a dated, matched area only when the published event lacks one."""
    rows = db.execute("""
        SELECT e.event_id, e.site_id, e.sale_year, c.name AS county, e.sqft, e.price, e.period,
               a.sqft AS added_area, a.available_by AS area_date, f.available_by AS fact_date
        FROM events e JOIN counties c ON c.fips = e.fips
        LEFT JOIN manual_sale_areas x ON x.event_id=e.event_id
        LEFT JOIN manual_hotel_facts a ON a.observation_id=x.observation_id
        LEFT JOIN manual_hotel_facts f ON e.event_id='local-fact-sale-' || f.observation_id
        WHERE e.site_id IS NOT NULL AND e.kind = 'Reported sale' AND e.price > 0
        ORDER BY e.origin, e.event_id
    """)
    result = []
    seen = set()
    deadlines = [day.isoformat() for day in (asOf, manualCutoff) if day is not None]
    deadline = min(deadlines) if deadlines else None
    for row in rows:
        if asOf is not None:
            period = salePeriodBounds(row['period'])
            if not period or period[1] >= asOf:
                continue
        if deadline and row['fact_date'] and row['fact_date'] >= deadline:
            continue
        area = row['sqft']
        if (not area or area <= 0) and (not deadline or (row['area_date'] and row['area_date'] < deadline)):
            area = row['added_area']
        if not area or area <= 0:
            continue
        key = (row['site_id'], row['period'], row['price'])
        if key in seen:
            continue
        seen.add(key)
        result.append(Sale(row['event_id'], row['site_id'], row['sale_year'],
                           row['county'], area, row['price']))
    return result


def inventorySummary(db):
    totals = db.execute("""
        SELECT (SELECT count(*) FROM counties) AS counties,
               (SELECT count(*) FROM sites) AS sites, count(*) AS events,
               count(CASE WHEN kind = 'Reported sale' THEN 1 END) AS reported,
               count(CASE WHEN kind = 'Reported sale' AND (price IS NULL OR price <= 0) THEN 1 END) AS no_price,
               count(CASE WHEN kind = 'Reported sale' AND price > 0 AND (sqft IS NULL OR sqft <= 0)
                          AND NOT EXISTS (SELECT 1 FROM manual_sale_areas x JOIN manual_hotel_facts f
                              ON f.observation_id=x.observation_id WHERE x.event_id=events.event_id AND f.sqft>0)
                          THEN 1 END) AS no_area,
               count(CASE WHEN kind = 'Reported sale' AND price > 0 AND sqft > 0
                          AND site_id IS NULL THEN 1 END) AS no_site
        FROM events
    """).fetchone()
    return totals
