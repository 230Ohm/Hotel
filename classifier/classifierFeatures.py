"""Transaction labels and point-in-time property features for the Kentucky hotel classifier."""

import csv
from collections import Counter, defaultdict
from datetime import date, timedelta
from math import isfinite
from pathlib import Path
from statistics import median

from historyInfo.researchFiles import hasResearchCsv, openResearchCsv
from classifier.classifierCosts import COST_FEATURES, addCostEvidence
from classifier.classifierModel import HotelSample
from historyInfo.manualHotels import FACT, PROFILE, addManualFeatures
from pricing.hotelSaleHistory import salePeriodBounds
from pricing.hotelComparables import brandFormat, readBrandReviews


PUBLIC_NUMERIC = {
    **COST_FEATURES,
    "sqft": "Building floor area (sq ft)", "rooms": "Guest rooms", "hotelAge": "Years since opening",
    "buildCost": "Last reported completed project cost ($)", "buildBudget": "Last announced construction budget ($)",
    "priorSaleAmount": "Last publicly documented earlier sale price ($)", "yearsSincePriorSale": "Years since that earlier sale",
    "priorAppraisalAmount": "Last independently reported whole-hotel collateral appraisal ($)",
    "countyBuildCostPerSqft": "County median historical completed cost ($/sq ft)",
    "loanAmount": "Last disclosed loan principal ($)", "loanCommitment": "Last disclosed loan commitment ($)",
    "loanBalance": "Last disclosed outstanding balance ($)", "operatingIncome": "Last reported annual operating income ($)",
    "netIncome": "Last reported annual net income ($)", "priorBankruptcyFiling": "Documented past owner filing (1 = yes)",
    "hotelAdr": "Hotel annual average daily rate ($)", "hotelOccupancy": "Hotel annual occupancy (%)",
    "hotelMonthlyAdr": "Hotel monthly average daily rate ($)", "hotelMonthlyOccupancy": "Hotel monthly occupancy (%)",
}
FINANCE_KEYS = {"loan_amount": "loanAmount", "loan_commitment": "loanCommitment", "loan_balance": "loanBalance",
                "operating_income": "operatingIncome", "net_income": "netIncome", "bankruptcy_filing": "priorBankruptcyFiling"}


def csvRows(directory, name):
    path = Path(directory) / name
    if not hasResearchCsv(path):
        return []
    with openResearchCsv(path) as stream:
        return list(csv.DictReader(stream))


def periodBounds(period):
    if not period or "announcement" in period:
        return None
    return salePeriodBounds(period)


def positiveNumber(value):
    if value is None or value == "":
        return None
    number = float(value)
    return number if isfinite(number) and number > 0 else None


def checkedOverride(key, value):
    if key not in PUBLIC_NUMERIC:
        raise ValueError(f"Unrecognized classifier input: {key}")
    value = float(value)
    if not isfinite(value):
        raise ValueError(f"{key} must be finite.")
    if key.endswith("Occupancy") and not 0 <= value <= 100:
        raise ValueError(f"{key} must be a percentage from 0 to 100.")
    if key in {"sqft", "rooms"} and (value < 1 or not value.is_integer()):
        raise ValueError(f"{key} must be a positive whole number.")
    if key == "priorBankruptcyFiling" and value not in {0, 1}:
        raise ValueError("Enter 1 for a documented prior filing or 0 for a verified negative.")
    if key not in {"netIncome", "operatingIncome"} and value < 0:
        raise ValueError(f"{key} must be nonnegative.")
    return value


