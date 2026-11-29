"""Owner-entered hotel records in Hotel_data/hotels.sqlite3. Source notes are stored verbatim."""

from contextlib import closing
from collections import defaultdict
import csv
from datetime import date
from math import isfinite
from pathlib import Path
import re
import sqlite3
from uuid import uuid4

from historyInfo.researchFiles import hasResearchCsv, openResearchCsv
from pricing.hotelSaleHistory import salePeriodBounds


SCHEMA = """
    CREATE TABLE IF NOT EXISTS manual_hotel_profiles (
        site_id TEXT PRIMARY KEY REFERENCES sites(site_id), name TEXT NOT NULL, street TEXT NOT NULL,
        city TEXT NOT NULL, rooms INTEGER, sqft INTEGER, notes TEXT NOT NULL, facts_date TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS manual_hotel_facts (
        observation_id INTEGER PRIMARY KEY, site_id TEXT NOT NULL REFERENCES manual_hotel_profiles(site_id)
            ON UPDATE CASCADE, kind TEXT NOT NULL CHECK(kind IN ('build','sale')),
        period TEXT NOT NULL, amount REAL NOT NULL CHECK(amount > 0), scope TEXT NOT NULL,
        source_note TEXT NOT NULL, available_by TEXT NOT NULL, rooms INTEGER, sqft INTEGER
    );
    CREATE INDEX IF NOT EXISTS manual_facts_site ON manual_hotel_facts(site_id);
    CREATE TABLE IF NOT EXISTS manual_sale_areas (
        event_id TEXT PRIMARY KEY, observation_id INTEGER NOT NULL REFERENCES manual_hotel_facts(observation_id)
    );
"""
PROFILE = """SELECT p.site_id AS siteId, c.name AS county, p.name, p.street, p.city, p.rooms,
                    p.sqft, p.notes, p.facts_date AS factsDate
             FROM manual_hotel_profiles p JOIN sites s ON s.site_id=p.site_id JOIN counties c ON s.fips=c.fips"""
FACT = """SELECT observation_id AS observationId, site_id AS siteId, kind, period, amount, scope,
                 source_note AS sourceNote, available_by AS availableBy, rooms, sqft FROM manual_hotel_facts"""


def readStored(directory, siteId=None):
    path = Path(directory).resolve() / "hotels.sqlite3"
    if not path.is_file():
        return [] if siteId is None else None
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='manual_hotel_profiles'").fetchone():
            return [] if siteId is None else None
        if siteId is None:
            return [dict(r) for r in db.execute(PROFILE + " ORDER BY c.name, p.name, p.street")]
        db.execute("BEGIN")
        row = db.execute(PROFILE + " WHERE p.site_id=?", (siteId,)).fetchone()
        if row is None:
            return None
        observations = [
            dict(r)
            for r in db.execute(FACT + " WHERE site_id=? ORDER BY period, kind, observation_id", (siteId,))
        ]
        for fact in observations:
            if fact["scope"] == "mixed_project":
                fact["modelStatus"] = "Reference only: mixed or partial property scope."
            elif (
                fact["kind"] == "sale"
                and not db.execute(
                    "SELECT 1 FROM events WHERE event_id=?", (f"local-fact-sale-{fact['observationId']}",)
                ).fetchone()
            ):
                fact["modelStatus"] = (
                    "An overlapping transaction covers this period. Its price and scope take precedence."
                )
            else:
                fact["modelStatus"] = (
                    "Whole hotel. Comparable use depends on dates and available measurements."
                )
        return dict(row, observations=observations)


def listManualHotels(directory):
    return readStored(directory)


def readManualHotel(directory, siteId):
    return readStored(directory, siteId)


def positiveNumber(value, label, integer=False):
    if value is None or not str(value).strip():
        return None
    try:
        number = float(str(value).replace(",", "").strip().removeprefix("$"))
    except ValueError:
        raise ValueError(f"Enter a positive number for {label}.") from None
    if not isfinite(number) or number <= 0 or (integer and (not number.is_integer() or number >= 2**63)):
        raise ValueError(f"Enter a positive {'whole ' if integer else ''}number for {label}.")
    return int(number) if integer else number


