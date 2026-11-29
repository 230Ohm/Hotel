"""Dated sale evidence and in-county comparisons of like hotel properties."""

from datetime import date
from pathlib import Path

from historyInfo.researchFiles import hasResearchCsv
from pricing.hotelSaleHistory import readHotelSaleHistory, readRows, salePeriodBounds


BRAND_FILE = "Kentucky_hotel_sale_brands.csv"
# The service and stay types describe the proposed brand prototype. A sale's reviewed
# property-level classification takes precedence, including atypical conference hotels.
BRAND_FORMATS = {
    "Hampton Inn": ("limited", "transient"), "Hampton Inn & Suites": ("limited", "transient"),
    "Comfort Inn": ("limited", "transient"), "Comfort Inn & Suites": ("limited", "transient"),
    "Comfort Suites": ("limited", "transient"), "Country Inn & Suites": ("limited", "transient"),
    "Sleep Inn": ("limited", "transient"), "Sleep Inn & Suites": ("limited", "transient"),
    "Best Western": ("limited", "transient"), "La Quinta Inn & Suites": ("limited", "transient"),
    "Holiday Inn Express": ("limited", "transient"), "Microtel Inn & Suites": ("limited", "transient"),
    "Hyatt Place": ("select", "transient"), "AC Hotels": ("select", "transient"),
    "Courtyard": ("select", "transient"), "Hilton Garden Inn": ("select", "transient"),
    "Holiday Inn": ("full", "transient"), "Marriott Hotels": ("full", "transient"),
    "Home2 Suites": ("limited", "extended"), "Residence Inn": ("select", "extended"),
    "Independent": (None, None),
}


def brandFormat(brand):
    brand = (brand or "").strip()
    aliases = {"hampton": "Hampton Inn", "hampton by hilton": "Hampton Inn",
               "home2 suites by hilton": "Home2 Suites"}
    name = aliases.get(brand.casefold()) or next((key for key in BRAND_FORMATS if key.casefold() == brand.casefold()), brand)
    return name, *BRAND_FORMATS.get(name, (None, None))


def readBrandReviews(directory):
    path = Path(directory) / BRAND_FILE
    reviews = {}
    for row in readRows(path) if hasResearchCsv(path) else ():
        eventId = row["eventId"]
        if not eventId or eventId in reviews or not row["source"] or not row["siteId"] or not row["county"]:
            raise ValueError(f"Invalid or duplicate hotel sale review in {BRAND_FILE}: {eventId}")
        row["availableBy"] = date.fromisoformat(row["availableBy"])
        row["brandKnownBy"] = date.fromisoformat(row["brandKnownBy"]) if row["brandKnownBy"] else None
        if row["brandKnownBy"] and not row["priorBrandSource"]:
            raise ValueError(f"Missing dated brand evidence for {eventId}")
        if row["sqft"]:
            row["sqft"] = int(row["sqft"])
            if row["sqft"] <= 0 or not row["areaSource"]:
                raise ValueError(f"Invalid floor area evidence for {eventId}")
        reviews[eventId] = row
    return reviews


class HotelComparables:
    def __init__(self, directory):
        directory = Path(directory)
        reviews = readBrandReviews(directory)
        self.brands = sorted(BRAND_FORMATS.keys() | {r["brand"] for r in reviews.values() if r["brand"]})
        self.sales = {}
        if not hasResearchCsv(directory / "Kentucky_property_values.csv"):
            return
        history = readHotelSaleHistory(directory, date.min, date.max)
        for county, sales in history.items():
            for sale in sales:
                review = reviews.get(sale["eventId"])
                if not review or review["comparisonUse"] != "operating hotel":
                    continue
                if review["county"] != county or review["siteId"] != sale["siteId"]:
                    raise ValueError(f"Conflicting site in brand review {sale['eventId']}")
                if not sale["standalone"] or sale["transactionGroup"] or not sale["price"] or not sale["rooms"]:
                    continue
                if "announcement" in sale["period"] or not review["brand"] or not review["stage"]:
                    continue
                area = review["sqft"] or sale.get("sqft") or None
                record = dict(sale, brand=review["brand"], stage=review["stage"], serviceLevel=review["serviceLevel"],
                              stayType=review["stayType"], marketClass=review["marketClass"], sqft=area,
                              pricePerSqft=sale["price"] / area if area else None,
                              availableBy=review["availableBy"], brandSource=review["source"], areaSource=review["areaSource"])
                self.sales.setdefault(county, []).append(record)

    def matchSales(self, county, brand, rooms, stage="established", asOf=None, *, siteId=None,
                   serviceLevel=None, stayType=None):
        """A single room count uses a 25% size window. An explicit range is inclusive."""
        asOf = asOf or date.today()
        if stage not in {"established", "newly opened"}:
            raise ValueError("Choose newly opened or established for the subject hotel.")
        if isinstance(rooms, (tuple, list)) and len(rooms) == 2:
            low, high = rooms
        elif isinstance(rooms, int) and not isinstance(rooms, bool) and rooms > 0:
            low, high = max(1, (3 * rooms + 3) // 4), (5 * rooms) // 4
        else:
            raise ValueError("Enter a positive room count or inclusive room range.")
        if any(type(value) is not int or value < 1 for value in (low, high)) or low > high:
            raise ValueError("Enter a positive room count or increasing room range.")
        brand, defaultService, defaultStay = brandFormat(brand)
        service, stay = serviceLevel or defaultService, stayType or defaultStay
        groups = {"exact": [], "peers": []}
        oldest = date(max(1, asOf.year - 10), asOf.month, min(28, asOf.day) if asOf.month == 2 else asOf.day)
        for sale in self.sales.get(county, ()):
            first, last = salePeriodBounds(sale["period"])
            if (first < oldest or last > asOf or sale["availableBy"] > asOf or sale["stage"] != stage
                    or sale["siteId"] == siteId or not low <= sale["rooms"] <= high):
                continue
            # Independent denotes ownership, not a brand. Require the subject's service
            # and stay type to compare independent properties of the same format.
            if (service and sale["serviceLevel"] != service) or (stay and sale["stayType"] != stay):
                continue
            exact = bool(brand and sale["brand"].casefold() == brand.casefold() and brand != "Independent")
            if exact:
                reason = f"Same brand ({brand})"
            elif service and stay and (service, stay) == (sale["serviceLevel"], sale["stayType"]):
                reason = f"Format peer ({service} service, {stay} stay)"
            else:
                continue
            reason += f", {county} County, {stage}, {sale['rooms']} rooms"
            if sale["marketClass"]:
                reason += f", {sale['marketClass']} segment"
            groups["exact" if exact else "peers"].append(dict(sale, reason=reason))
        return groups
