"""Interactive whole-hotel sale-price classification and out-of-time model comparison."""

from collections import Counter
from datetime import date
from math import isfinite

from classifier.classifierFeatures import HotelFeatureStore, PUBLIC_NUMERIC
from classifier.classifierModel import evaluateClassifier, evaluateRecentYears, fitClassifier
import storage


def chooseCounty(db):
    choices = {}
    for row in storage.counties(db):
        choices[row["name"].casefold()] = choices[row["fips"]] = row
    choices["louisville"] = choices.get("jefferson")
    choices["lexington"] = choices.get("fayette")
    while True:
        term = input("Kentucky county or FIPS (Enter to return): ").strip().casefold().removesuffix(" county")
        if not term:
            return None
        if choices.get(term) is not None:
            return choices[term]
        print("Enter a Kentucky county name or five-digit FIPS. Louisville is in Jefferson County.")


def chooseHotel(db, county):
    while True:
        term = input("Existing hotel name or street (Enter for a hypothetical hotel): ").strip()
        if not term:
            return None, "Hypothetical hotel"
        matches = storage.findSites(db, county["fips"], term)
        if not matches or len(matches) > 25:
            print(f"{len(matches)} directory matches. Try a different name or street.")
            continue
        for n, row in enumerate(matches, 1):
            print(f"  {n}. {row['name']} | {row['street']} | {row['city']}")
        choice = input("Choose hotel number (Enter to search again): ").strip()
        if choice.isascii() and choice.isdigit() and len(choice) <= 2 and 1 <= int(choice) <= len(matches):
            row = matches[int(choice) - 1]
            return row["site_id"], row["name"]


def askAsOf():
    while True:
        raw = input("Valuation date YYYY-MM-DD (Enter for today): ").strip()
        if not raw:
            return date.today()
        try:
            chosen = date.fromisoformat(raw)
            if chosen.isoformat() == raw:
                return chosen
        except ValueError:
            pass
        print("Enter a calendar date in YYYY-MM-DD format.")


def askNumber(label, *, positive=False, whole=False, maximum=None, allowNegative=False):
    while True:
        raw = input(label).strip()
        if not raw:
            return None
        try:
            number = float(raw.removeprefix("$").replace(",", ""))
            if (isfinite(number) and (allowNegative or number >= 0) and (not positive or number > 0)
                    and (not whole or number.is_integer()) and (maximum is None or number <= maximum)):
                return int(number) if whole else number
        except ValueError:
            pass
        print("Enter a value in the range shown, or press Enter to leave it blank.")


def optionalHotelFacts(retained):
    keys = [key for key in PUBLIC_NUMERIC if key in retained and key not in {"sqft", "rooms", "valuationYear"}]
    if not keys:
        return {}
    if input("Add another known property or local market figure? [y/N]: ").strip().casefold() not in {"y", "yes"}:
        return {}
    overrides = {}
    for n, key in enumerate(keys, 1):
        print(f"  {n}. {PUBLIC_NUMERIC[key]}")
    while True:
        choice = input("Figure number (Enter when finished): ").strip()
        if not choice:
            return overrides
        if not choice.isascii() or not choice.isdigit() or len(choice) > len(str(len(keys))) or not 1 <= int(choice) <= len(keys):
            print(f"Choose 1 through {len(keys)}.")
            continue
        key = keys[int(choice) - 1]
        if key == "priorBankruptcyFiling":
            print("Use 1 for a documented prior filing. Leave unknown history blank.")
            value = askNumber(f"{PUBLIC_NUMERIC[key]}: ", whole=True, positive=True, maximum=1)
        else:
            percent = "occupancy" in key.casefold()
            unit = " (0–100%)" if percent else ""
            value = askNumber(f"{PUBLIC_NUMERIC[key]}{unit}: ", maximum=100 if percent else None,
                              allowNegative=key in {"netIncome", "operatingIncome"})
        if value is not None:
            overrides[key] = value


def featureLabel(key):
    return PUBLIC_NUMERIC.get(key, {"county": "County", "city": "City", "valuationYear": "Valuation year",
                                    "district": "Local district"}.get(key, key))


def showCoverage(samples, model):
    counts = Counter(sample.county for sample in samples)
    print(f"Training coverage: {len(samples)} eligible sales at {len({s.siteId for s in samples})} hotels "
          f"in {len(counts)} counties, {min(s.year for s in samples)}–{max(s.year for s in samples)}.")
    keys = set(PUBLIC_NUMERIC).union(*(s.features for s in samples))
    print("Sales with a recorded value per predictor (count / eligible sales):")
    unobserved = []
    for key in sorted(keys, key=featureLabel):
        count = sum(s.features.get(key) is not None for s in samples)
        if count == 0:
            unobserved.append(featureLabel(key))
            continue
        status = "used" if key in model.featureKeys else "insufficient variation or coverage"
        print(f"  {featureLabel(key)}: {count}/{len(samples)} | {status}")
    if unobserved:
        print("No matched pre-sale observations for: " + ", ".join(unobserved) + ".")