def validateObservation(raw):
    kind, scope = raw.get("kind"), raw.get("scope", "hotel")
    if kind not in ("build", "sale") or scope not in ("hotel", "mixed_project"):
        raise ValueError("Choose a recorded completed build or closed sale and its scope.")
    period = str(raw.get("period") or "").strip()
    if not re.fullmatch(r"\d{4}(?:-\d{2}(?:-\d{2})?)?", period):
        raise ValueError("Use YYYY, YYYY-MM or YYYY-MM-DD for the event.")
    try:
        bounds = salePeriodBounds(period)
        if (len(period) > 4 and int(period[5:7]) == 0) or (len(period) == 10 and int(period[8:]) == 0):
            raise ValueError
        available = date.fromisoformat(str(raw.get("availableBy") or date.today().isoformat()))
    except ValueError:
        raise ValueError("Enter valid event and source dates.") from None
    if available < bounds[0] or available > date.today():
        raise ValueError(
            "The source date must be on or after the start of the event period and no later than today."
        )
    amount = positiveNumber(raw.get("amount"), "amount")
    note = str(raw.get("sourceNote") or "").strip()
    if amount is None or not note:
        raise ValueError(
            "Enter the actual dollar amount and a source note, such as a ledger or deed reference."
        )
    return dict(
        kind=kind,
        period=period,
        amount=amount,
        scope=scope,
        sourceNote=note,
        availableBy=available.isoformat(),
        rooms=positiveNumber(raw.get("rooms"), "event rooms", True),
        sqft=positiveNumber(raw.get("sqft"), "event floor area", True),
    )


def overlap(left, right):
    a, b = salePeriodBounds(left), salePeriodBounds(right)
    return a is not None and b is not None and a[0] <= b[1] and b[0] <= a[1]


def saveObservation(db, siteId, new, previous):
    rows = [dict(r) for r in db.execute(FACT + " WHERE site_id=?", (siteId,))]
    editing = None
    if previous is not None:
        editing = next((r for r in rows if r["observationId"] == previous.get("observationId")), None)
        if not editing or any(previous.get(key) != value for key, value in editing.items()):
            raise ValueError("This observation changed. Reopen the hotel before saving.")
    for row in rows:
        if row == editing or row["kind"] != new["kind"] or row["scope"] != new["scope"]:
            continue
        if all(row[key] == value for key, value in new.items()):
            if editing:
                raise ValueError("The hotel already has that observation.")
            return
        if new["kind"] == "build" or overlap(row["period"], new["period"]):
            raise ValueError(
                "A record already covers this build or sale period. Select it to correct the details."
            )
    values = (
        siteId,
        new["kind"],
        new["period"],
        new["amount"],
        new["scope"],
        new["sourceNote"],
        new["availableBy"],
        new["rooms"],
        new["sqft"],
    )
    if editing:
        db.execute(
            """UPDATE manual_hotel_facts SET site_id=?,kind=?,period=?,amount=?,scope=?,
                      source_note=?,available_by=?,rooms=?,sqft=? WHERE observation_id=?""",
            (*values, editing["observationId"]),
        )
    else:
        db.execute(
            """INSERT INTO manual_hotel_facts(site_id,kind,period,amount,scope,source_note,
                      available_by,rooms,sqft) VALUES(?,?,?,?,?,?,?,?,?)""",
            values,
        )


