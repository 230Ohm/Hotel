"""County property-tax planning estimates. Rates are cents per $100 of assessed value."""

from collections import defaultdict
from functools import lru_cache
from math import isfinite
from pathlib import Path
from statistics import fmean

from historyInfo.researchFiles import researchVersion
from pricing.localCosts import TAX_SOURCE, loadTaxBook, validateBuildInputs


STATE_RATE_SOURCE = "https://revenue.ky.gov/Property/Documents/2026%20Interest%20Tax%20Rate%20Table.pdf"
STATE_RATES_2026 = (10.30, 45.00)
# Rounded equipment share of the app's illustrative $14m budget ($850k of FF&E).
# This is a planning assumption. It is not a Kentucky assessment rule.
PLANNING_EQUIPMENT_SHARE = 0.06


def dollarValue(inputs, key):
    value = inputs.get(key)
    if value in ("", None):
        return None
    try:
        amount = float(str(value).replace(",", ""))
    except (ValueError, TypeError):
        raise ValueError(f"Invalid tax estimate input for {key}.") from None
    if not isfinite(amount) or amount < 0:
        raise ValueError(f"Tax estimate input {key} must be a finite nonnegative amount.")
    return amount


def assessmentValues(inputs):
    """Use the user's assessed values first, then a clearly disclosed project-cost allocation."""
    validateBuildInputs(inputs)
    real = dollarValue(inputs, "realAssessment")
    tangible = dollarValue(inputs, "tangibleAssessment")
    notes = []
    if real is not None:
        notes.append("Owner-entered real estate assessment.")
    if tangible is not None:
        notes.append("Owner-entered tangible assessment.")
    if real is not None and tangible is not None:
        return real, tangible, " ".join(notes)

    land = dollarValue(inputs, "landPrice")
    hard = dollarValue(inputs, "hardCost")
    building = dollarValue(inputs, "buildingBasis")
    equipment = dollarValue(inputs, "ffeBasis")
    if equipment is None:
        equipment = dollarValue(inputs, "ffe")
    total = dollarValue(inputs, "allInBudget")
    if (
        real is None
        and land is not None
        and (building is not None or (hard is not None and total is None))
    ):
        if building is not None:
            real = land + building
            notes.append("Real estate uses site price plus building basis.")
        else:
            real = land + hard + (dollarValue(inputs, "siteWork") or 0)
            notes.append("Real estate uses site price, hard costs and site work.")

    if tangible is None:
        if equipment is not None:
            tangible = equipment
            notes.append("Tangible value uses the equipment cost or basis entered.")
        elif total is not None:
            tangible = total * PLANNING_EQUIPMENT_SHARE
            notes.append(
                "Equipment is assumed at 6% of the total, using the app's example budget allocation."
            )
        elif real is not None and real > 0:
            tangible = real * PLANNING_EQUIPMENT_SHARE / (1 - PLANNING_EQUIPMENT_SHARE)
            notes.append("Equipment assumes a 6% share of combined real estate and equipment value.")
    if real is None and total is not None and tangible is not None:
        # An assessment can exceed the construction budget. A residual allocation needs a nonnegative value.
        if tangible <= total:
            real = total - tangible
            notes.append(
                "Real estate uses the all-in budget less equipment. Business value and non-property costs may be included."
            )
    notes.append("Cost allocations approximate assessments; a parcel tax bill can replace this estimate.")
    return real, tangible, " ".join(notes)


@lru_cache(maxsize=4)
def countyBooks(path, modified):
    grouped = defaultdict(lambda: defaultdict(list))
    for row in loadTaxBook(path, modified):
        if row["kind"] in {"state", "county", "school"}:
            grouped[row["county"].strip().casefold()][row["year"]].append(row)
    books = {}
    for county, byYear in grouped.items():
        history = {}
        for year, rows in byYear.items():
            state = [r for r in rows if r["kind"] == "state"]
            total = [r for r in rows if r["kind"] == "county"]
            schools = [r for r in rows if r["kind"] == "school"]
            countySchool = [r for r in schools if r["name"].strip().casefold() == f"general {county} county"]
            if not countySchool and len(schools) == 1:
                countySchool = schools
            if len(state) != 1 or len(total) != 1 or len(countySchool) != 1:
                continue
            localRates = tuple(total[0][key] + countySchool[0][key] for key in ("realRate", "tangibleRate"))
            stateRates = tuple(state[0][key] for key in ("realRate", "tangibleRate"))
            if any(not isfinite(rate) or rate < 0 for rate in (*localRates, *stateRates)):
                continue
            history[year] = dict(
                local=localRates,
                state=stateRates,
                school=countySchool[0]["name"],
                multipleSchools=len(schools) > 1,
                source=total[0]["source"],
            )
        books[county] = history
    return books


