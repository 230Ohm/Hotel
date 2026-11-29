"""Run the Kentucky hotel sale-price research app."""

import argparse
import csv
from datetime import date
from math import isfinite
from pathlib import Path
import sqlite3
import sys
from contextlib import closing

from historyInfo.hotelCatalog import hasCatalogEdits, syncCatalog
from historyInfo.csv_import import importData
from two_stage import evaluate, fitTwoStage
import classifier.storage as storage
from pricing.constructionPricing import plotBuildPoints, printBuildBenchmarks
from historyInfo.propertyEvidence import DATABASE, constructionPoints, copySales, openEvidence, refreshEvidence
from historyInfo.propertyLookup import browsePropertyEvidence, printPropertyEvidence
from classifier.classifierMenu import openHotelClassifier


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
    source = inputRequired("Document reference (e.g. deed book and page): ")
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
        print("Saved. The whole-hotel classifier can use eligible sales with missing area.")


def printLine(line):
    print(f"Price (USD) = {line.intercept:,.2f} {line.slope:+,.4f} x floor area (sq ft)")
    print(f"Training sample: {line.count} sales, {line.min_sqft:,} to {line.max_sqft:,} sq ft.")


def printTiers(model):
    low, high = model.cutoffs
    print(f"Training price tiers: Lower <= ${low:,.0f}, Middle <= ${high:,.0f}, Upper > ${high:,.0f}.")


def plotSaleEstimate(ax, sqft, sales):
    if len({sale.sqft for sale in sales}) < 2:
        print("A sale-price regression needs sales at two or more distinct floor areas.")
        return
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


def predictions(db, evidence=None, directory=None):
    import matplotlib.pyplot as plt

    sqft = floorArea("Hotel floor area in sq ft: ")
    sales = storage.trainingSales(db)
    points = constructionPoints(evidence) if evidence is not None else []
    fig, ax = plt.subplots(figsize=(10.5, 6.2))
    saleDots = ax.scatter([row.sqft for row in sales], [row.price for row in sales],
                          color="slategray", alpha=.7, picker=5, label=f"Recorded sale ({len(sales)})")
    reviewedDots = None
    extraSales = []
    if directory is not None:
        from pricing.hotelComparables import HotelComparables
        usedIds = {sale.event_id for sale in sales}
        extraSales = [sale for group in HotelComparables(directory).sales.values() for sale in group
                      if sale["sqft"] and sale["eventId"] not in usedIds
                      and sale["availableBy"] <= date.today()]
        if extraSales:
            reviewedDots = ax.scatter([s["sqft"] for s in extraSales], [s["price"] for s in extraSales],
                                      marker="o", facecolors="none", edgecolors="#7a3761", picker=5,
                                      label=f"Reviewed operating sale, additional floor area ({len(extraSales)})")
    plotSaleEstimate(ax, sqft, sales)
    buildArtists = plotBuildPoints(ax, points)
    printBuildBenchmarks(points, sqft)

    def showObservation(event):
        for index in event.ind:
            if event.artist is saleDots:
                sale = sales[index]
                saleRow = db.execute("""SELECT COALESCE(s.name,e.label) AS label,e.street,e.period,e.price_basis,e.source
                                        FROM events e LEFT JOIN sites s ON s.site_id=e.site_id WHERE e.event_id=?""",
                                     (sale.event_id,)).fetchone()
                print(f"\n{saleRow['label']} | {saleRow['street']} | {sale.county} County | {saleRow['period']} | "
                      f"{sale.sqft:,} sq ft | sale ${sale.price:,.0f}")
                print(f"  {saleRow['price_basis']} | {saleRow['source']}")
                if evidence is not None:
                    propertyRow = evidence.execute("SELECT hotel FROM sale_snapshot WHERE event_id=?",
                                                   (sale.event_id,)).fetchone()
                    if propertyRow:
                        printPropertyEvidence(evidence, sale.county, propertyRow["hotel"])
            elif reviewedDots is not None and event.artist is reviewedDots:
                row = extraSales[index]
                print(f"\n{row['hotel']} | {row['county']} County | {row['period']} | "
                      f"{row['sqft']:,} sq ft | sale ${row['price']:,.0f}\n{row['source']}\n{row['areaSource']}")
            elif event.artist in buildArtists:
                row = buildArtists[event.artist][index]
                printPropertyEvidence(evidence, row["county"], row["hotel"])

    fig.canvas.mpl_connect("pick_event", showObservation)
    ax.set(
        title=f"Kentucky hotel sales and build costs · {sqft:,} sq ft",
        xlabel="Reported building or project floor area (sq ft)",
        ylabel="Sale price or project amount (historical nominal USD)",
    )
    ax.xaxis.set_major_formatter("{x:,.0f}")
    ax.yaxis.set_major_formatter("${x:,.0f}")
    ax.grid(alpha=0.2)
    ax.set_axisbelow(True)
    ax.legend(fontsize=8)
    fig.text(.5, .018, "Click a sale or construction point for its property, date and source in the terminal.",
             ha="center", fontsize=9)
    fig.tight_layout(rect=(0, .045, 1, 1))
    plt.show()