def saveManualHotel(
    directory,
    *,
    county,
    name,
    street,
    city="",
    rooms=None,
    sqft=None,
    notes="",
    siteId=None,
    observation=None,
    observations=(),
    previousObservation=None,
    previousHotel=None,
    createOnly=False,
):
    from classifier.storage import connect
    from historyInfo.csv_import import COUNTIES, EVENTS, SITES, importData

    directory = Path(directory)
    county, name, street, city, notes = (str(v or "").strip() for v in (county, name, street, city, notes))
    if not all((county, name, street)):
        raise ValueError("Enter the county, hotel name and street address.")
    roomCount = positiveNumber(rooms, "rooms", True)
    area = positiveNumber(sqft, "floor area", True)
    entries = list(observations)
    if entries and (observation is not None or previousObservation is not None):
        raise ValueError("Save a batch of observations or edit one observation at a time.")
    if observation is not None:
        entries.append(observation)
    new = [validateObservation(row) for row in entries]
    if previousObservation is not None and not new:
        raise ValueError("Select the observation to update.")
    with closing(connect(directory / "hotels.sqlite3")) as db:
        # A copied standalone database remains editable. A fresh data folder can also supply its catalog.
        if all(hasResearchCsv(directory / f) for f in (COUNTIES, EVENTS, SITES)):
            importData(db, directory)
        with db:
            db.execute("BEGIN IMMEDIATE")
            location = db.execute(
                "SELECT fips FROM counties WHERE name=? COLLATE NOCASE", (county,)
            ).fetchone()
            if not location:
                raise ValueError("Select a Kentucky county in the local catalog.")
            fips = location["fips"]
            if siteId:
                if not db.execute(
                    "SELECT 1 FROM sites WHERE site_id=? AND fips=?", (siteId, fips)
                ).fetchone():
                    raise ValueError("The selected site is no longer in this county. Reload the directory.")
            else:
                matches = db.execute(
                    """SELECT DISTINCT s.site_id FROM sites s
                    LEFT JOIN manual_hotel_profiles p ON s.site_id=p.site_id
                    WHERE s.fips=? AND (s.street=? COLLATE NOCASE OR p.street=? COLLATE NOCASE)""",
                    (fips, street, street),
                ).fetchall()
                if len(matches) > 1:
                    raise ValueError("More than one hotel uses this address. Select a directory site.")
                if matches:
                    siteId = matches[0]["site_id"]
                else:
                    siteId = "local-site-" + uuid4().hex
                    db.execute(
                        """INSERT INTO sites(site_id,fips,name,street,city,zip5,origin)
                                  VALUES(?,?,?,?,?,'','manual')""",
                        (siteId, fips, name, street, city),
                    )
            old = db.execute(PROFILE + " WHERE p.site_id=?", (siteId,)).fetchone()
            if old and createOnly:
                raise ValueError("This hotel already has a manual profile. Its saved entries were preserved.")
            if previousHotel is not None and (
                not old or any(previousHotel.get(k) != old[k] for k in old.keys())
            ):
                raise ValueError("This property changed. Reopen it before saving.")
            known = (
                old["factsDate"]
                if old and (roomCount, area) == (old["rooms"], old["sqft"])
                else date.today().isoformat()
            )
            db.execute(
                """UPDATE sites SET name=?,street=?,city=? WHERE site_id=? AND origin='manual'""",
                (name, street, city, siteId),
            )
            db.execute(
                """INSERT INTO manual_hotel_profiles VALUES(?,?,?,?,?,?,?,?)
                ON CONFLICT(site_id) DO UPDATE SET name=excluded.name,street=excluded.street,
                city=excluded.city,rooms=excluded.rooms,sqft=excluded.sqft,notes=excluded.notes,
                facts_date=excluded.facts_date""",
                (siteId, name, street, city, roomCount, area, notes, known),
            )
            for entry in new:
                saveObservation(db, siteId, entry, previousObservation)
            mergeManualSales(db, directory)
            return siteId


