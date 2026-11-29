"""Room counts and floor areas as reported by an individual catalog record."""

from collections import defaultdict
from contextlib import closing
from datetime import date
import json
import re

from historyInfo import hotelCatalog as catalog
from historyInfo.localSaleRecords import LOCAL_SALES, SELECT as LOCAL_SALE_ROWS
from pricing.hotelSaleHistory import salePeriodBounds


def formattedCount(value):
    text = str(value or "").strip()
    if not re.fullmatch(r"[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+", text):
        return ""
    number = int(text.replace(",", ""))
    return f"{number:,}" if number > 0 else ""


def withScope(value, scope):
    count = formattedCount(value)
    return f"{count} ({scope})" if count and scope else count


def listedRooms(value):
    parts = str(value or "").split("|")
    if len(parts) == 1:
        return formattedCount(value)
    counts = [formattedCount(part) for part in parts]
    return " / ".join(counts) + " (listings differ)" if all(counts) else ""


def combinedHotels(values):
    name = values.get("hotel_name") or values.get("hotel") or ""
    note = str(values.get("source_note") or values.get("note") or "").casefold()
    return " / " in name or any(
        phrase in note for phrase in ("two hotel buildings", "two brands", "dual-brand", "combined room count")
    )


def reportedAreaScope(note):
    text = str(note).casefold()
    if "lease space" in text or "commercial interests" in text:
        return "mixed project"
    if "manager apartment" in text:
        return "includes apartment"
    if "sale-period proxy" in text:
        return "sale-period proxy"
    return ""


def projectAreaScope(row):
    if "area_scope" in row:
        return str(row["area_scope"] or "").strip().casefold()
    # Older registers and offline catalogs lack the scope field. Recognize only
    # the reviewed build and completion source when reading those records.
    florenceCompletion = (
        "https://clevelandconstruction.com/general-contracting/current-news/"
        "cleveland-construction-completes-construction-of-new-hilton-garden-inn-in-florence-kentucky/"
    )
    if row.get("build_id") == "garden-florence" and row.get("opening_or_build_source_url") == florenceCompletion:
        return "whole hotel at completion"
    return ""


def recordDimensions(record):
    """Return display text for Rooms and Floor area (sq ft), using saved field corrections."""
    source, values = record["source"], record["values"]
    if source == catalog.WEBSITE_CHECKS:
        if values.get("status") == "Audit summary":
            return values.get("summary_rooms", ""), values.get("summary_sqft", "")
        return formattedCount(values.get("rooms")), withScope(values.get("sqft"), values.get("size_scope"))
    if source in (catalog.DIRECTORY, catalog.SOURCE_ROWS):
        return listedRooms(values.get("listed_rooms")), ""
    if source == catalog.EVENTS:
        area = withScope(values.get("reported_building_sqft"), reportedAreaScope(values.get("note")))
        taxYear = values.get("later_area_tax_year")
        later = withScope(values.get("later_assessor_building_sqft"),
                          f"tax {taxYear}" if taxYear else "later assessment")
        return formattedCount(values.get("rooms_at_event")), " / ".join(filter(None, (area, later)))
    if source == catalog.PROJECTS:
        if combinedHotels(values):
            scope = areaScope = "combined hotels"
        else:
            scope, areaScope = "project", projectAreaScope(values) or "project"
        return withScope(values.get("rooms"), scope), withScope(values.get("documented_area_sqft"), areaScope)
    if source == catalog.AREAS:
        return "", withScope(values.get("sqft"), values.get("area_scope") or "project")
    if source == catalog.SALE_AREAS:
        scope = reportedAreaScope(values.get("area_basis")) or values.get("status") or "review"
        period = values.get("area_period")
        label = ", ".join(filter(None, (scope, period)))
        reviewed = withScope(values.get("reviewed_area_sqft"), label)
        modelArea = formattedCount(values.get("model_area_sqft"))
        if modelArea and modelArea != formattedCount(values.get("reviewed_area_sqft")):
            return "", " / ".join(filter(None, (reviewed, f"{modelArea} (model input)")))
        return "", reviewed
    if source == catalog.BRANDS:
        return "", withScope(values.get("sqft"), "sale review")
    if source == catalog.REVIEWS:
        scope = "combined hotels" if combinedHotels(values) else "cost review"
        return withScope(values.get("rooms_at_cost"), scope), ""
    if source == catalog.FAYETTE:
        sale = withScope(values.get("rooms_sale_period"), "at sale")
        directory = withScope(values.get("rooms_directory"), "directory")
        return " / ".join(filter(None, (sale, directory))), formattedCount(values.get("building_sqft"))
    if source == catalog.SALES:
        return formattedCount(values.get("rooms")), ""
    if source == LOCAL_SALES:
        return formattedCount(values.get("rooms")), formattedCount(values.get("sqft"))
    return "", ""


