"""County-specific Kentucky land prices in recorded nominal dollars."""

import csv
from calendar import monthrange
from dataclasses import dataclass, replace
from datetime import date, timedelta
from functools import lru_cache
from math import asin, cos, isfinite, radians, sin, sqrt
from pathlib import Path
from statistics import fmean, median

from historyInfo.researchFiles import hasResearchCsv, openResearchCsv


@dataclass(frozen=True)
class LandRecord:
    recordId: str
    county: str
    submarket: str
    address: str
    date: str
    kind: str
    acres: float | None
    price: float
    zoning: str
    hotelUse: str
    source: str
    notes: str
    parcel: str = ""
    zoningSource: str = ""
    latitude: float | None = None
    longitude: float | None = None
    distanceMiles: float | None = None

    @property
    def pricePerAcre(self):
        return self.price / self.acres if self.acres else None


@dataclass(frozen=True)
class LandEstimate:
    county: str
    metro: str
    status: str
    amount: float | None
    pricePerAcre: float | None
    lowPerAcre: float | None
    highPerAcre: float | None
    records: tuple
    references: tuple
    basisRecords: tuple = ()
    basisNote: str = ""
    donorCounties: tuple = ()
    borderSteps: int = 0
    donorEstimates: tuple = ()
    metroMembers: tuple = ()


def readRows(path):
    with openResearchCsv(path) as source:
        return list(csv.DictReader(source))


def optionalNumber(value):
    if value is None or value == "":
        return None
    number = float(value)
    if not isfinite(number):
        raise ValueError("Enter a finite land price, acreage or coordinate.")
    return number


def observationDate(value):
    """A month-only transfer enters historical comparisons after the month has elapsed."""
    if len(value) == 7:
        first = date.fromisoformat(value + "-01")
        return first.replace(day=monthrange(first.year, first.month)[1])
    return date.fromisoformat(value)


def distanceMiles(latA, lonA, latB, lonB):
    h = (
        sin(radians(latB - latA) / 2) ** 2
        + cos(radians(latA)) * cos(radians(latB)) * sin(radians(lonB - lonA) / 2) ** 2
    )
    return 7917.52 * asin(min(1.0, sqrt(h)))


GENERAL = "commercial development; hotel use unverified"
PROJECT_PURCHASE = "documented hotel development purchase"


def selectBasis(records):
    """Return a single evidence class. Listings and closed transactions have different meanings."""
    projectSales = tuple(r for r in records if r.kind == "sale" and r.hotelUse == PROJECT_PURCHASE)
    hotelSales = tuple(
        r for r in records if r.kind == "sale" and r.hotelUse not in {GENERAL, PROJECT_PURCHASE}
    )
    hotelAsks = tuple(r for r in records if r.kind == "listing" and r.hotelUse != GENERAL)
    generalSales = tuple(r for r in records if r.kind == "sale" and r.hotelUse == GENERAL)
    generalAsks = tuple(r for r in records if r.kind == "listing" and r.hotelUse == GENERAL)
    if len(projectSales) >= 2:
        return projectSales, "closed sales" if len(projectSales) >= 3 else "hotel project sale references"
    if projectSales:
        if hotelAsks:
            return hotelAsks, "local asking median" if len(hotelAsks) > 1 else "listing scenario"
        return projectSales, "hotel project sale references"
    if len(hotelSales) >= 3:
        return hotelSales, "closed sales"
    if hotelAsks:
        return hotelAsks, "local asking median" if len(hotelAsks) > 1 else "listing scenario"
    if len(generalSales) >= 3:
        return generalSales, "commercial sales"
    if generalAsks:
        return generalAsks, "commercial asking"
    if hotelSales:
        return hotelSales, "sale reference"
    if generalSales:
        return generalSales, "commercial sale reference"
    return (), "land price needed"