def mergeManualSales(db, directory):
    """Rebuild the event projection; a matching published sale always wins, including excluded portfolios."""
    db.execute("DELETE FROM events WHERE origin='manual' AND event_id GLOB 'local-fact-sale-*'")
    db.execute("DELETE FROM manual_sale_areas")
    excluded = set()
    candidates = defaultdict(list)
    for row in db.execute("""SELECT site_id,period,event_id,kind,price,note FROM events WHERE site_id IS NOT NULL AND
                             kind NOT IN ('Appraisal','Estimated sale')"""):
        candidates[row["site_id"]].append((row["period"], row["event_id"], row["price"]))
        if row["kind"] != "Reported sale" or any(
            t in row["note"].casefold() for t in ("shareholder in the buyer", "closed hotel", "former hotel.")
        ):
            excluded.add(row["event_id"])
    for filename, idKey, exclude in (
        ("Kentucky_property_values.csv", "event_id", lambda r: r.get("transaction_group_id")),
        (
            "Kentucky_hotel_sale_brands.csv",
            "eventId",
            lambda r: r.get("comparisonUse") in {"mixed assets", "distressed", "portfolio", "redevelopment"},
        ),
    ):
        path = Path(directory) / filename
        if hasResearchCsv(path):
            with openResearchCsv(path) as stream:
                excluded.update(r[idKey] for r in csv.DictReader(stream) if exclude(r))
    appendix = Path(directory) / "Kentucky_sale_financials.csv"
    if hasResearchCsv(appendix):
        with openResearchCsv(appendix) as stream:
            for sale in csv.DictReader(stream):
                if sale.get("siteId") and sale.get("period"):
                    try:
                        price = float(sale.get("price", "").replace(",", "").removeprefix("$"))
                    except ValueError:
                        price = None
                    candidates[sale["siteId"]].append((sale["period"], sale["eventId"], price))
                    if (
                        sale.get("standalone", "").lower() == "false"
                        or sale.get("category") in {"closed_redevelopment", "redevelopment_candidate"}
                        or any(
                            t in sale.get("scope", "").casefold()
                            for t in ("plus commercial space and parking", "historic castle estate")
                        )
                    ):
                        excluded.add(sale["eventId"])
    for row in db.execute("""SELECT f.*,p.name,p.street,s.fips FROM manual_hotel_facts f
            JOIN manual_hotel_profiles p USING(site_id) JOIN sites s USING(site_id)
            WHERE f.kind='sale' AND f.scope='hotel'"""):
        references = db.execute(
            """SELECT period FROM manual_hotel_facts WHERE site_id=? AND kind='sale'
                                   AND amount=? AND scope='mixed_project'""",
            (row["site_id"], row["amount"]),
        )
        if any(overlap(ref["period"], row["period"]) for ref in references):
            continue
        matches = [
            (eventId, price)
            for period, eventId, price in candidates[row["site_id"]]
            if overlap(row["period"], period)
        ]
        if matches:
            ids = {eventId for eventId, _ in matches}
            if (
                len(ids) == 1
                and not ids.intersection(excluded)
                and (row["sqft"] or row["rooms"])
                and any(price == row["amount"] for _, price in matches)
            ):
                db.execute(
                    "INSERT OR IGNORE INTO manual_sale_areas VALUES(?,?)",
                    (matches[0][0], row["observation_id"]),
                )
            continue
        db.execute(
            """INSERT INTO events(event_id,site_id,fips,label,street,period,sale_year,
                      kind,price,sqft,rooms,source,price_basis,note,origin)
                      VALUES(?,?,?,?,?,?,?,'Reported sale',?,?,?,?,'User-documented closed whole-hotel sale','','manual')""",
            (
                f"local-fact-sale-{row['observation_id']}",
                row["site_id"],
                row["fips"],
                row["name"],
                row["street"],
                row["period"],
                int(row["period"][:4]),
                row["amount"],
                row["sqft"],
                row["rooms"],
                row["source_note"],
            ),
        )


def manualCountyBuilds(directory, county):
    path = Path(directory).resolve() / "hotels.sqlite3"
    if not path.is_file():
        return []
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='manual_hotel_facts'").fetchone():
            return []
        return [
            dict(r)
            for r in db.execute(
                """SELECT f.*,p.name,p.street,p.city,p.county
            FROM ("""
                + FACT
                + """) f JOIN ("""
                + PROFILE
                + """) p USING(siteId)
            WHERE f.kind='build' AND p.county=? ORDER BY period,p.name""",
                (county,),
            )
        ]


