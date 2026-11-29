"""Offline, retrospective check of a documented Kentucky development and its subsequent sale."""

import argparse
from collections import Counter
from datetime import date
from pathlib import Path

from historyInfo.manualHotels import readManualHotel, saveManualHotel
from pricing.estimatorService import loadEstimator
from regression import Sale
from two_stage import fitTwoStage


SITE_ID = "KY-d3f67c7acfb5"
SALE_CUTOFF = date(2022, 1, 1)
PLANNED_ROOMS = 150
DEVELOPMENT_COST_PER_ROOM = 155_300
ROOMS_BEFORE_SALE = 156
AREA_BEFORE_SALE = 67_000

PLAN_SOURCE = "Louisville Metro Ordinance 132 (2014), Hotel NuLu local participation agreement, Exhibit A, Project Description. Original proposal: approximately 150 rooms."
BENCHMARK_SOURCE = "Elaine Sahlins, HVS U.S. Hotel Development Cost Survey 2014/15, January 28, 2015, Exhibit 2, p. 9. National average total development cost for midscale hotels with food and beverage: $155,300 per room including land."
ROOM_SOURCE = "Concord Hospitality, Innovative Prefabrication of AC Hotel NULU, 2017 construction announcement. The developer identified 156 rooms."
AREA_SOURCE = "Modular Building Institute, Early Check In With Modular Hotels, Modular Advantage, Q2 2019, republished January 27, 2020. The article reports 67,000 square feet for this hotel."

# Outcome records are used only to initialize the local database. The replay always reads the owner's
# stored records for comparison. Neither outcome is fed into a prediction.
BUILD_RECORD = dict(
    kind="build", period="2018-04", amount=26_000_000, scope="mixed_project", rooms=156, sqft=93_193,
    availableBy="2024-12-31",
    sourceNote="Meyers+Associates, Hospitality Lookbook (2024), AC Hotel Louisville project sheet, printed p. 19 (PDF p. 11). Completed April 2018; architect reports project cost $26 million and project area 93,193 sq ft. Integrated parking and adjacent lease space; land, FF&E and garage allocations unspecified. Source availability conservatively dated to year-end.",
)
SALE_RECORD = dict(
    kind="sale", period="2022-10-25", amount=51_000_000, scope="mixed_project", rooms=156,
    availableBy="2023-12-31",
    sourceNote="Apple Hospitality REIT, FY2022 Form 10-K, Note 2, 2022 and 2021 Acquisitions, p. 60; SEC accession 0000950170-23-003449. Louisville closed October 25, 2022 for $51 million gross, excluding transaction costs. October 26, 2022 buyer announcement separately prices the Louisville and Pittsburgh hotels. RobertDouglas, AC Hotel Louisville Downtown transaction case study, identifies a 187-space garage and leased bar Vetti restaurant. Availability conservatively dated to filing year-end.",
)


def hasExample(directory):
    return readManualHotel(directory, SITE_ID) is not None


def installExample(directory):
    """Explicit, one-time entry. A pre-existing owner profile is never replaced."""
    return saveManualHotel(
        directory, county="Jefferson", name="AC Hotel Louisville Downtown", street="727 East Market Street",
        city="Louisville", rooms=156, siteId=SITE_ID, createOnly=True, observations=[BUILD_RECORD, SALE_RECORD],
        notes="Real hotel completed in spring 2018 and subsequently operated before its 2022 sale. "
              "Architect's project cost and buyer's gross price cover different bundles of assets. "
              "The Louisville Downtown Partnership completed development register lists $38.6 million for the broader development. "
              + " ".join((PLAN_SOURCE, BENCHMARK_SOURCE, ROOM_SOURCE, AREA_SOURCE)),
    )


