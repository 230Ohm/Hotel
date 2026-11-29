"""Kentucky parcel tax components, hotel operating permits and brand fee references."""

import csv
from bisect import bisect_left
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from math import isfinite
from pathlib import Path

from historyInfo.researchFiles import hasResearchCsv, openResearchCsv, researchVersion


TAX_SOURCE = "https://revenue.ky.gov/News/Publications/Pages/Property-tax-rate-books.aspx"
HOTEL_PERMIT_SOURCE = "https://apps.legislature.ky.gov/law/kar/titles/902/007/010/"
PERMIT_REFERENCES = {
    "Site zoning, building and fire plan review, mechanical trades":
        "https://onestop.ky.gov/start/Pages/buildingzoning.aspx",
    "State or local building review and inspection jurisdiction":
        "https://dhbc.ky.gov/newstatic_info.aspx?static_id=333",
    "Lodging plans, health inspection and annual operating permit": HOTEL_PERMIT_SOURCE,
    "Guest transient and sales tax":
        "https://revenue.ky.gov/Business/Transient-Room-Tax/Pages/default.aspx",
}
FDD_ROOT = "https://hmd-wp.go-vip.net/wp-content/uploads/2026/10/2026-US-FDD-"
# (new application, royalty %, program %, source slug)
BRAND_FEES = {
    "hampton": (100_000, 6, 4, "Hampton"),
    "home2": (100_000, 6, 3.5, "Home2"),
    "tru": (100_000, 5.5, 4, "Tru"),
}


def isEmptyLegacyAmount(value):
    if value is None:
        return True
    text = str(value).strip()
    if not text:
        return True
    try:
        return Decimal(text).is_zero()
    except InvalidOperation:
        return False


def validateBuildInputs(inputs):
    """Reject old acquisition scenarios before they can be priced as new construction."""
    legacyFields = ("purchasePrice", "renovation", "closingCosts", "extraLand", "closureMonths")
    if inputs.get("mode", "build") != "build" or any(not isEmptyLegacyAmount(inputs.get(key)) for key in legacyFields):
        raise ValueError("The estimator requires a new hotel construction project.")


def franchiseTerms(brand, rooms):
    """Keep brand contract disclosures separate from the owner's share-of-revenue allowance."""
    name = str(brand or "").strip().casefold()
    if name == "independent":
        return dict(initial=0, recurringPct=0, disclosedPct=0, source="", basis="Independent")
    for prefix, (fee, royalty, program, slug) in BRAND_FEES.items():
        if name.split(" ", 1)[0] != prefix:
            continue
        if prefix == "hampton":
            fee += 400 * max(0, rooms - 150)
        disclosed = royalty + program
        return dict(initial=fee, recurringPct=15,
                    disclosedPct=disclosed, royaltyPct=royalty, programPct=program,
                    source=FDD_ROOT + slug + ".pdf",
                    basis="Owner's franchise budget is 15% of total operating revenue.")
    return dict(initial=None, recurringPct=15, disclosedPct=None, source="",
                basis="Owner's franchise budget is 15% of total operating revenue. "
                      "Enter the initial fee from the brand agreement when itemizing costs.")


def operatingPermit(rooms):
    """Annual KY transient hotel fee plus inspection. Rule applies from three rentable units."""
    if rooms < 3:
        return 0
    tier = bisect_left((25, 50, 100, 200, 300, 400, 500, 600), rooms)
    return 100 + 150 + tier * 25


@lru_cache(maxsize=4)
def loadTaxBook(path, modified):
    with openResearchCsv(path) as stream:
        return tuple({**r, "year": int(r["year"]), "realRate": float(r["realRate"]),
                      "tangibleRate": float(r["tangibleRate"])} for r in csv.DictReader(stream))


def readTaxRates(dataDir, county, taxYear=None):
    """Return all available parcel district choices. An explicit tax year must match exactly."""
    path = Path(dataDir) / "Kentucky_property_tax_rates.csv"
    version = researchVersion(path)
    if version is None:
        return []
    records = loadTaxBook(path, version)
    records = [r for r in records if r["county"].casefold() == county.strip().casefold()]
    year = max((r["year"] for r in records), default=None) if taxYear is None else taxYear
    return [dict(r) for r in records if r["year"] == year]


def calculatePropertyTax(realAssessment, tangibleAssessment, rows, extraCharge=0):
    """Use realty and assessed business furniture values plus identified flat local charges."""
    values = (realAssessment, tangibleAssessment, extraCharge)
    if any(isinstance(n, bool) or not isinstance(n, (float, int)) or not isfinite(n)
           or n < 0 for n in values):
        raise ValueError("Enter assessed real estate, business furniture and extra charges as nonnegative dollars.")
    if len({(r["county"], r["year"]) for r in rows}) != 1:
        raise ValueError("Choose tax districts from one county and one tax year.")
    kinds = [r["kind"] for r in rows]
    if any(kinds.count(kind) != 1 for kind in ("state", "county", "school")) or kinds.count("city") > 1:
        raise ValueError("Include the state, countywide total, one school district, and applicable city and special districts.")
    if len({r["id"] for r in rows}) != len(rows):
        raise ValueError("A tax district was selected twice.")
    return extraCharge + sum((realAssessment * float(r["realRate"])
                              + tangibleAssessment * float(r["tangibleRate"])) / 10_000 for r in rows)


def permitDocuments(dataDir, county):
    """County inspection jurisdiction and project-dependent state permit references."""
    records=[]
    path=Path(dataDir)/"Kentucky_permit_jurisdictions.csv"
    if hasResearchCsv(path):
        with openResearchCsv(path) as stream:
            for row in csv.DictReader(stream):
                if row["county"].casefold()==county.casefold():
                    records.append((row["document"],row["source"]))
    if not records:
        records.append(("Find the site's county or city inspectors","https://dhbc.ky.gov/docs_cols.aspx?cat=312"))
    records.extend(PERMIT_REFERENCES.items())
    records.extend([
        ("Confirm local zoning, sign approvals, fire review and occupancy sign-off for the parcel.",
         "https://onestop.ky.gov/start/Pages/buildingzoning.aspx"),
        ("State highway entrance or right-of-way work, when applicable",
         "https://transportation.ky.gov/Permits/Pages/default.aspx"),
        ("Construction stormwater or wastewater discharge, where applicable; confirm local utility tap approvals.",
         "https://eec.ky.gov/Environmental-Protection/Water/Reports/FactSheets/DOW-Permits.pdf"),
    ])
    return records