def regressionRates(history, years, target):
    """Apply the OLS annual trend to the last published rate, preserving the known starting level."""
    meanYear = fmean(years)
    variance = sum((yr - meanYear) ** 2 for yr in years)
    rates = []
    for index in (0, 1):
        slope = sum((yr - meanYear) * history[yr]["local"][index] for yr in years) / variance
        rates.append(history[years[-1]]["local"][index] + slope * (target - years[-1]))
    return tuple(rates)


def chooseLocalRates(history, years, target):
    latest = years[-1]
    if target == latest:
        return history[latest]["local"], "published rates", f"Published {latest} county and school rates."
    if len(years) >= 6 and target - latest <= years[-1] - years[0]:
        # Validate the rate trend on two genuine one-year-ahead predictions.
        trendError = flatError = 0
        for index in (len(years) - 2, len(years) - 1):
            prior = years[:index]
            nextYear = years[index]
            actual = history[nextYear]["local"]
            fit = regressionRates(history, prior, nextYear)
            trendError += sum(abs(a - b) for a, b in zip(actual, fit))
            flatError += sum(abs(a - b) for a, b in zip(actual, history[prior[-1]]["local"]))
        rates = regressionRates(history, years, target)
        if trendError < flatError and min(rates) >= 0:
            return (
                rates,
                "local regression",
                (
                    f"{target} county and school rates use the {years[0]}–{latest} local linear trend "
                    f"({len(years)} annual books). The trend beat flat rates in two historical forecast checks."
                ),
            )
        reason = "The trend did not improve on the flat-rate baseline or implied a negative rate."
    else:
        reason = "The history is too short for this forecast horizon."
    return (
        history[latest]["local"],
        "latest local rates",
        f"Uses {latest} county and school rates for {target}. {reason}",
    )


def estimateCountyTax(dataDir, county, year, inputs):
    """Return full-year planning tax on the completed property. An explicit bill always wins."""
    result = dict(
        amount=None,
        note="",
        realAssessment=None,
        tangibleAssessment=None,
        realRate=None,
        tangibleRate=None,
        years=(),
        source=TAX_SOURCE,
        stateSource="",
        method="unavailable",
    )
    validateBuildInputs(inputs)
    bill = dollarValue(inputs, "propertyTax")
    if bill is not None:
        result.update(
            amount=bill, method="owner amount", note="Annual property tax supplied for this parcel."
        )
        return result
    try:
        numericYear = float(year)
    except (TypeError, ValueError):
        raise ValueError("Enter a whole project year.") from None
    if isinstance(year, bool) or not 1 <= numericYear <= 9999 or not numericYear.is_integer():
        raise ValueError("Enter a whole project year.")
    target = int(numericYear)
    path = Path(dataDir) / "Kentucky_property_tax_rates.csv"
    version = researchVersion(path)
    history = (
        countyBooks(path, version).get(str(county).strip().casefold(), {})
        if version is not None
        else {}
    )
    years = sorted(yr for yr in history if yr <= target)[-8:]
    if not years:
        result["note"] = (
            f"No complete published {county} County tax book on or before {target}. Enter a parcel tax bill."
        )
        return result
    latest = years[-1]
    book = history[latest]
    local, method, rateNote = chooseLocalRates(history, years, target)
    state, stateYear, stateSource = book["state"], latest, book["source"]
    if latest < 2026 <= target:
        state, stateYear, stateSource = STATE_RATES_2026, 2026, STATE_RATE_SOURCE
    realRate, tangibleRate = (a + b for a, b in zip(local, state))
    real, tangible, basisNote = assessmentValues(inputs)
    details = [
        rateNote,
        f"Uses {stateYear} state rates and the {book['school'].removeprefix('General ')} school district.",
    ]
    if book["multipleSchools"]:
        details.append("The parcel may be in a different school district.")
    details.append("City, special-district and flat charges require the parcel's location.")
    details.append(
        f"Combined rates: {realRate:.2f}¢ real estate and {tangibleRate:.2f}¢ equipment per $100 assessed."
    )
    details.append(basisNote)
    amount = None
    if real is not None and tangible is not None:
        amount = (real * realRate + tangible * tangibleRate) / 10000
        details.append(f"Tax bases used: ${real:,.0f} real estate and ${tangible:,.0f} equipment.")
    else:
        details.append("Enter a construction budget or parcel tax bill to calculate dollars.")
    result.update(
        amount=amount,
        realAssessment=real,
        tangibleAssessment=tangible,
        realRate=realRate,
        tangibleRate=tangibleRate,
        note=" ".join(details),
        method=method,
        years=tuple(years),
        source=book["source"] or TAX_SOURCE,
        stateSource=stateSource,
    )
    return result