def datedCatalogObservation(source, row):
    """Use only sources that distinguish a completed single hotel from other project scope."""
    if source == catalog.FAYETTE and row.get("use_for_size_model") == "yes" and not row.get("area_marker"):
        return row.get("sale_date"), "sale", row.get("rooms_sale_period"), row.get("building_sqft")
    if source == catalog.SALES and row.get("standalone") == "true":
        return row.get("period"), "sale", row.get("rooms"), None
    if source == catalog.PROJECTS and row.get("opening_period") and row.get("opening_or_build_source_url"):
        if combinedHotels(row):
            return None
        if projectAreaScope(row) == "whole hotel at completion":
            return row["opening_period"], "build", row.get("rooms"), row.get("documented_area_sqft")
        note = str(row.get("source_note") or "").casefold()
        if any(word in note for word in
                ("plans", "proposed", "planned", "residences", "apartments", "gaming", "non-hotel")):
            return None
        return row["opening_period"], "build", row.get("rooms"), None
    if source == catalog.AREAS and row.get("cost_kind") == "reported_cost" and row.get("benchmark") == "yes":
        scope = str(row.get("area_scope") or "").casefold()
        if (not combinedHotels(row) and scope.startswith(("whole ", "entire ")) and "hotel" in scope
                and not any(term in scope for term in ("parking", "mixed", "both", "combined", "commercial"))):
            return row.get("period"), "build", None, row.get("sqft")
    if source == catalog.SALE_AREAS and row.get("status") == "Later assessor only":
        year = re.fullmatch(r"Tax year ([0-9]{4})", row.get("area_period") or "")
        if year:
            return year[1], "assessment", None, row.get("reviewed_area_sqft")
    return None


ROOM_SOURCE_LABELS = {
    "operator": "operator", "property_website": "property page", "tourism_listing": "tourism listing",
    "listed_tourism": "tourism listing", "booking": "travel listing", "trade_listing": "travel listing",
}
ROOM_PRIORITIES = {
    "broker listing": 2, "historical record": 3, "travel listing": 4, "tourism listing": 5,
    "property page": 6, "operator": 7,
}
AREA_PRIORITIES = {
    "permitted project": 2, "broker listing": 3, "transaction report": 3, "assessment": 4,
    "project record": 5, "whole hotel": 5,
}


def websiteMeasurement(rows, field):
    """Reapply the audit's source priority to corrected, property-specific evidence."""
    candidates = []
    for row in rows:
        amount = formattedCount(row.get(field))
        status = row.get("status", "")
        if not amount or status in {"closed", "tourism_closed", "planned", "closure_report"}:
            continue
        if field == "rooms":
            label = ROOM_SOURCE_LABELS.get(status)
            if label is None:
                source = row.get("source", "").casefold()
                broker = any(name in source for name in
                             ("loopnet", "crexi", "cityfeet", "showcase.com", "broker", "matthews real estate"))
                label = "broker listing" if broker else "historical record"
            priority = ROOM_PRIORITIES[label]
        else:
            # The audit exports the assessed area scope. Unverified and mixed areas are ineligible.
            label = row.get("size_scope", "").strip().casefold()
            if label not in AREA_PRIORITIES:
                continue
            priority = AREA_PRIORITIES[label]
        year = row.get("as_of", "")[:4]
        candidates.append((priority, year if year.isdigit() else "", amount, label, row.get("note", "")))
    if not candidates:
        return "", False
    topPriority = max(item[0] for item in candidates)
    top = [item for item in candidates if item[0] == topPriority]
    if topPriority <= 3 or (field == "sqft" and topPriority == 5):
        newest = max(item[1] for item in top)
        top = [item for item in top if not item[1] or item[1] == newest]
    if len({item[2] for item in top}) > 1:
        return "", True
    _, year, amount, label, note = max(top)
    if label == "assessment":
        taxYear = re.search(r"tax year\s+(\d{4})", note, re.I)
        if taxYear:
            year = taxYear[1]
    return withScope(amount, " ".join(filter(None, (label, year)))), False