def evaluation(db, directory=None):
    cutoff = date(2025, 1, 1)
    if directory is not None and hasCatalogEdits(directory):
        from tempfile import TemporaryDirectory
        from historyInfo.researchFiles import researchSnapshot
        from pricing.estimatorService import copyDatabase

        with TemporaryDirectory(prefix="ky-holdout-") as scratch:
            local = Path(scratch)
            copyDatabase(directory / "hotels.sqlite3", local / "hotels.sqlite3")
            with researchSnapshot(directory, local, cutoff), closing(storage.connect(local / "hotels.sqlite3")) as snapshot:
                importData(snapshot, directory)
                sales = storage.trainingSales(snapshot, manualCutoff=cutoff)
    else:
        sales = storage.trainingSales(db, manualCutoff=cutoff)
    report = evaluate(sales, 2025)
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
          f"{t['events']} value records | {count} sales eligible for the floor-area regression (menu 3)")
    print(f"Floor-area regression exclusions: {t['events']-t['reported']} other value records, {t['no_price']} missing/invalid price, "
          f"{t['no_area']} missing/invalid area, {t['no_site']} unmatched sites, {repeated} repeated sales.")


def openDesktop(directory, tab=None):
    from pricing.estimatorWindow import openEstimator
    openEstimator(directory, tab=tab)


def run(directory):
    if not directory.is_dir():
        raise ValueError(f"Data folder does not exist: {directory}")
    syncCatalog(directory)
    with closing(storage.connect(directory / "hotels.sqlite3")) as db, closing(openEvidence(directory)) as evidence:
        importData(db, directory)
        refreshEvidence(evidence, directory, db)
        print(f"Kentucky hotel sale prices\nDatabase: {directory / 'hotels.sqlite3'}")
        print(f"Property evidence: {directory / DATABASE}")
        inventory(db)
        def recordSale(salesDb):
            addSale(salesDb)
            with evidence:
                copySales(evidence, salesDb, directory)

        def desktop(tab=None):
            openDesktop(directory, tab)
            # A desktop edit can change a deal, its eligibility, or the hotel directory.
            importData(db, directory)
            refreshEvidence(evidence, directory, db)

        options = {
            "1": recordSale,
            "2": lambda db: evaluation(db, directory),
            "3": lambda db: predictions(db, evidence, directory),
            "4": lambda db: desktop(),
            "5": lambda db: desktop("County map"),
            "6": lambda db: browsePropertyEvidence(evidence),
            "7": lambda db: openHotelClassifier(db, evidence, directory),
        }
        while True:
            print("\n1. Add a sale   2. Evaluate pooled sale model   3. Compare sale price and build cost by sq ft")
            print("4. Build a new hotel · construction costs, cash flow and resale")
            print("5. County land and ROI map · all Kentucky counties and metros")
            print("6. Look up hotel costs, financials, bankruptcy filings and monthly room performance")
            print("7. Estimate the sale-price tier for a proposed hotel (default)   Q. Quit")
            choice = input("Choose [7]: ").strip().casefold() or "7"
            if choice == "q":
                return
            if choice not in options:
                print("Choose 1 through 7, or Q.")
                continue
            try:
                options[choice](db)
            except (ValueError, sqlite3.IntegrityError, OSError, csv.Error) as exc:
                print(f"Could not complete that action: {exc}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, help="Folder containing your Hotel_data files")
    parser.add_argument("--menu", action="store_true", help="Open the advanced terminal tools")
    args = parser.parse_args()
    try:
        if args.menu:
            directory = args.data_dir or Path.home() / "Downloads" / "Hotel_data"
            run(directory.expanduser().resolve())
        else:
            from pricing.estimatorWindow import openEstimator
            openEstimator(args.data_dir)
    except (EOFError, KeyboardInterrupt):
        print("\nExiting.")
    except (OSError, ValueError, csv.Error, sqlite3.Error) as exc:
        print(f"Hotel data error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
