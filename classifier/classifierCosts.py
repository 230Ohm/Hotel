"""Construction disclosures with reviewed hotel scope and distinct accounting bases."""

from collections import defaultdict
from math import isfinite
from pathlib import Path

from historyInfo.researchFiles import hasResearchCsv
from pricing.developmentCosts import buildDateBounds, readCostRows


COMPONENTS = {
    "hard_building_usd": ("HardCost", "hard construction"),
    "soft_cost_usd": ("SoftCost", "soft costs"),
    "ffe_usd": ("Ffe", "furniture, fixtures and equipment"),
    "land_usd": ("Land", "land"),
    "electronic_processing_equipment_usd": ("ElectronicEquipment", "electronic equipment"),
    "other_equipment_usd": ("OtherEquipment", "other equipment"),
    "other_startup_usd": ("OtherStartup", "other startup costs"),
}
COST_FEATURES = {
    prefix + suffix: f"{basis} {label} ($)"
    for prefix, basis in (("completed", "Reported completed hotel"), ("budget", "Budgeted hotel"))
    for suffix, label in COMPONENTS.values()
}
COST_FEATURES.update({
    "certifiedEligibleCost": "State-certified eligible project costs ($)",
    "budgetHotelComponent": "Budget allocated to hotel component ($)",
    "completedHotelComponent": "Reported completed hotel component ($)",
    "completedCostLow": "Lower end of reported completed hotel investment ($)",
    "completedCostHigh": "Upper end of reported completed hotel investment ($)",
})

# Record-level scope review of existing untyped disclosures. New rows can carry the
# same classifications in the optional classifier_scope and classifier_cost_basis columns.
REVIEWED = {
    "aloft-newport-ktda": ("aloft-newport", "hotel", "certified"),
    "holiday-hopkinsville-ktda": ("holiday-hopkinsville", "hotel", "certified"),
    "courtyard-somerset-ktda": ("courtyard-somerset", "hotel", "certified"),
    "riverfront-paducah-ktda": ("riverfront-paducah", "hotel", "certified"),
    "holiday-winchester-city": ("holiday-winchester", "hotel", "completed"),
    "bourre-bonne-opening": ("bourre-bonne", "hotel", "completed"),
    "genevieve-kedfa": ("genevieve", "hotel", "budget"),
    "ac-nulu-ordinance": ("ac-nulu", "hotel_component", "budget"),
}


def costFields(row, scope, basis):
    if scope == "hotel_component" and basis in {"completed", "budget"}:
        return {"hotel_component_usd": basis + "HotelComponent"}
    if scope != "hotel":
        return {}
    if basis == "certified":
        return {"certified_eligible_cost_usd": "certifiedEligibleCost"}
    if basis not in {"completed", "budget"}:
        return {}
    fields = {column: basis + suffix for column, (suffix, _) in COMPONENTS.items()}
    fields["project_total_usd"] = "buildCost" if basis == "completed" else "buildBudget"
    if basis == "completed" and row.get("project_min_usd") and row.get("project_max_usd"):
        if 0 < float(row["project_min_usd"]) <= float(row["project_max_usd"]):
            fields.update(project_min_usd="completedCostLow", project_max_usd="completedCostHigh")
    return fields


def addCostEvidence(store, directory):
    directory = Path(directory)
    buildsPath = directory / "Kentucky_hotel_new_builds.csv"
    costsPath = directory / "Kentucky_hotel_build_costs.csv"
    if not hasResearchCsv(buildsPath) or not hasResearchCsv(costsPath):
        return
    builds = defaultdict(list)
    for build in readCostRows(buildsPath):
        builds[build["build_id"]].append(build)

    emitted = set()
    for row in readCostRows(costsPath):
        buildId = row["build_id"]
        if len(builds[buildId]) != 1 or not row["source_url"]:
            continue
        build = builds[buildId][0]
        siteId = build["site_id"]
        if row["county"] != build["county"] or store.sites.get(siteId, {}).get("county") != row["county"]:
            continue
        review = REVIEWED.get(row["cost_id"])
        if review and review[0] == buildId:
            _, scope, basis = review
        else:
            scope, basis = row.get("classifier_scope"), row.get("classifier_cost_basis")
        fields = costFields(row, scope, basis)
        bounds = buildDateBounds(build)
        if not fields or not bounds:
            continue
        # Anchor each amount to the completed project. Store.record also gates on
        # source publication. Equal-date conflicting reports are suppressed by featuresFor.
        period = bounds[1].isoformat()
        for column, key in fields.items():
            if row.get(column) in (None, ""):
                continue
            amount = float(row[column])
            if not isfinite(amount) or amount < 0:
                raise ValueError(f"Invalid construction amount for {row['cost_id']}, {column}.")
            observation = (siteId, key, amount, period, row["source_url"])
            if observation not in emitted:
                store.record(*observation)
                emitted.add(observation)