def replayEstimates(directory):
    """Use vintage inputs for each decision and exclude this hotel from all price training."""
    service = loadEstimator(directory, asOf=SALE_CUTOFF)
    tier = service.estimate("Jefferson", rooms=ROOMS_BEFORE_SALE, sqft=AREA_BEFORE_SALE,
                            city="Louisville", brand="AC Hotels", excludeSiteId=SITE_ID)
    sizedSales = [
        Sale("", s.siteId, s.year, s.county, s.features["sqft"], s.price)
        for s in service.samples if s.siteId != SITE_ID and (s.features.get("sqft") or 0) > 0
    ]
    price = fitTwoStage(sizedSales).predict(AREA_BEFORE_SALE)
    return dict(build=PLANNED_ROOMS * DEVELOPMENT_COST_PER_ROOM, sale=price.price, tier=tier,
                sizedCount=len(sizedSales), counties=Counter(row.county for row in sizedSales),
                fallback=price.fallback)


def caseReport(directory):
    hotel = readManualHotel(directory, SITE_ID)
    if hotel is None:
        raise ValueError("Add the documented Louisville example records to this data folder first.")
    estimates = replayEstimates(directory)
    tier = estimates["tier"]
    lines = [
        hotel["name"], f"{hotel['street']}, {hotel['city']} · {hotel['county']} County",
        "", "Historical estimates compared with the two case records under Manual entries.",
        "You can also inspect the underlying research documents under Existing records.",
    ]
    for kind, period, label, forecast in (
        ("build", "2018", "Construction", estimates["build"]),
        ("sale", "2022-10", "Resale", estimates["sale"]),
    ):
        records = [r for r in hotel["observations"] if r["kind"] == kind and r["period"].startswith(period)]
        if not records:
            lines.append(f"{label} · Estimated ${forecast:,.0f} | No matching {period} record saved.")
        for row in records:
            amount = row["amount"]
            difference = forecast - amount
            lines.append(f"{label} · Estimated ${forecast:,.0f} | Recorded ${amount:,.0f} ({row['period']})")
            if difference:
                direction = "above" if difference > 0 else "below"
                lines.append(f"Estimate was ${abs(difference):,.0f} ({abs(difference) / amount:.1%}) {direction} the record.")
            else:
                lines.append("The estimate matches the recorded amount.")
            scope = "mixed assets or partial scope" if row["scope"] == "mixed_project" else "whole hotel"
            lines.extend([f"Recorded scope · {scope}", row["sourceNote"], ""])
    lines.extend([
        "Construction assumptions · January 29, 2015",
        f"{PLANNED_ROOMS} planned rooms × ${DEVELOPMENT_COST_PER_ROOM:,.0f} per room = ${estimates['build']:,.0f}.",
        "The national midscale food-and-beverage benchmark is a proxy for the upscale AC brand. "
        "It includes land and has no separate Louisville parking allowance or escalation to completion.",
        "",
        f"Resale assumptions · {SALE_CUTOFF:%B %d, %Y}",
        f"{ROOMS_BEFORE_SALE} rooms and {AREA_BEFORE_SALE:,} sq ft were reported before sale. "
        f"The floor-area regression used {estimates['sizedCount']} earlier sales.",
        "Earlier sales with area by county · " + ", ".join(
            f"{county} ({n})" for county, n in sorted(estimates["counties"].items())),
        f"Whole-hotel classifier · {tier['tier']} ({tier['band']}). "
        f"It used {tier['trainCount']} earlier sales, including {tier['localCount']} in Jefferson County.",
    ])
    if estimates["fallback"]:
        lines.append("The regression used the global line because " + estimates["fallback"].rstrip(".") + ".")
    lines.extend(["", "The 2022 sale included a garage and leased restaurant. The difference between these "
                  "two recorded amounts cannot establish the developer's profit.", "", "Documents for the inputs",
                  PLAN_SOURCE, BENCHMARK_SOURCE, ROOM_SOURCE, AREA_SOURCE])
    return lines


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=Path.home() / "Downloads" / "Hotel_data")
    parser.add_argument("--install-example", action="store_true", help="Add the two example records to a new local profile")
    args = parser.parse_args()
    try:
        if args.install_example:
            installExample(args.data_dir)
        print("\n".join(caseReport(args.data_dir)))
    except (ValueError, OSError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
