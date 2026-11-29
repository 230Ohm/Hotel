"""Project-year land, construction, and local tax estimates used by the desktop worksheet."""

from datetime import date
from pricing.costForecast import forecastConstruction, forecastLand
from pricing.hotelComparables import brandFormat
from pricing.hotelRoi import openingLoanRate, projectCosts, readAmount
from pricing.localCosts import franchiseTerms, validateBuildInputs
from pricing.taxProjection import estimateCountyTax


SURVEY_URL = "https://www.hvs.com/article/10509/hvs-us-hotel-development-cost-survey-2026"
SURVEY_BUDGET_YEAR = 2025
# HVS Exhibit 6 individual category medians per room, excluding land.
# Building/site, soft, equipment, opening/working capital, developer fee.
FORMAT_COSTS = {
    "Limited service": (141143, 19896, 16079, 2900, 9453),
    "Select service": (126900, 21002, 18321, 3561, 9500),
    "Full service": (305266, 68842, 36752, 11842, 15857),
    "Midscale extended stay": (110057, 16127, 16594, 2419, 6343),
    "Upscale extended stay": (190694, 19165, 25661, 4863, 7349),
    "Luxury": (916919, 371645, 138317, 20292, 33105),
}
BENCHMARK = "Estimate from hotel format"
PROJECT_DOLLARS = "Already priced for opening"
CURRENT_DOLLARS = "Today's construction dollars"


def constructionFormat(brand, chosen):
    if chosen in FORMAT_COSTS:
        return chosen
    _, service, stay = brandFormat(brand)
    if stay == "transient":
        return {"limited": "Limited service", "select": "Select service", "full": "Full service"}.get(service)
    return None


def projectOutlook(
    directory, county, raw, land, acres, method, chosenFormat, priceBasis, today=None, includeHold=False
):
    """Price site, build, and first-year taxes without requiring an operating forecast."""
    today = today or date.today()
    validateBuildInputs(raw)
    inputs = dict(raw)
    year = inputs.get("year")
    if year is None or not float(year).is_integer() or not 1 <= year <= 9999:
        raise ValueError("Enter a whole opening year.")
    year = int(year)
    notes, missing, components = [], [], {}
    landPrice = landMethod = None
    cost = None
    if land is not None:
        projection = forecastLand(land, acres, year, baseYear=min(year, today.year))
        landPrice, landMethod = projection.amount, projection.method
        notes.append(projection.note)
        if landPrice is not None:
            inputs["landPrice"] = landPrice
    if method == BENCHMARK:
        formatName = constructionFormat(inputs["brand"], chosenFormat)
        if formatName is None:
            missing.append(
                "Choose the construction format under More project options or use your own budget."
            )
        elif year < 2026:
            missing.append("For a year before the 2026 survey, enter your own dated build budget.")
        else:
            hard, soft, equipment, opening, developer = (
                x * inputs["rooms"] for x in FORMAT_COSTS[formatName]
            )
            trend = forecastConstruction(directory, year, baseYear=SURVEY_BUDGET_YEAR, asOf=today)
            notes.append(trend.note)
            if trend.factor is None:
                missing.append(
                    "Use a project-year construction quote or all-in budget for this forecast horizon."
                )
            else:
                components = {
                    "Building and site improvements": hard * trend.factor,
                    "Soft costs": soft,
                    "Furniture, fixtures and equipment": equipment,
                    "Opening and working capital": opening,
                    "Developer fee": developer,
                }
                notes.append(
                    f"{formatName} · {inputs['rooms']} rooms. National HVS 2025 budget components "
                    "per room. Only building and site costs change with the index. Soft costs include "
                    "franchise application, construction financing and taxes. Permits and contingency "
                    "are already included. " + SURVEY_URL
                )
                if landPrice is not None:
                    inputs["allInBudget"] = sum(components.values()) + landPrice
                    cost = inputs["allInBudget"]
                    # Cost basis assumptions for the completed property, separate from any parcel assessment.
                    gc = 1 if inputs.get("withGc", True) else 0.8
                    inputs.setdefault("buildingBasis", hard * trend.factor * gc)
                    inputs.setdefault("ffeBasis", equipment * gc)
                    inputs.setdefault("ffe", equipment * gc)
        if landPrice is None:
            missing.append(f"Enter a local parcel price for {county} County to complete the build budget.")
    elif method == "All-in budget":
        cost = inputs.get("allInBudget")
        notes.append("The all-in budget is stated in opening-year dollars and already includes the land.")
        if cost is None:
            missing.append("Enter your all-in project budget.")
    else:
        if priceBasis == CURRENT_DOLLARS and year != today.year:
            if year < today.year:
                missing.append(
                    "For a historical project, select Already priced for opening or enter a dated budget."
                )
            else:
                trend = forecastConstruction(directory, year, baseYear=today.year, asOf=today)
                notes.append(trend.note)
                if trend.factor is None:
                    missing.append("Use project-year hard costs for this forecast horizon.")
                else:
                    for key in ("hardCost", "siteWork"):
                        if key in inputs:
                            inputs[key] *= trend.factor
        if landPrice is None:
            missing.append(f"Enter a local parcel price for {county} County.")
    if method == "Itemized budget" and not missing:
        try:
            terms = franchiseTerms(inputs["brand"], inputs["rooms"])
            needsRate = readAmount(inputs, "averageConstructionDebt", 0) > 0 and inputs.get(
                "constructionRate"
            ) in (None, "")
            fallbackRate = openingLoanRate(inputs) if needsRate else 0
            _, cost, _ = projectCosts(inputs, terms, fallbackRate)
        except ValueError as exc:
            missing.append(str(exc))
    elif cost is not None and not inputs.get("withGc", True):
        cost *= 0.8

    tax = estimateCountyTax(directory, county, year, inputs)
    if tax["amount"] is None:
        missing.append("An annual property tax estimate needs a project value or a parcel bill.")
    else:
        if includeHold and raw.get("propertyTax") in (None, ""):
            hold = inputs.get("holdYears", 5)
            if not float(hold).is_integer() or not 1 <= hold <= 100 or year + hold > 9999:
                raise ValueError("Enter a holding period of 1 to 100 whole years within the calendar.")
            overrides = {int(key): dict(value) for key, value in (inputs.get("yearInputs") or {}).items()}
            for futureYear in range(year + 1, year + int(hold) + 1):
                future = estimateCountyTax(directory, county, futureYear, inputs)
                if future["amount"] is not None:
                    overrides.setdefault(futureYear, {}).setdefault("propertyTax", future["amount"])
            inputs["yearInputs"] = overrides
        inputs["propertyTax"] = tax["amount"]
    return dict(
        inputs=inputs,
        landPrice=landPrice,
        landMethod=landMethod,
        cost=cost,
        financingCost=cost,
        tax=tax,
        notes=notes,
        missing=missing,
        components=components,
    )