def describeBasis(records, comparableSales):
    if not records:
        return ""
    earliest = min(r.date for r in records)
    latest = max(r.date for r in records)
    period = earliest if latest == earliest else f"{earliest} to {latest}"
    if records[0].kind == "listing":
        prices = [r.price for r in records]
        measure = "Median whole-lot asking price" if len(prices) > 1 else "Whole-lot asking price"
        note = (
            f"{measure} from {len(prices)} offered parcel(s), checked {period}. "
            f"Observed asking range ${min(prices):,.0f}–${max(prices):,.0f}."
        )
        if len(prices) % 2 == 0:
            note += " The median is the midpoint of the two middle asks."
        if comparableSales:
            note += f" {len(comparableSales)} comparable closed sale(s) are shown separately."
    else:
        note = (
            f"{len(records)} comparable closed sale(s), {period}. "
            "Site allowance uses the median sale price per acre scaled to the requested acreage."
        )
    if records[0].hotelUse == PROJECT_PURCHASE:
        note += " Purchases documented for specific hotel development projects."
        otherCount = sum(r.hotelUse != PROJECT_PURCHASE for r in comparableSales)
        if otherCount:
            note += f" {otherCount} other commercial or zoning-compatible sale(s) are available separately."
    if records[0].hotelUse == GENERAL:
        note += " Commercial development land; hotel entitlement is unverified."
    return note