def mergeManualBuilds(evidence, sales):
    """Publish eligible manual builds to the physical-cost comparison, once per original project."""
    evidence.execute("DELETE FROM construction WHERE project_id GLOB 'local-fact-build-*'")
    for fact in sales.execute("""SELECT f.*,p.name,p.street,s.name AS listed,c.name AS county
                   FROM manual_hotel_facts f JOIN manual_hotel_profiles p USING(site_id)
                   JOIN sites s USING(site_id) JOIN counties c ON s.fips=c.fips
                   WHERE f.kind='build' AND f.scope='hotel'"""):
        registered = evidence.execute(
            """SELECT DISTINCT b.period,b.benchmark,b.cost_usd,b.sqft,b.cost_scope,b.area_scope FROM construction b
            LEFT JOIN project_register r ON r.project_id=b.project_id
            WHERE b.county=? AND b.cost_kind='reported_cost' AND
            (r.site_id=? OR b.hotel=? COLLATE NOCASE OR b.hotel=? COLLATE NOCASE)""",
            (fact["county"], fact["site_id"], fact["name"], fact["listed"]),
        )
        if any(
            overlap(r["period"], fact["period"])
            and (
                r["benchmark"]
                or r["cost_usd"] == fact["amount"]
                and (
                    r["sqft"] == fact["sqft"]
                    or any(
                        token in (r["cost_scope"] + " " + r["area_scope"]).casefold()
                        for token in ("mixed-use", "mixed use", "lease space", "other buildings", "portfolio")
                    )
                )
            )
            for r in registered
        ):
            continue
        references = sales.execute(
            """SELECT period FROM manual_hotel_facts WHERE site_id=? AND kind='build'
                                    AND amount=? AND scope='mixed_project'""",
            (fact["site_id"], fact["amount"]),
        )
        if any(overlap(r["period"], fact["period"]) for r in references):
            continue
        area = fact["sqft"]
        evidence.execute(
            """INSERT INTO construction VALUES(?,?,?,?,?,?,NULL,'reported_cost',?,?,?,?,?,?)""",
            (
                f"local-fact-build-{fact['observation_id']}",
                fact["county"],
                fact["name"],
                fact["period"],
                area,
                fact["amount"],
                int(area is not None),
                "Hotel gross floor area" if area else "",
                "Original whole-hotel development cost",
                fact["source_note"] if area else "",
                fact["source_note"],
                f"Manual database observation {fact['observation_id']}, available {fact['available_by']}",
            ),
        )


def addManualFeatures(store, sales, evidence):
    acceptedBuilds = (
        None
        if evidence is None
        else {
            r["project_id"]: r["benchmark"]
            for r in evidence.execute(
                "SELECT project_id,benchmark FROM construction WHERE project_id GLOB 'local-fact-build-*'"
            )
        }
    )
    acceptedSales = {
        r[0]
        for r in sales.execute("""SELECT observation_id FROM manual_sale_areas
                UNION SELECT f.observation_id FROM manual_hotel_facts f JOIN events e
                ON e.event_id='local-fact-sale-' || f.observation_id""")
    }
    mixedBuilds = defaultdict(list)
    for ref in sales.execute(FACT + " WHERE kind='build' AND scope='mixed_project'"):
        mixedBuilds[ref["siteId"], ref["amount"]].append(ref["period"])
    for row in sales.execute(FACT):
        if row["scope"] != "hotel":
            continue
        site = row["siteId"]
        if row["kind"] == "sale" and row["observationId"] not in acceptedSales:
            continue
        if row["kind"] == "build" and any(
            overlap(row["period"], period) for period in mixedBuilds[site, row["amount"]]
        ):
            continue
        projectId = f"local-fact-build-{row['observationId']}"
        if row["kind"] == "build" and acceptedBuilds is not None and projectId not in acceptedBuilds:
            continue
        period = salePeriodBounds(row["period"])
        released = date.fromisoformat(row["availableBy"])
        for key in ("rooms", "sqft"):
            if row[key]:
                store.observations[site].append((period[1], released, key, float(row[key])))
        if row["kind"] != "build" or row["scope"] != "hotel":
            continue
        store.observations[site].append((period[1], released, "buildCost", row["amount"]))
        if row["sqft"] and (acceptedBuilds is None or acceptedBuilds[projectId]):
            county = store.sites[site]["county"]
            store.countyCosts[county].append((period[1], released, row["amount"] / row["sqft"], (site,)))
