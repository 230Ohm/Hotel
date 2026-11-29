"""Expose sales entered through the research menu in the native hotel's record history."""

from contextlib import closing
from datetime import date
import json
from pathlib import Path
import sqlite3


LOCAL_SALES = "Local sale register"
FIELDS = ("period", "price", "rooms", "sqft", "source", "note")
SELECT = """SELECT event_id, site_id, period, price, rooms, sqft, source, note
            FROM events WHERE origin='manual' AND event_id GLOB 'local-sale-*'"""


def asRecord(db, row):
    values = {key: "" if row[key] is None else str(row[key]) for key in FIELDS}
    previous = None
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='local_sale_originals'").fetchone():
        previous = db.execute("SELECT original,version FROM local_sale_originals WHERE event_id=?",
                              (row["event_id"],)).fetchone()
    return dict(source=LOCAL_SALES, id=row["event_id"], siteId=row["site_id"], label="Research menu sale",
                values=values, editableFields=list(FIELDS), original=json.loads(previous[0]) if previous else values.copy(),
                version=previous[1] if previous else 0)


def readLocalSales(directory, siteId):
    path = Path(directory).resolve() / "hotels.sqlite3"
    if not siteId or not path.is_file():
        return []
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='events'").fetchone():
            return []
        return [asRecord(db, row) for row in db.execute(SELECT + " AND site_id=? ORDER BY period", (siteId,))]


def saveLocalSale(directory, record, values):
    from historyInfo.manualHotels import validateObservation
    from pricing.hotelSaleHistory import salePeriodBounds

    if not set(values).issubset(FIELDS):
        raise ValueError("Choose an editable sale field.")
    path = Path(directory).resolve() / "hotels.sqlite3"
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=10)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN IMMEDIATE")
        query = SELECT + " AND event_id=? AND site_id=?"
        key = (record["id"], record["siteId"])
        row = db.execute(query, key).fetchone()
        if row is None:
            raise ValueError("This local sale is no longer available. Reopen the hotel.")
        current = asRecord(db, row)
        if current["version"] != record["version"] or current["values"] != record["values"]:
            raise ValueError("This local sale changed in another window. Reopen it before editing.")
        modified = {**current["values"], **values}
        day = date.fromisoformat(modified["period"].strip())
        fact = validateObservation(dict(kind="sale", scope="hotel", period=day.isoformat(),
                                        amount=modified["price"], sqft=modified["sqft"], rooms=modified["rooms"],
                                        sourceNote=modified["source"], availableBy=date.today().isoformat()))
        for other in db.execute("""SELECT period FROM events WHERE site_id=? AND event_id!=?
                                   AND kind='Reported sale'""", (row["site_id"], row["event_id"])):
            bounds = salePeriodBounds(other["period"])
            if bounds and bounds[0] <= day <= bounds[1] and row["period"] != day.isoformat():
                raise ValueError("A sale already covers this date at the selected hotel.")
        db.execute("""CREATE TABLE IF NOT EXISTS local_sale_originals (
                       event_id TEXT PRIMARY KEY, original TEXT NOT NULL, version INTEGER NOT NULL)""")
        db.execute("""INSERT INTO local_sale_originals VALUES(?,?,1) ON CONFLICT(event_id)
                      DO UPDATE SET version=version+1""", (row["event_id"], json.dumps(current["original"])))
        db.execute("""UPDATE events SET period=?, sale_year=?, price=?, rooms=?, sqft=?, source=?, note=?
                      WHERE event_id=?""", (day.isoformat(), day.year, fact["amount"], fact["rooms"], fact["sqft"],
                                           fact["sourceNote"], modified["note"].strip(), row["event_id"]))
        return asRecord(db, db.execute(query, key).fetchone())
