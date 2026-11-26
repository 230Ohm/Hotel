"""Run the Kentucky hotel sale-price research app."""

import argparse
import csv
from datetime import date
from math import isfinite
import matplotlib.pyplot as plt
from pathlib import Path
import sqlite3
import sys
from contextlib import closing

from csv_import import importData
from two_stage import evaluate, fitTwoStage
import storage


def inputRequired(prompt):
    value = input(prompt).strip()
    if not value:
        raise ValueError("A value is required.")
    return value


def floorArea(prompt, *, optional=False):
    text = input(prompt).strip().replace(",", "")
    if optional and not text:
        return None
    if not text.isascii() or not text.isdigit() or not 0 < int(text) < 2**63:
        raise ValueError("Enter a positive whole number of square feet.")
    return int(text)


def location(db):
    county_input = inputRequired("County name or five-digit FIPS: ").casefold().removesuffix(" county")
    county = next((c for c in storage.counties(db)
                   if county_input in (c["fips"], c["name"].casefold())), None)
    if county is None:
        raise ValueError("County not found in the Kentucky county list.")
    while True:
        term = inputRequired("Search hotel names or streets (or type /new): ")
        if term.casefold() == "/new":
            name = inputRequired("Hotel name: ")
            street = inputRequired("Street address: ")
            return county, None, name, street
        matches = storage.findSites(db, county["fips"], term)
        if len(matches) > 25:
            print(f"{len(matches)} matches. Use a more specific name or street.")
            continue
        if not matches:
            print("No matches. Try another search or type /new.")
            continue
        for index, site in enumerate(matches, 1):
            print(f"  {index}. {site['name']} | {site['street']} | {site['city']}")
        choice = input("Hotel number (Enter to search again): ").strip()
        if not choice:
            continue
        if choice.isascii() and choice.isdigit() and 1 <= int(choice) <= len(matches):
            site = matches[int(choice) - 1]
            return county, site["site_id"], site["name"], site["street"]
        print("Choose a number from the list.")


def addSale(db):
    county, site_id, name, street = location(db)
    period = date.fromisoformat(inputRequired("Closing date (YYYY-MM-DD): "))
    if period > date.today():
        raise ValueError("A closed sale cannot have a future closing date.")
    price = float(inputRequired("Documented whole-hotel sale price (USD): ").replace(",", "").removeprefix("$"))
    if not isfinite(price) or price <= 0:
        raise ValueError("Enter a positive, finite sale price.")
    sqft = floorArea("Floor area at sale in sq ft (Enter if unknown): ", optional=True)
    source = inputRequired("Source URL or document reference: ")
    area_text = f"{sqft:,} sq ft" if sqft is not None else "floor area unknown"
    print(f"\n{name} | {street} | {county['name']} County")
    print(f"{period.isoformat()} | ${price:,.2f} | {area_text}\nSource: {source}")
    if input("Save this sale? [y/N] ").strip().casefold() not in ("y", "yes"):
        print("Cancelled.")
        return
    event_id = storage.saveSale(db, site_id=site_id, fips=county["fips"], name=name, street=street,
                                 period=period.isoformat(), price=price, sqft=sqft, source=source)
    print(f"Saved {event_id}.")
    if sqft is None:
        print("Saved for reference. Floor area is needed to train on this sale.")


def printLine(line):
    print(f"Price (USD) = {line.intercept:,.2f} {line.slope:+,.4f} x floor area (sq ft)")
    print(f"Training sample: {line.count} sales, {line.min_sqft:,} to {line.max_sqft:,} sq ft.")


def printTiers(model):
    low, high = model.cutoffs
    print(f"Training price tiers: Lower <= ${low:,.0f}, Middle <= ${high:,.0f}, Upper > ${high:,.0f}.")