class HotelFeatureStore:
    def __init__(self, salesDb, evidenceDb, directory):
        self.countyFips = dict(salesDb.execute("SELECT name,fips FROM counties"))
        self.counties = set(self.countyFips)
        self.sites = {r["site_id"]: dict(r) for r in salesDb.execute("""
            SELECT s.site_id,s.name,s.street,s.city,c.name AS county
            FROM sites s JOIN counties c ON c.fips=s.fips""")}
        self.exclusions = Counter()
        self.observations = defaultdict(list)
        self.opened = defaultdict(set)
        self.countyCosts = defaultdict(list)
        self.brandReviews = readBrandReviews(directory)
        self.readDate = date.today()
        self.manualProfiles = {r["siteId"]: dict(r) for r in salesDb.execute(PROFILE)}
        for siteId, profile in self.manualProfiles.items():
            for key in ("name", "street", "city"):
                if profile[key]:
                    self.sites[siteId][key] = profile[key]
        self.manualSales = {"local-fact-sale-" + str(r["observationId"]): dict(r)
                            for r in salesDb.execute(FACT + " WHERE kind='sale' AND scope='hotel'")}
        self.listedRooms = {}
        for row in csvRows(directory, "Kentucky_hotel_directory.csv"):
            site = self.sites.get(row["site_id"])
            rooms = (row.get("listed_rooms") or "").strip()
            if (site and row.get("county") == site["county"] and not row.get("identity_review")
                    and rooms.isascii() and rooms.isdigit() and int(rooms) > 0):
                self.listedRooms[row["site_id"]] = int(rooms)
        self.releaseDates = {}
        for rows in (csvRows(Path(__file__).resolve().parent.parent, "classifierSourceDates.csv"),
                     csvRows(directory, "Kentucky_classifier_source_dates.csv")):
            for row in rows:
                self.releaseDates[row["source"]] = date.fromisoformat(row["available_by"])
        self.sales = self.readSales(salesDb, directory)
        for sale in self.sales:
            review = self.brandReviews.get(sale["eventId"])
            if review and review["sqft"] and review["areaSource"]:
                # This is the sale-period size reported in a subsequently published comparison.
                self.observations[sale["id"]].append((sale["last"],review["availableBy"],"sqft",float(review["sqft"])))
        for r in salesDb.execute("""SELECT site_id, period, appraisal, source FROM events
                WHERE kind='Appraisal' AND price_basis='Whole-hotel collateral appraisal' AND appraisal>0"""):
            period = r["period"].removesuffix(" appraisal in SEC filing")
            if r["site_id"] in self.sites and self.releaseDates.get(r["source"]):
                self.record(r["site_id"], "priorAppraisalAmount", r["appraisal"], period, r["source"])
        if evidenceDb is not None:
            self.readPropertyEvidence(evidenceDb, directory)
        addCostEvidence(self, directory)
        addManualFeatures(self, salesDb, evidenceDb)

    def readSales(self, db, directory):
        """Use reported, dated single-property consideration and separately reviewed standalone closings."""
        details = {r["eventId"]: r for r in csvRows(directory, "Kentucky_sale_financials.csv")}
        base = {r["event_id"]: r for r in csvRows(directory, "Kentucky_property_values.csv")}
        profiles = {(r["address"].casefold(), r["sale_date"]): r for r in csvRows(directory, "Fayette_hotel_sales.csv")}
        candidates = {r["event_id"]: dict(r) for r in db.execute("""
            SELECT e.event_id,e.site_id,c.name AS county,e.street,e.period,e.kind,e.price,e.sqft,e.rooms,e.source,e.note,e.price_basis
            FROM events e JOIN counties c ON c.fips=e.fips WHERE e.kind='Reported sale'""")}
        for eventId, review in details.items():
            if eventId not in candidates and review.get("price") and review.get("source"):
                candidates[eventId] = dict(site_id=review["siteId"], county=review["county"], period=review["period"],
                                           price=review["price"], rooms=review.get("rooms"), sqft=None, street="",
                                           source=review["source"], note=review.get("note", ""))
        selected = []
        for eventId, row in candidates.items():
            review, raw = details.get(eventId, {}), base.get(eventId, {})
            siteId = row["site_id"]
            county = row["county"]
            price = positiveNumber(row["price"])
            if siteId not in self.sites or county != self.sites[siteId]["county"] or not price or not row["source"]:
                self.exclusions["Unmatched property, price or source"] += 1
                continue
            brandReview = self.brandReviews.get(eventId, {})
            if brandReview and (brandReview["siteId"] != siteId or brandReview["county"] != county):
                raise ValueError(f"Conflicting property in historical brand evidence for {eventId}")
            if brandReview.get("comparisonUse") in {"mixed assets", "distressed", "portfolio", "redevelopment"}:
                self.exclusions["Mixed assets, portfolio, distressed or redevelopment sale"] += 1
                continue
            if raw.get("transaction_group_id") or review.get("standalone", "").lower() == "false":
                self.exclusions["Grouped or unconfirmed standalone price"] += 1
                continue
            if ("shareholder in the buyer" in row["note"].lower() or "closed hotel" in row["note"].lower()
                    or "former hotel." in row["note"].lower() or "plus commercial space and parking" in review.get("scope", "").lower()
                    or "historic castle estate" in review.get("scope", "").lower()
                    or review.get("category") in {"redevelopment_candidate", "closed_redevelopment"}):
                self.exclusions["Related-party, redevelopment or mixed-asset sale"] += 1
                continue
            if review.get("siteId") and review["siteId"] != siteId:
                raise ValueError(f"Conflicting property identification for {eventId}")
            period = review.get("period") or row["period"]
            bounds = periodBounds(period)
            if bounds is None:
                self.exclusions["Closing period unverified"] += 1
                continue
            profile = profiles.get((row["street"].casefold(), period), {}) if county == "Fayette" else {}
            opened = review.get("openingPeriod") or profile.get("opened_year")
            rooms = positiveNumber(review.get("rooms") or row["rooms"] or profile.get("rooms_sale_period"))
            releaseBounds = [d for d in (self.releaseDates.get(row["source"]), brandReview.get("availableBy")) if d]
            released = min(releaseBounds) if releaseBounds else None
            manual = self.manualSales.get(eventId)
            if manual:
                released = date.fromisoformat(manual["availableBy"])
                # A disclosure with the closing price cannot supply earlier sale-date measurements.
                rooms = None
                row["sqft"] = None
            # A recorded county transaction is treated as observable at closing when the archival release
            # is undated. This assumption is only for training labels, never for earlier-price inputs.
            recorded = "county" in row.get("price_basis", "").casefold()
            available = max(bounds[1], released or (bounds[1] if recorded else self.readDate))
            selected.append(dict(id=siteId, county=county, first=bounds[0], last=bounds[1], price=price,
                                 sqft=positiveNumber(row["sqft"]), rooms=rooms,
                                 eventId=eventId, released=released, available=available,
                                 opened=int(opened[:4]) if opened and opened[:4].isdigit() else None,
                                 district=profile.get("district") or None))
        # Reconcile records reported at different precision. Conflicting amounts or attributes stay unresolved.
        keep = []
        bySite = defaultdict(list)
        for sale in selected:
            bySite[sale["id"]].append(sale)
        for siteSales in bySite.values():
            groups = []
            for sale in sorted(siteSales, key=lambda s: (s["first"], s["last"])):
                if groups and sale["first"] <= max(r["last"] for r in groups[-1]):
                    groups[-1].append(sale)
                else:
                    groups.append([sale])
            for group in groups:
                if len({r["price"] for r in group}) != 1:
                    self.exclusions["Conflicting prices for overlapping site dates"] += len(group)
                    continue
                result = min(group, key=lambda s: s["last"] - s["first"]).copy()
                result["available"] = min(s["available"] for s in group)
                documented = [s["released"] for s in group if s["released"]]
                availablePrice = min(documented, default=self.readDate)
                self.observations[result["id"]].append((result["last"], availablePrice, "priorSaleAmount", result["price"]))
                for key in ("rooms", "sqft", "district", "opened"):
                    vals = {r[key] for r in group if r[key] is not None}
                    result[key] = next(iter(vals)) if len(vals) == 1 else None
                    if key == "opened" and result[key] is not None:
                        self.opened[result["id"]].add((result[key], result["last"]))
                    elif result[key] is not None:
                        self.observations[result["id"]].append((result["last"], result["last"], key, result[key]))
                keep.append(result)
                self.exclusions["Duplicate site transaction"] += len(group) - 1
        return sorted(keep, key=lambda s: (s["last"], s["id"]))

    def record(self, owner, key, value, period, source):
        """Both the observation period and the conservative publication bound must precede valuation."""
        if value in (None, "") or not source:
            return
        bounds = periodBounds(period)
        if bounds:
            self.observations[owner].append((bounds[1], self.releaseDates.get(source, self.readDate), key, float(value)))

    def readPropertyEvidence(self, db, directory):
        byName = defaultdict(set)
        for county, hotel, siteId in db.execute("""
              SELECT county,hotel,site_id FROM property_sites UNION SELECT county,hotel,site_id FROM project_register
              UNION SELECT county,hotel,site_id FROM sale_snapshot"""):
            if siteId in self.sites and self.sites[siteId]["county"] == county:
                byName[county, hotel.casefold()].add(siteId)
        projectSites, grouped = {}, set()
        for r in csvRows(directory, "Kentucky_hotel_new_builds.csv"):
            siteId = r["site_id"]
            if siteId not in self.sites or self.sites[siteId]["county"] != r["county"]:
                continue
            if (" / " in r["hotel_name"] or any(text in r.get("source_note", "").casefold()
                    for text in ("two hotel buildings", "dual-brand", "two brands"))):
                grouped.add(r["build_id"])
                continue
            projectSites[r["build_id"]] = siteId
            period = r["opening_period"] or r["documented_build_year"]
            bounds = periodBounds(period)
            if bounds:
                self.opened[siteId].add((bounds[0].year, bounds[1]))
                # Use completed building attributes. Post-opening directory room counts are a different source.
                for key, column in (("rooms", "rooms"), ("sqft", "documented_area_sqft")):
                    self.record(siteId, key, positiveNumber(r[column]), period, r["opening_or_build_source_url"])
        for r in db.execute("SELECT * FROM financial_events"):
            sites = byName[r["county"], r["hotel"].casefold()]
            if len(sites) == 1:
                byName[r["county"], "market/" + r["market_id"]].update(sites)
        for r in db.execute("SELECT * FROM construction"):
            if r["project_id"].startswith("local-fact-build-"):
                continue  # Loaded from the manual fact with its own publication date.
            sites = byName[r["county"], r["hotel"].casefold()].copy()
            if r["project_id"] in projectSites:
                sites.add(projectSites[r["project_id"]])
            if (len(sites) == 1 and r["project_id"] not in grouped and r["cost_high_usd"] is None
                    and r["cost_kind"] in {"reported_cost", "budget"} and "lease space" not in r["area_scope"].lower()):
                key = "buildCost" if r["cost_kind"] == "reported_cost" else "buildBudget"
                self.record(next(iter(sites)), key, r["cost_usd"], r["period"], r["cost_source"])
                if r["benchmark"] and r["cost_kind"] == "reported_cost" and r["sqft"]:
                    self.record(next(iter(sites)), "sqft", r["sqft"], r["period"], r["area_source"])
            if r["benchmark"] and r["sqft"] and r["cost_kind"] == "reported_cost" and r["cost_high_usd"] is None:
                end = periodBounds(r["period"])[1]
                known = max(self.releaseDates.get(r["area_source"], self.readDate),
                            self.releaseDates.get(r["cost_source"], self.readDate))
                self.countyCosts[r["county"]].append((end, known, r["cost_usd"] / r["sqft"], tuple(sites)))
        for r in db.execute("SELECT * FROM financial_events"):
            sites = byName[r["county"], r["hotel"].casefold()]
            key = FINANCE_KEYS.get(r["metric"])
            if key and len(sites) == 1:
                filing = key == "priorBankruptcyFiling"
                if key in {"operatingIncome", "netIncome"}:
                    first, last = periodBounds(r["event_date"]), periodBounds(r["period_end"])
                    if not first or not last or (last[1] - first[0]).days not in {364, 365}:
                        continue
                self.record(next(iter(sites)), key, 1 if filing else r["value"], r["period_end"] or r["event_date"], r["source"])
        rows = db.execute("""SELECT county,hotel,year AS period,source,adr AS rate,occupancy AS occ,
                    market_id,'hotel' AS prefix FROM annual_subject WHERE report_type='owner'
                UNION ALL SELECT county,hotel,period,source,adr_usd,occupancy_pct,market_id,'hotelMonthly'
                    FROM monthly_performance WHERE scope='subject' AND report_type='owner'""")
        for row in rows:
            sites = byName[row["county"], row["hotel"].casefold()] | byName[row["county"], "market/" + row["market_id"]]
            if len(sites) == 1:
                metrics = {row["prefix"] + k: float(v) for k, v in (("Adr", row["rate"]), ("Occupancy", row["occ"])) if v is not None}
                bounds = periodBounds(str(row["period"]))
                if metrics and bounds and row["source"]:
                    known = self.releaseDates.get(row["source"], self.readDate)
                    self.observations[next(iter(sites))].append((bounds[1], known, row["prefix"], metrics))

    def featuresFor(self, county, asOf, siteId=None, *, sqft=None, rooms=None, openedYear=None, overrides=None, city=None, brand=None, excludeCostSite=None):
        if county not in self.counties or (siteId and self.sites.get(siteId, {}).get("county") != county):
            raise ValueError("Select a Kentucky county and a property from that county.")
        result = {"county": county, "valuationYear": asOf.year}
        if brand:
            name, service, stay = brandFormat(brand)
            result["brand"] = name
            if service:
                result["serviceLevel"] = service
            if stay:
                result["stayType"] = stay
        if siteId:
            city = self.sites[siteId]["city"] or None
            if openedYear is None:
                prior = {year for year, dated in self.opened[siteId] if dated < asOf}
                if len(prior) == 1:
                    openedYear = next(iter(prior))
        if city:
            result["city"] = city.strip().casefold()
        if openedYear is not None:
            if not 1 <= openedYear <= asOf.year:
                raise ValueError("Opening year must be at or before valuation.")
            result["hotelAge"] = asOf.year - openedYear
        eligible = list(self.observations.get(siteId, ()))
        # Latest unambiguous observation per metric or reported pair. Ties with different values are suppressed.
        latest = {}
        for end, release, key, value in eligible:
            if end >= asOf or not self.availableBefore(release, asOf):
                continue
            ageDays = (asOf - end).days
            if ((key == "hotelMonthly" and ageDays > 366)
                    or (key in {"hotel", "operatingIncome", "netIncome"} and ageDays > 1096)
                    or (key in {"rooms", "sqft"} and ageDays > 3653)):
                continue
            stamp, previous = latest.get(key, (date.min, None))
            if end > stamp:
                latest[key] = end, value
            elif end == stamp and previous != value:
                latest[key] = end, None
        for key, (end, value) in latest.items():
            if isinstance(value, dict):
                result.update(value)
            elif value is not None:
                result[key] = value
                if key == "priorSaleAmount":
                    result["yearsSincePriorSale"] = (asOf - end).days / 365.2425
        costs = [unit for end, known, unit, sites in self.countyCosts.get(county, ())
                 if excludeCostSite not in sites and end < asOf and self.availableBefore(known, asOf)
                 and asOf - end <= timedelta(days=3653)]
        if costs:
            result["countyBuildCostPerSqft"] = median(costs)
        # The directory describes today's inventory. Historical folds use dated observations.
        if asOf >= self.readDate and siteId in self.listedRooms:
            result.setdefault("rooms", self.listedRooms[siteId])
        profile = getattr(self, "manualProfiles", {}).get(siteId)
        if profile and self.availableBefore(date.fromisoformat(profile["factsDate"]), asOf):
            for key in ("rooms", "sqft"):
                if profile[key]:
                    result[key] = profile[key]
        inputs = dict(overrides or {})
        for key, value in (("sqft", sqft), ("rooms", rooms)):
            if value is not None:
                inputs[key] = value
        for key, value in inputs.items():
            if value is not None:
                result[key] = checkedOverride(key, value)
        return result

    def availableBefore(self, published, asOf):
        return published < asOf or published == asOf == self.readDate

    def trainingSamples(self, before=None):
        before = before or date.today()
        samples = []
        for sale in self.sales:
            if sale["last"] >= before or not self.availableBefore(sale["available"], before):
                continue
            features = self.featuresFor(sale["county"], sale["first"], sale["id"], sqft=sale["sqft"],
                                        rooms=sale["rooms"], openedYear=sale["opened"])
            review = self.brandReviews.get(sale["eventId"])
            # A later sale memorandum establishes the flag at closing for peer research.
            # Only an independently dated pre-sale source can establish a model input.
            if review and review["brandKnownBy"] and review["brandKnownBy"] < sale["first"]:
                for key in ("brand", "serviceLevel", "stayType"):
                    if review[key]:
                        features[key] = review[key]
            if sale["district"]:
                features["district"] = sale["district"]
            samples.append(HotelSample(sale["id"], sale["county"], sale["first"].year, sale["price"], features,
                                       availableOn=sale["available"]))
        return samples