def priceBands(cutoffs):
    low, high = (f"${n:,.0f}" if float(n).is_integer() else f"${n:,.2f}" for n in cutoffs)
    return {"Lower": f"at or below {low}", "Middle": f"above {low} through {high}", "Upper": f"above {high}"}


def classifyHotel(db, store):
    countyRow = chooseCounty(db)
    if countyRow is None:
        return
    county = countyRow["name"]
    siteId, name = chooseHotel(db, countyRow)
    city = None if siteId else input("City within this county (Enter if unknown): ").strip() or None
    asOf = askAsOf()
    samples = [s for s in store.trainingSamples(before=asOf) if siteId is None or s.siteId != siteId]
    model = fitClassifier(samples)
    existing = store.featuresFor(county, asOf, siteId, city=city)
    for key in ("sqft", "rooms"):
        if key in existing:
            print(f"  Recorded {featureLabel(key)}: {existing[key]:,}")
    sqft = askNumber("Floor area in sq ft (Enter to use recorded value or leave unknown): ", positive=True, whole=True)
    rooms = askNumber("Number of rooms (Enter to use recorded value or leave unknown): ", positive=True, whole=True)
    overrides = optionalHotelFacts(model.featureKeys)
    features = store.featuresFor(county, asOf, siteId, sqft=sqft, rooms=rooms, overrides=overrides, city=city)
    result = model.predict(features)
    bands = priceBands(model.cutoffs)
    print(f"\n{name} | {county} County | {asOf}")
    print(f"Predicted whole-hotel sale-price tier: {result.tier} ({bands[result.tier]}).")
    print("Estimated probabilities and historical sale-price bands (nominal USD):")
    for tier, band in bands.items():
        print(f"  {tier:<6} {result.probabilities[tier]:6.1%}   {band}")
    print("The selected tier minimizes expected distance across the three ordered tiers.")
    used = set(result.usedFeatures)
    for title, keys in (("Known inputs represented in training", used),
                        ("Available for this hotel but unsupported in this fit", set(features) - used)):
        if keys:
            print(title + ":")
        for key in sorted(keys, key=featureLabel):
            value = features[key]
            text = f"{value:,.2f}".rstrip("0").rstrip(".") if isinstance(value, float) else str(value)
            print(f"  {featureLabel(key)}: {text}")
    localCount = sum(s.county == county for s in samples)
    print(f"Model fitted on {len(samples)} earlier Kentucky sales. {localCount} in {county} County.")
    if not localCount:
        print("This county has no labeled sales in this fit. The estimate relies on patterns learned elsewhere in Kentucky.")
    locationAndYear = {"valuationYear", "county", "city", "district", "countyBuildCostPerSqft"}
    if not any(key not in locationAndYear and not key.startswith("market") for key in used):
        print("Few hotel-specific inputs support this tier. Check the training coverage under D.")


def evaluateHotelClassifier(store):
    samples = store.trainingSamples()
    year = askNumber("Holdout calendar year (Enter to test the last five complete years): ",
                     positive=True, whole=True, maximum=9999)
    if year is None:
        report = evaluateRecentYears(samples, endYear=date.today().year - 1)
        print(f"\n{report.testCount} held-out sales across " + ", ".join(str(y) for y in report.years) + ".")
        for fold in report.folds:
            print(f"  {fold.year}: {fold.trainCount} earlier sales used to train, {fold.testCount} held out.")
    else:
        report = evaluateClassifier(samples, holdoutYear=year)
        print(f"\n{report.year} holdout | {report.trainCount} earlier training sales | {report.testCount} test sales "
              f"({report.knownAreaTestCount} with recorded area).")
        print("Training price bands: " + " | ".join(f"{tier} {band}" for tier, band in priceBands(report.cutoffs).items()))
        print("Held-out sales by actual tier: " + ", ".join(f"{tier} {report.support.get(tier, 0)}" for tier in priceBands(report.cutoffs)))
    print(f"{'Model':<25}{'Correct tier':>13}{'Mean tiers off':>16}")
    for label, metrics in (("Whole-hotel classifier", report.full), ("Floor area only", report.areaOnly), ("Most common tier", report.majority)):
        print(f"{label:<25}{metrics.accuracy:>12.1%}{metrics.meanTierError:>16.2f}")
    print("Each year uses earlier sales from other hotels for training. All three models use the same test sales.")
    print("A two-tier miss counts twice in mean tiers off.")


def openHotelClassifier(db, evidence, directory):
    action = input("Whole-hotel price classifier: [Enter] classify, T test on past sales, D data coverage, Q back: ").strip().casefold()
    if action == "q":
        return
    store = HotelFeatureStore(db, evidence, directory)
    if action in {"", "c"}:
        classifyHotel(db, store)
    elif action == "t":
        evaluateHotelClassifier(store)
    elif action == "d":
        samples = store.trainingSamples()
        showCoverage(samples, fitClassifier(samples))
        for reason, count in store.exclusions.items():
            print(f"  Excluded: {reason} ({count})")
    else:
        print("Choose Enter, T, D or Q.")