def predictions(db):
    sqft = floorArea("Hotel floor area in sq ft: ")
    sales = storage.trainingSales(db)
    model = fitTwoStage(sales)
    result = model.predict(sqft)
    specialist = model.specialists[result.tier]
    global_line = model.global_line
    low, high = global_line.min_sqft, global_line.max_sqft

    printTiers(model)
    print(f"Predicted price tier: {result.tier} ({specialist.count} sales in this tier).")
    if result.fallback:
        print(f"Using the global regression: {result.fallback}.")
        printLine(global_line)
    else:
        printLine(specialist.line)

    print(f"Two-stage estimate: ${result.price:,.0f} | Global comparison: ${result.global_price:,.0f}")
    if not low <= sqft <= high:
        print(f"Extrapolation: overall training range is {low:,} to {high:,} sq ft.")
    print(f"Historical nominal dollars. {sum(s.county == 'Fayette' for s in sales)} of {len(sales)} "
          "sales are in Fayette County. Both models use floor area alone.")

    fig, ax = plt.subplots(figsize=(9, 5))
    ax.scatter(
        [sale.sqft for sale in sales],
        [sale.price for sale in sales],
        color="slategray", alpha=0.65, label="Historical hotel sales",
    )
    ax.plot(
        [low, high], [global_line.predict(low), global_line.predict(high)],
        color="tab:blue", linestyle="--", label="Global regression",
    )

    if result.fallback:
        estimate_label = "Hotel estimate (global fallback)"
    else:
        line = specialist.line
        ax.plot(
            [line.min_sqft, line.max_sqft],
            [line.predict(line.min_sqft), line.predict(line.max_sqft)],
            color="tab:orange", label=f"{result.tier} tier regression",
        )
        ax.scatter(
            sqft, result.global_price, marker="o", s=160, facecolors="none",
            edgecolors="tab:blue", linewidths=2, zorder=4, label="Global comparison",
        )
        estimate_label = "Two-stage estimate"

    ax.scatter(
        sqft, result.price, marker="*", s=180, color="darkred",
        zorder=5, label=f"{estimate_label} (${result.price:,.0f})",
    )
    ax.set(
        title=f"Kentucky hotel sale price estimate for {sqft:,} sq ft",
        xlabel="Hotel floor area (sq ft)",
        ylabel="Whole-hotel sale price (nominal USD)",
    )
    ax.xaxis.set_major_formatter("{x:,.0f}")
    ax.yaxis.set_major_formatter("${x:,.0f}")
    ax.grid(alpha=0.2)
    ax.set_axisbelow(True)
    ax.legend()
    fig.tight_layout()
    plt.show()

def evaluation(db):
    report = evaluate(storage.trainingSales(db), 2025)
    print("\n2025 holdout. Training uses earlier sales at other properties.")
    printTiers(report.model)
    print("Global comparison model:")
    printLine(report.model.global_line)
    print(f"Benchmark: ${report.median_price_per_sqft:,.2f} per sq ft (training median).")
    for row in report.results:
        prediction = row.prediction
        print(f"\n{row.sale.event_id} / {row.sale.county}: actual ${row.sale.price:,.0f} ({row.actual_tier})")
        print(f"  Predicted tier: {prediction.tier}. Two-stage ${prediction.price:,.0f} "
              f"(absolute error ${abs(prediction.price - row.sale.price):,.0f})")
        print(f"  Global ${prediction.global_price:,.0f} | Benchmark ${row.benchmark:,.0f}")
        if prediction.fallback:
            print(f"  Used global fallback: {prediction.fallback}.")
    correct = sum(row.actual_tier == row.prediction.tier for row in report.results)
    print(f"\nCorrect tiers: {correct}/{len(report.results)}")
    print(f"Mean absolute error: two-stage ${report.two_stage_mae:,.0f} | "
          f"global ${report.global_mae:,.0f} | benchmark ${report.benchmark_mae:,.0f}")


def inventory(db):
    t = storage.inventorySummary(db)
    count = len(storage.trainingSales(db))
    repeated = t['reported'] - t['no_price'] - t['no_area'] - t['no_site'] - count
    print(f"{t['counties']} counties | {t['sites']:,} candidate hotel sites | "
          f"{t['events']} value records | {count} sales eligible for regression")
    print(f"Excluded: {t['events']-t['reported']} other value records, {t['no_price']} missing/invalid price, "
          f"{t['no_area']} missing/invalid area, {t['no_site']} unmatched sites, {repeated} repeated sales.")


def run(directory):
    if not directory.is_dir():
        raise ValueError(f"Data folder does not exist: {directory}")
    with closing(storage.connect(directory / "hotels.sqlite3")) as db:
        importData(db, directory)
        print(f"Kentucky hotel sale prices\nDatabase: {directory / 'hotels.sqlite3'}")
        inventory(db)
        options = {"1": addSale, "2": evaluation, "3": predictions}
        while True:
            print("\n1. Add a sale   2. Evaluate model   3. Predict price   Q. Quit")
            choice = input("Choose: ").strip().casefold()
            if choice == "q":
                return
            if choice not in options:
                print("Choose 1, 2, 3, or Q.")
                continue
            try:
                options[choice](db)
            except (ValueError, sqlite3.IntegrityError) as exc:
                print(f"Could not complete that action: {exc}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=Path.home() / "Downloads" / "Hotel_data",
                        help="Folder containing the study CSVs and the local SQLite database")
    args = parser.parse_args()
    try:
        run(args.data_dir.expanduser().resolve())
    except (EOFError, KeyboardInterrupt):
        print("\nExiting.")
    except (OSError, ValueError, csv.Error, sqlite3.Error) as exc:
        print(f"Hotel data error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