class LandMarket:
    """Compare similarly sized local sites, showing other evidence separately."""

    def __init__(self, dataDir):
        root = Path(dataDir)
        geographyFile = root / "Kentucky_land_geography.csv"
        if hasResearchCsv(geographyFile):
            self.geography = {r["county"]: r for r in readRows(geographyFile)}
        else:
            legacyIndex = root / "Kentucky_120_county_comparison.csv"
            self.geography = (
                {r["county"]: {"county": r["county"], "metro": ""} for r in readRows(legacyIndex)}
                if hasResearchCsv(legacyIndex)
                else {}
            )
        self.counties = tuple(sorted(self.geography))
        self._countyNames = {name.casefold(): name for name in self.counties}
        members = {}
        for name in self.counties:
            metro = self.geography[name]["metro"]
            if metro:
                members.setdefault(metro, []).append(name)
        self.metros = {key: tuple(names) for key, names in members.items()}
        self.neighbors = {c: set() for c in self.counties}
        neighborFile = root / "Kentucky_county_neighbors.csv"
        for edge in readRows(neighborFile) if hasResearchCsv(neighborFile) else ():
            a, b = edge["county"], edge["neighbor"]
            if a not in self.neighbors or b not in self.neighbors:
                raise ValueError(f"Unknown Kentucky county in neighbor list: {a}, {b}")
            if a != b:
                self.neighbors[a].add(b)
                self.neighbors[b].add(a)
        self._byCounty = {c: [] for c in self.counties}
        seen = set()
        pricesFile = root / "Kentucky_land_prices.csv"
        for row in readRows(pricesFile) if hasResearchCsv(pricesFile) else ():
            record = LandRecord(
                row["record_id"],
                row["county"],
                row["submarket"],
                row["address"],
                row["date"],
                row["kind"],
                optionalNumber(row["acres"]),
                float(row["price"]),
                row["zoning"],
                row["hotel_use"],
                row["source_url"],
                row["notes"],
                row.get("parcel", ""),
                row.get("zoning_source", ""),
                optionalNumber(row.get("latitude")),
                optionalNumber(row.get("longitude")),
            )
            if not record.recordId or not record.source or record.county not in self._byCounty:
                raise ValueError(f"Invalid land record identity, county or source: {record.recordId!r}")
            observationDate(record.date)
            if record.kind not in {"sale", "listing"} or not isfinite(record.price) or record.price <= 0:
                raise ValueError(f"Invalid land evidence or price: {record.recordId}.")
            if record.acres is not None and record.acres <= 0:
                raise ValueError(f"Invalid acreage: {record.recordId}.")
            key = (record.county, record.recordId)
            if key in seen:
                raise ValueError(f"Repeated land transaction or listing ID: {key}")
            seen.add(key)
            self._byCounty[record.county].append(record)

    @lru_cache(maxsize=2048)
    def directEstimate(self, county, acres, when, market="", lat=None, lon=None):
        try:
            earliest = when.replace(year=when.year - 10)
        except ValueError:
            earliest = when.replace(year=when.year - 10, day=28)
        local, references = [], []
        # Keep one current ask for a parcel when a listing has been re-reviewed.
        seenListings = set()
        for rec in sorted(self._byCounty[county], key=lambda row: observationDate(row.date), reverse=True):
            observed = observationDate(rec.date)
            if observed > when:
                continue
            if lat is not None and rec.latitude is not None and rec.longitude is not None:
                rec = replace(rec, distanceMiles=distanceMiles(lat, lon, rec.latitude, rec.longitude))
            isListing = rec.kind == "listing"
            listingKey = (rec.parcel or f"{rec.submarket}|{rec.address}").casefold().strip()
            current = not isListing or listingKey not in seenListings
            if isListing:
                seenListings.add(listingKey)
            fresh = observed >= (when - timedelta(days=90) if isListing else earliest)
            suitable = (
                (not isListing and rec.hotelUse == PROJECT_PURCHASE)
                or rec.hotelUse in {"zone permits hotels", "hotel site approved", GENERAL}
                or (isListing and rec.hotelUse == "marketed for hotel; approvals unverified")
            )
            sameArea = not market or rec.submarket.casefold() == market
            minAcres = acres if isListing else (acres / 2 if acres else None)
            sizeFits = acres and rec.acres and minAcres <= rec.acres <= 2 * acres
            (local if current and fresh and suitable and sameArea and sizeFits else references).append(rec)
        local.sort(
            key=lambda rec: (
                rec.distanceMiles if rec.distanceMiles is not None else float("inf"),
                -observationDate(rec.date).toordinal(),
                rec.recordId,
            )
        )
        basis, status = selectBasis(local)
        sold = [r for r in local if r.kind == "sale"]
        unit = amount = None
        if basis:
            unit = median(r.pricePerAcre for r in basis)
            if basis[0].kind == "listing":
                amount = median(r.price for r in basis)
            else:
                amount = acres * unit
        return LandEstimate(
            county,
            self.geography[county]["metro"],
            status,
            amount,
            unit,
            min((r.pricePerAcre for r in sold), default=None),
            max((r.pricePerAcre for r in sold), default=None),
            tuple(local),
            tuple(references),
            basis,
            describeBasis(basis, sold),
        )

    def adjacentAllowance(self, seeds, acres, when, shell):
        """Inspect successive border rings. Only direct observations can become donor records."""
        frontier = set(seeds)
        visited = set(frontier)
        steps = 0
        selectedKind = None
        donors = []
        donorSteps = {}
        excluded = 0
        while frontier:
            frontier = set().union(*(self.neighbors[name] for name in frontier)) - visited
            visited.update(frontier)
            steps += 1
            groups = {"sale": [], "listing": []}
            for name in sorted(frontier):
                local = self.directEstimate(name, acres, when)
                if local.basisRecords:
                    groups[local.basisRecords[0].kind].append(local)
            if selectedKind is None:
                if not any(groups.values()):
                    continue
                # At equal geographic distance prefer the basis covering more counties. Sales win ties.
                selectedKind = max(groups, key=lambda key: len(groups[key]))
            others = "listing" if selectedKind == "sale" else "sale"
            excluded += len(groups[others])
            for donor in groups[selectedKind]:
                donors.append(donor)
                donorSteps[donor.county] = steps
            if len(donors) >= 2 or steps >= 2:
                break
            # With just one direct neighbor, try its next ring for same-basis county observations.
        if not donors:
            return shell
        donors.sort(key=lambda d: d.county)
        basis = tuple(r for donor in donors for r in donor.basisRecords)
        names = tuple(d.county for d in donors)
        amount = fmean(d.amount for d in donors)
        source = "sale" if selectedKind == "sale" else "asking"
        furthest = max(donorSteps.values())
        if len(donors) == 1:
            note = f"Single surrounding-county {source} reference. Only one donor supplies this allowance. "
        else:
            note = f"Surrounding-county {source}-price average. Each donor county has equal weight. "
        if min(donorSteps.values()) < furthest:
            note += (
                "One direct neighbor qualified; additional same-basis donors are two county borders away. "
            )
        note += ", ".join(
            f"{d.county} (${d.amount:,.0f}, {len(d.basisRecords)} parcel(s), "
            f"{donorSteps[d.county]} border crossing(s))"
            for d in donors
        )
        note += f". Evidence dates {min(r.date for r in basis)} to {max(r.date for r in basis)}."
        if excluded:
            note += f" {excluded} same-area county/counties with the other price type were excluded."
        if any(r.hotelUse == GENERAL for r in basis):
            note += " Includes commercial development parcels with unconfirmed hotel use."
        return replace(
            shell,
            status=f"surrounding {source} average",
            amount=amount,
            pricePerAcre=amount / acres,
            basisRecords=basis,
            basisNote=note,
            donorCounties=names,
            borderSteps=furthest,
            donorEstimates=tuple(donors),
        )

    def estimate(
        self,
        county,
        acres,
        quote=None,
        asOf=None,
        submarket=None,
        latitude=None,
        longitude=None,
        selectedId=None,
    ):
        county = self._countyNames.get(str(county).strip().casefold())
        if not county:
            raise ValueError("Choose a Kentucky county.")
        acres, quote = optionalNumber(acres), optionalNumber(quote)
        if (acres is None and quote is None) or (acres is not None and acres <= 0):
            raise ValueError("Enter positive site acres or a known parcel price.")
        if quote is not None and quote < 0:
            raise ValueError("A parcel price cannot be negative.")
        lat, lon = optionalNumber(latitude), optionalNumber(longitude)
        if (lat is None) != (lon is None) or lat is not None and (abs(lat) > 90 or abs(lon) > 180):
            raise ValueError("Enter valid latitude and longitude together.")
        when = date.fromisoformat(asOf) if isinstance(asOf, str) else asOf or date.today()
        market = (submarket or "").strip().casefold()
        direct = self.directEstimate(county, acres, when, market, lat, lon)
        if quote is not None:
            return replace(
                direct,
                status="owner quote",
                amount=quote,
                pricePerAcre=quote / acres if acres else None,
                basisRecords=(),
                basisNote="Owner's quoted project-year parcel price.",
            )
        if selectedId:
            chosen = next((rec for rec in direct.records if rec.recordId == selectedId), None)
            if chosen is None:
                raise ValueError("The selected parcel is outside this scenario's comparable set.")
            sale = chosen.kind == "sale"
            status = "sale reference" if sale else "listing scenario"
            if chosen.hotelUse == GENERAL:
                status = "commercial sale reference" if sale else "commercial asking"
            return replace(
                direct,
                status=status,
                amount=chosen.pricePerAcre * acres if sale else chosen.price,
                pricePerAcre=chosen.pricePerAcre,
                basisRecords=(chosen,),
                basisNote=f"Selected {chosen.kind}: {chosen.address}, {chosen.date}. "
                + describeBasis((chosen,), ()),
            )
        if direct.basisRecords or market:
            return direct
        return self.adjacentAllowance((county,), acres, when, direct)

    def metroSummary(self, metro, acres, asOf=None):
        return {name: self.estimate(name, acres, asOf=asOf) for name in self.metros[metro]}

    def metroBenchmark(self, metro, acres, asOf=None, projectYear=None):
        """Pool direct member parcels once. Search outward from all KY members only if none qualify."""
        if metro not in self.metros:
            raise ValueError("Choose a Kentucky metropolitan area.")
        acres = optionalNumber(acres)
        if acres is None or acres <= 0:
            raise ValueError("Enter positive site acres for a metropolitan benchmark.")
        when = date.fromisoformat(asOf) if isinstance(asOf, str) else asOf or date.today()
        members = self.metros[metro]
        records = [r for c in members for r in self.directEstimate(c, acres, when).records]
        sales = [r for r in records if r.kind == "sale"]
        asks = [r.price for r in records if r.kind == "listing"]
        basis, status = selectBasis(records)
        units = [r.pricePerAcre for r in sales]
        unit = amount = None
        if basis:
            unit = median(r.pricePerAcre for r in basis)
            amount = median(r.price for r in basis) if basis[0].kind == "listing" else unit * acres
        summary = LandEstimate(
            metro,
            metro,
            status,
            amount,
            unit,
            min(units, default=None),
            max(units, default=None),
            tuple(records),
            (),
            basis,
            describeBasis(basis, sales),
        )
        if not basis:
            summary = self.adjacentAllowance(members, acres, when, summary)
        summary = replace(summary, metroMembers=members)
        forecast = None
        if projectYear is not None:
            from pricing.costForecast import forecastLand

            forecast = forecastLand(summary, acres, projectYear, when.year)
        return {
            "projectYear": projectYear,
            "projectedAmount": forecast.amount if forecast else None,
            "forecastMethod": forecast.method if forecast else None,
            "forecastNote": forecast.note if forecast else "",
            "saleCount": len(sales),
            "countyCount": len({r.county for r in sales}),
            "memberCount": len(members),
            "medianPerAcre": median(units) if len(units) >= 3 else None,
            "lowPerAcre": summary.lowPerAcre,
            "highPerAcre": summary.highPerAcre,
            "amount": summary.amount,
            "listingCount": len(asks),
            "askingLow": min(asks, default=None),
            "askingHigh": max(asks, default=None),
            "status": summary.status,
            "basisNote": summary.basisNote,
            "donorCounties": summary.donorCounties,
            "borderSteps": summary.borderSteps,
            "basisRecords": summary.basisRecords,
        }
