"""Kentucky hotel sales, closing evidence and property-level financial disclosures."""

import calendar
import csv
from datetime import date
from pathlib import Path
import re

from historyInfo.researchFiles import hasResearchCsv, openResearchCsv


def readRows(path):
    with openResearchCsv(path) as stream:
        return list(csv.DictReader(stream))


def salePeriodBounds(period):
    """Respect the precision of county dates and broker announcement periods."""
    match = re.fullmatch(r"(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?(?: announcement)?", period)
    if not match:
        return None
    year, month, day = (int(value) if value else None for value in match.groups())
    if day:
        return date(year, month, day), date(year, month, day)
    if month:
        return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])
    return date(year, 1, 1), date(year, 12, 31)


def readHotelSaleHistory(directory, startDate, endDate):
    """Group documented sales in the inclusive window by county, preserving transaction scope."""
    directory = Path(directory)
    if startDate > endDate:
        raise ValueError("The sale history start date must precede the end date.")
    namesPath = directory / "Kentucky_hotel_directory.csv"
    names = {r["site_id"]: r["listed_name"] for r in readRows(namesPath)} if hasResearchCsv(namesPath) else {}
    profilePath = directory / "Fayette_hotel_sales.csv"
    profiles = {(r["address"], r["sale_date"]): r for r in readRows(profilePath)
                if r["opened_year"] and r["profile_url"]} if hasResearchCsv(profilePath) else {}
    events = {}
    basePath = directory / "Kentucky_property_values.csv"
    for row in readRows(basePath):
        if not (row["kind"] == "Reported sale" or row["kind"].startswith("Sale,")):
            continue
        label = row["property_or_report_label"]
        note = row["note"]
        if label in {"Hotel/Motel", "Hospitality/Recreation"} or label.startswith("Hotel parcel at "):
            label = names.get(row["site_id"]) or row["street"] or label
            if names.get(row["site_id"]):
                note = f"{note} The directory names this site. Its brand at transfer can differ.".strip()
        profile = profiles.get((row["street"], row["period_or_date"]), {})
        events[row["event_id"]] = {
            "eventId": row["event_id"], "siteId": row["site_id"], "county": row["county"], "hotel": label,
            "period": row["period_or_date"], "price": row["sale_price_usd"],
            "rooms": row["rooms_at_event"], "sqft": float(row["reported_building_sqft"]) if row.get("reported_building_sqft") else None,
            "category": "unclassified", "buildId": "",
            "openingPeriod": profile.get("opened_year", ""), "scope": row["price_basis"],
            "standalone": False, "comparable": False, "source": row["source_url"],
            "additionalSources": profile.get("profile_url", ""), "note": note,
            "financials": "", "financePeriod": "", "transactionGroup": row.get("transaction_group_id", ""),
        }

    detailPath = directory / "Kentucky_sale_financials.csv"
    if not hasResearchCsv(detailPath):
        detailPath = Path(__file__).with_name("Kentucky_sale_financials.csv")
    for detail in readRows(detailPath) if hasResearchCsv(detailPath) else []:
        key = detail["eventId"]
        # Some rows annotate transactions that older local study releases do not include.
        if key not in events and not all(detail.get(field) for field in ("county", "period", "hotel", "source")):
            continue
        record = events.setdefault(key, {"eventId": key, "buildId": "", "transactionGroup": ""})
        if record.get("county") and detail.get("county") and record["county"] != detail["county"]:
            raise ValueError(f"County mismatch in sale evidence for {key}")
        # Use the same closing consideration as the sale-price model. The finance report can
        # independently disclose a different amount; both documents stay visible in Hotel records.
        record.update({k: v for k, v in detail.items() if v and (k != "price" or not record.get("price"))})

    history = {}
    for event in events.values():
        bounds = salePeriodBounds(event["period"])
        if not bounds or bounds[0] < startDate or bounds[1] > endDate:
            continue
        event["year"] = bounds[0].year
        for key in ("siteId", "buildId", "peerBasis", "openingPeriod", "financePeriod", "scope", "note", "source", "transactionGroup"):
            event.setdefault(key, "")
        event["price"] = float(event["price"]) if event.get("price") else None
        event["rooms"] = int(event["rooms"]) if event.get("rooms") else None
        event["standalone"] = str(event.get("standalone", "")).lower() == "true"
        event["comparable"] = str(event.get("comparable", "")).lower() == "true"
        event["pricePerRoom"] = event["price"] / event["rooms"] if event["price"] and event["rooms"] else None
        event["additionalSources"] = list(filter(None, event.get("additionalSources", "").split("|")))
        lines = list(filter(None, event.get("financials", "").split("|")))
        for key in ("hotelRevenue", "hotelOperatingExpenses", "hotelOperatingIncome", "hotelNetIncome",
                    "hotelEbitdaMultiple", "sellerNetProceeds", "sellerAccountingGain"):
            event[key] = float(event[key]) if event.get(key) else None
        income, revenue = event["hotelOperatingIncome"], event["hotelRevenue"]
        event["operatingMargin"] = income / revenue if income is not None and revenue else None
        if event["operatingMargin"] is not None:
            lines.append(f"{event['financePeriod']} operating margin {event['operatingMargin']:.1%} "
                         "(reported operating income / total revenue).")
        if event["hotelEbitdaMultiple"] and event["price"]:
            implied = event["price"] / event["hotelEbitdaMultiple"]
            lines.append(f"{event['financePeriod']} hotel EBITDA approximately ${implied:,.0f}, "
                         f"derived from the seller's rounded {event['hotelEbitdaMultiple']:g}x sale multiple.")
        event["financials"] = lines
        history.setdefault(event["county"], []).append(event)
    for items in history.values():
        items.sort(key=lambda r: (r["period"], r["eventId"]), reverse=True)
    return history