def listWebsiteSummaries(directory):
    """Keep the published audit until its supporting evidence changes, then refresh the affected fields."""
    db = catalog.openCatalog(directory)
    if db is None:
        return {}
    with closing(db):
        if not catalog.tableExists(db, "catalog_records"):
            return {}
        rows = catalog.effectiveRows(db, "r.active=1 AND r.source=? AND r.site_id IS NOT NULL", (catalog.WEBSITE_CHECKS,))
        summaries, observations, changed = {}, defaultdict(list), defaultdict(set)
        for row in rows:
            values = catalog.valuesOf(row)
            site = row["site_id"]
            if values.get("status") == "Audit summary" and values.get("source") == "Kentucky hotel website audit":
                summaries[site] = values
                continue
            observations[site].append(values)
            if row["edits"]:
                edits = json.loads(row["edits"])
                for field in ("rooms", "sqft"):
                    if field in edits or edits.keys() & {"source", "status", "as_of"}:
                        changed[site].add(field)
                if edits.keys() & {"size_scope", "note"}:
                    changed[site].add("sqft")
        for site, fields in changed.items():
            summary = summaries.setdefault(site, {})
            flags = set(filter(None, summary.get("size_scope", "").split("|")))
            evidence = observations[site]
            notes = []
            if any(row.get("status") in {"closed", "tourism_closed", "closure_report"} for row in evidence):
                flags.add("closed")
                notes.append("Closure reported in the website evidence.")
            for field in sorted(fields):
                text, conflict = websiteMeasurement(evidence, field)
                if conflict:
                    flags.add(field + "_conflict")
                    label = "room counts" if field == "rooms" else "floor areas"
                    notes.append(f"Corrected website sources disagree on {label}.")
                summary["summary_" + field] = text
            summary["size_scope"] = "|".join(sorted(flags))
            if summary.get("note"):
                notes.append("Earlier audit — " + summary["note"])
            summary["note"] = " ".join(["Website evidence corrected.", *notes])
        return summaries


def listDatedHotelDimensions(directory):
    """Latest unambiguous documented measurement per site and field, for display only."""
    db = catalog.openCatalog(directory)
    if db is None:
        return {}
    candidates = defaultdict(list)
    today = date.today()

    def addObservation(site, period, stage, rooms, area):
        try:
            bounds = salePeriodBounds(period or "")
        except ValueError:
            return
        if not bounds or bounds[0] > today:
            return
        for key, raw in (("rooms", rooms), ("sqft", area)):
            value = formattedCount(raw)
            if value:
                candidates[site, key].append((*bounds, value, stage))

    with closing(db):
        db.execute("BEGIN")
        if catalog.tableExists(db, "catalog_records"):
            sources = (catalog.FAYETTE, catalog.SALES, catalog.PROJECTS, catalog.AREAS, catalog.SALE_AREAS, catalog.BRANDS)
            placeholders = ",".join("?" for _ in sources)
            where = f"r.active=1 AND r.site_id IS NOT NULL AND r.source IN ({placeholders})"
            reviewedAreas, salePeriods = {}, {}
            rows = catalog.effectiveRows(db, where, sources)
            for row in rows:
                source, values = row["source"], catalog.valuesOf(row)
                event = row["site_id"], row["record_id"]
                if (source == catalog.BRANDS and values.get("areaSource") and values.get("sqft")
                        and values.get("comparisonUse") == "operating hotel"
                        and values.get("availableBy") and values["availableBy"] <= today.isoformat()):
                    reviewedAreas[event] = values["sqft"]
                observation = datedCatalogObservation(source, values)
                if observation:
                    addObservation(row["site_id"], *observation)
                    if source == catalog.SALES:
                        salePeriods[event] = observation[0]
            # A brand review carries its publication date. The linked standalone sale
            # supplies the transaction date; joining only by site could pick another closing.
            for event in reviewedAreas.keys() & salePeriods.keys():
                addObservation(event[0], salePeriods[event], "sale", None, reviewedAreas[event])
        if catalog.tableExists(db, "events"):
            sales = db.execute(LOCAL_SALE_ROWS + " AND site_id IS NOT NULL AND kind='Reported sale' AND price > 0")
            for sale in sales:
                addObservation(sale["site_id"], sale["period"], "sale", sale["rooms"], sale["sqft"])
        if catalog.tableExists(db, "manual_hotel_facts"):
            for row in db.execute("""SELECT site_id,period,kind,rooms,sqft FROM manual_hotel_facts
                    WHERE scope='hotel' AND available_by<=?""", (today.isoformat(),)):
                addObservation(*row)

    results = {}
    for (site, key), options in candidates.items():
        latest = max(entry[0] for entry in options)
        overlapping = [entry for entry in options if entry[1] >= latest]
        if len({entry[2] for entry in overlapping}) != 1:
            continue
        start, _, value, stage = max(overlapping)
        results.setdefault(site, {})[key] = f"{value} ({start.year} {stage})"
    return results
