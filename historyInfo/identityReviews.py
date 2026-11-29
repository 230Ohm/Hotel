"""Documented property identity links for browsing source records in the local catalog."""

import json
from pathlib import Path


REVIEW_FILE = Path(__file__).resolve().parents[1] / "hotelIdentityReviews.json"
TABLE = """CREATE TABLE IF NOT EXISTS catalog_identity_reviews (
    source TEXT NOT NULL, record_id TEXT NOT NULL, target_site TEXT, hotel_name TEXT NOT NULL,
    county TEXT NOT NULL, anchors TEXT NOT NULL, explanation TEXT NOT NULL, documents TEXT NOT NULL,
    applicable INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(source,record_id))"""
COLUMNS = "source,record_id,target_site,hotel_name,county,anchors,explanation,documents"


def publishedReviews():
    if not REVIEW_FILE.is_file():
        return None  # A copied database can use the review evidence it already contains.
    rows = []
    for group in json.loads(REVIEW_FILE.read_text(encoding="utf-8")):
        for record in group["records"]:
            rows.append((record["source"], record["id"], group["siteId"], group["hotel"], group["county"],
                         json.dumps(record["anchors"], sort_keys=True), group["note"],
                         json.dumps(group["documents"], ensure_ascii=False)))
    return sorted(rows)


def hasReviewTable(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE name='catalog_identity_reviews'").fetchone() is not None


def reviewsChanged(db, reviews):
    if reviews is None:
        return False
    if not hasReviewTable(db):
        return bool(reviews)
    return reviews != [tuple(r) for r in db.execute(f"SELECT {COLUMNS} FROM catalog_identity_reviews ORDER BY source,record_id")]


def replaceReviews(db, reviews):
    db.execute(TABLE)
    db.execute("DELETE FROM catalog_identity_reviews")
    db.executemany(f"INSERT INTO catalog_identity_reviews({COLUMNS}) VALUES(?,?,?,?,?,?,?,?)", reviews)


def applyReviews(db, directoryRows):
    """Use a review only while both the original identity and the owner's effective fields still agree."""
    if not hasReviewTable(db):
        return
    db.execute("UPDATE catalog_identity_reviews SET applicable=0 WHERE applicable=1")
    rows = db.execute("""SELECT v.*,r.site_id,r.original_json,
          (SELECT c.overrides_json FROM catalog_corrections c
           WHERE c.source=r.source AND c.record_id=r.record_id ORDER BY c.version DESC LIMIT 1) AS edits
        FROM catalog_identity_reviews v JOIN catalog_records r USING(source,record_id) WHERE r.active=1""")
    for row in rows:
        target = row["target_site"]
        values = json.loads(row["original_json"])
        fields = json.loads(row["anchors"])
        effective = {**values, **json.loads(row["edits"] or "{}")}
        if any(values.get(k) != v or effective.get(k) != v for k,v in fields.items()):
            continue
        if row["site_id"] not in (None, target) or (values.get("site_id") or values.get("siteId")) not in (None, "", target):
            continue
        if target and directoryRows.get(target, {}).get("county") != row["county"]:
            continue
        key = (row["source"],row["record_id"])
        if target:
            db.execute("UPDATE catalog_records SET site_id=? WHERE source=? AND record_id=?", (target, *key))
        db.execute("UPDATE catalog_identity_reviews SET applicable=1 WHERE source=? AND record_id=?", key)


def reviewsForSite(db, siteId):
    if not hasReviewTable(db):
        return {}
    rows = db.execute("""SELECT source,record_id,hotel_name,explanation,documents FROM catalog_identity_reviews
                         WHERE applicable=1 AND target_site IS ?""", (siteId,))
    return {(row["source"],row["record_id"]): dict(hotel=row["hotel_name"],note=row["explanation"],
                                                   documents=json.loads(row["documents"])) for row in rows}
