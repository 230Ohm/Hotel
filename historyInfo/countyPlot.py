"""Native Matplotlib county maps for the hotel's market comparison."""

import json
import re
import sys
import textwrap
from bisect import bisect_right
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.patches import Patch, PathPatch
from matplotlib.path import Path as MapPath
from matplotlib.ticker import MaxNLocator
from matplotlib.widgets import Slider, TextBox


INK = "#203d34"
MUTED = "#52675e"
PAPER = "#fafbf7"
MISSING = "#d8deda"
NO_INCOME = "#f0e7d4"
DEMAND_CUTS = (1, 5, 20, 50, 100)
DEMAND_COLORS = ("#e3ecd9", "#c4dcb9", "#94bd98", "#659e7b", "#367961", "#155340")


def countyPath(svgPath):
    """Decode the projected M/L/Z rings in the bundled Census boundary file."""
    vertices, codes = [], []
    for ring in re.findall(r"M[^Z]+Z", svgPath):
        points = [(float(x), float(y)) for x, y in re.findall(r"[ML](-?[\d.]+),(-?[\d.]+)", ring)]
        if len(points) < 3:
            raise ValueError("A county boundary contains an invalid ring.")
        vertices.extend(points + points[:1])
        codes.extend([MapPath.MOVETO] + [MapPath.LINETO] * (len(points) - 1) + [MapPath.CLOSEPOLY])
    if not vertices:
        raise ValueError("A county boundary is empty.")
    return MapPath(vertices, codes)


def formatMoney(value):
    if value is None:
        return "—"
    return f"{'−' if value < 0 else ''}\u0024{abs(value):,.0f}"


def profitStyle(row, profit):
    if profit is None:
        if row.get("noi") is not None and row["noi"] <= 0:
            return NO_INCOME, "#9a794c", "///"
        return MISSING, "white", None
    if profit < -7_000_000:
        color = "#ab594d"
    elif profit < 0:
        color = "#dc9c83"
    elif profit == 0:
        color = "#edd7a9"
    else:
        color = "#33916a"
    return color, "white", None


def drawProfitRange(axis, samples, rooms, results, names, budgets):
    """Draw the study's linear profit estimates and any budget override at the active size."""
    axis.clear()
    sizes = sorted(samples)
    for name, color in zip(names, ("#1b6859", "#955330")):
        profits = [samples[size].get(name, {}).get("profit") for size in sizes]
        if all(value is None for value in profits):
            continue
        axis.plot(sizes, [float("nan") if value is None else value / 1e6 for value in profits],
                  color=color, label=name, lw=1.8, marker="o", markersize=3)
        row = results.get(name, {})
        if row.get("profit") is not None:
            axis.plot(rooms, row["profit"] / 1e6, marker="o", color=color, clip_on=False)
            if name in budgets:
                customProfit = row["profit"] + (row["cost"] - budgets[name])
                axis.plot(rooms, customProfit / 1e6, marker="D", markerfacecolor="white",
                          markeredgecolor=color, markeredgewidth=1.6, clip_on=False,
                          label=f"{name} custom budget")
    axis.axvline(rooms, color=MUTED, lw=.8, ls="--", zorder=0)
    axis.set(xlim=(sizes[0], sizes[-1]), xlabel="Hotel rooms", ylabel="USD millions")
    axis.xaxis.set_major_locator(MaxNLocator(nbins=6, integer=True))
    axis.yaxis.set_major_locator(MaxNLocator(nbins=4))
    axis.set_facecolor(PAPER)
    axis.grid(axis="y", color="#d9dfdc", lw=.6)
    axis.tick_params(labelsize=8, colors=MUTED)
    axis.spines[["top", "right"]].set_visible(False)
    axis.spines[["left", "bottom"]].set_color("#b3beb7")
    if axis.get_legend_handles_labels()[0]:
        axis.legend(loc="upper left", bbox_to_anchor=(1.065, .22), ncol=2, frameon=False,
                    fontsize=8, borderaxespad=0, columnspacing=1)
    else:
        axis.text(.5, .5, "No sale-profit estimate for these counties", transform=axis.transAxes,
                  color=MUTED, fontsize=9, ha="center")


def plotCountyComparison(counties, results, *, year, scenario, rooms=60, roomRange=None,
                        resultsForRooms=None, yearRange=None, resultsForYearRooms=None):
    """Browse county evidence for one year at a time, with optional year and room ranges."""
    with Path(__file__).with_name("kentuckyCounties.json").open(encoding="utf-8") as stream:
        boundaryData = json.load(stream)
    shapes = boundaryData["counties"]
    bounds = boundaryData["viewBox"]
    unknown = [name for name, row in counties.items() if row["fips"] not in shapes]
    if unknown:
        raise ValueError("Missing county boundaries for " + ", ".join(unknown))
    if not counties:
        raise ValueError("The county comparison requires at least one county.")

    if yearRange is not None:
        firstYear, lastYear = yearRange
        if not firstYear <= year <= lastYear or firstYear == lastYear or not callable(resultsForYearRooms):
            raise ValueError("A year range needs increasing endpoints, an active year and a model.")

    def resultsAt(calendarYear, size):
        if yearRange is not None:
            return resultsForYearRooms(calendarYear, size)
        return resultsForRooms(size)

    if roomRange is not None:
        low, high = roomRange
        if not 0 < low <= rooms <= high or low == high or (yearRange is None and not callable(resultsForRooms)):
            raise ValueError("A room range needs increasing positive endpoints, an active size and a model.")
        sizes = {low, high}
        if low < 60 < high:
            sizes.add(60)

        def rangeSamples(calendarYear, activeResults):
            return {size: activeResults if size == rooms else resultsAt(calendarYear, size) for size in sorted(sizes)}

        samples = rangeSamples(year, results)

    fig = plt.figure(figsize=(12.6, 8.4 if roomRange else 7.4), facecolor=PAPER)
    panel = fig
    if roomRange:
        panel, rangePanel = fig.subfigures(nrows=2, height_ratios=[3.15, 1], hspace=0)
        panel.set_facecolor(PAPER)
        rangePanel.set_facecolor(PAPER)
    fig.canvas.manager.set_window_title("Kentucky hotel market comparison")
    panel.text(.045, .934, "Kentucky hotel markets", fontsize=23, color=INK, weight="bold")
    subtitle = panel.text(.046, .895, "", fontsize=10, color=MUTED)
    if yearRange is not None:
        panel.text(.65, .961, f"Calendar year {firstYear}–{lastYear}   ·   Click or drag", color=INK, fontsize=10)
        yearSlider = Slider(panel.add_axes([.65, .91, .268, .045]), "", firstYear, lastYear,
                            valinit=year, valstep=1, valfmt="%d", color="#39765e")
    panel.text(.046, .868 if roomRange else .862, "Land and stabilization costs stay fixed. The remaining budget and annual overhead scale with room count.",
             fontsize=8.5, color=MUTED)
    demandAxis = panel.add_axes([.04, .47, .45, .34])
    profitAxis = panel.add_axes([.52, .47, .45, .34])
    panel.text(.046, .833, "2025 county lodging spending", weight="bold", color=INK, fontsize=13)
    panel.text(.525, .833, "Estimated pre-tax sale profit", weight="bold", color=INK, fontsize=13)

    patches = {}
    patchNames = {}
    budgets = {}
    selected = next(iter(results), next(iter(counties)))
    countyPicked = False

    def budgetFor(name):
        return budgets.get(name, results.get(name, {}).get("cost"))

    def profitFor(name):
        row = results.get(name, {})
        if row.get("profit") is None:
            return None
        return row["profit"] + (row["cost"] - budgetFor(name))

    for ax in (demandAxis, profitAxis):
        ax.set(xlim=(bounds[0] - 6, bounds[0] + bounds[2] + 6),
               ylim=(bounds[1] + bounds[3] + 6, bounds[1] - 6), aspect="equal")
        ax.set_axis_off()

    for name, county in counties.items():
        shape = shapes[county["fips"]]
        path = countyPath(shape["path"])
        spend = county["spend"]
        demandColor = MISSING if spend is None else DEMAND_COLORS[bisect_right(DEMAND_CUTS, spend)]
        colors = [(demandColor, "white", None), profitStyle(results.get(name, {}), profitFor(name))]
        pair = []
        for ax, (face, edge, hatch) in zip((demandAxis, profitAxis), colors):
            patch = PathPatch(path, facecolor=face, edgecolor=edge, hatch=hatch, linewidth=.48,
                              picker=True, gid=county["fips"])
            ax.add_patch(patch)
            patchNames[patch] = name
            pair.append(patch)
        patches[name] = pair

    def labelCounty(axis, name, offset):
        if name in counties:
            shape = shapes[counties[name]["fips"]]
            axis.annotate(name, (shape["x"], shape["y"]), xytext=offset, textcoords="offset points",
                          fontsize=7.5, color=INK, ha="left" if offset[0] >= 0 else "right",
                          arrowprops={"arrowstyle": "-", "color": MUTED, "lw": .6},
                          bbox={"facecolor": PAPER, "edgecolor": "none", "alpha": .9, "pad": .5})

    for name, offset in (("Jefferson", (-13, 4)), ("Fayette", (5, -9)), ("McCracken", (4, 9)),
                         ("Boone", (-5, 4)), ("Warren", (7, -8))):
        labelCounty(demandAxis, name, offset)
    for name, offset in (("Jefferson", (-10, 3)), ("Fayette", (7, -8)), ("Boyd", (-3, 11))):
        labelCounty(profitAxis, name, offset)

    demandLegend = [Patch(facecolor=color, label=label) for color, label in zip(
        DEMAND_COLORS, ("<$1M", "$1–<5M", "$5–<20M", "$20–<50M", "$50–<100M", "$100M+"))]
    if any(c["spend"] is None for c in counties.values()):
        demandLegend.append(Patch(facecolor=MISSING, label="No data"))
    legendTop = .488 if roomRange else .48
    panel.legend(handles=demandLegend, loc="upper left", bbox_to_anchor=(.04, legendTop),
               ncol=3, fontsize=8.5, frameon=False, columnspacing=1.3, handlelength=1.5)
    profitLegend = [Patch(facecolor=color, label=label) for color, label in
                    (("#ab594d", "Loss > $7M"), ("#dc9c83", "Loss ≤ $7M"), ("#edd7a9", "Break-even"),
                     ("#33916a", "Profit"), (MISSING, "No annual inputs"))]
    profitLegend.append(Patch(facecolor=NO_INCOME, edgecolor="#9a794c", hatch="///", label="Nonpositive income"))
    panel.legend(handles=profitLegend, loc="upper left", bbox_to_anchor=(.518, legendTop),
               ncol=3, fontsize=8.5, frameon=False, columnspacing=1, handlelength=1.5)

    details = panel.add_axes([.046, .137, .566, .239])
    details.set_axis_off()
    countyTitle = panel.text(.046, .388 if roomRange else .395, "", color=INK, fontsize=13, weight="bold")
    evidence = panel.text(.65, .388 if roomRange else .394, "", fontsize=12, color=INK, weight="bold")
    evidenceText = panel.text(.65, .363, "", va="top", fontsize=9, color=INK, linespacing=1.5, parse_math=False)
    panel.text(.65, .23, "Test an all-in local budget (USD)", fontsize=9.5, color=INK, weight="bold")
    budgetBox = TextBox(panel.add_axes([.65, .172, .25, .043]), "", initial="", color="white",
                        hovercolor="#edf3ed", textalignment="left")
    budgetFeedback = panel.text(.65, .148, "", va="top", fontsize=8, color=MUTED)
    budgetScope = "Changing room count clears custom budgets." if roomRange else "Budget changes apply only to this figure."
    panel.text(.046, .071 if roomRange else .087,
             "Click a county on either map. Press E for its cost records in the terminal. " + budgetScope,
             fontsize=9, color=INK)
    footer = rangePanel if roomRange else fig
    footer.text(.046, .047,
             "Kentucky Tourism lodging totals include imputed second-home use. Boundaries: U.S. Census Bureau, 2024. "
             "Model: 9% exit cap rate and 2% sale costs.", fontsize=8, color=MUTED)

    if roomRange:
        rangePanel.text(.046, .97, "Estimated pre-tax sale profit by hotel size", color=INK, fontsize=13, weight="bold")
        trendAxis = rangePanel.add_axes([.089, .31, .51, .54], label="Room range profit")
        rangePanel.text(.65, .97, "Room count shown on maps", color=INK, fontsize=11, weight="bold")
        roomBox = TextBox(rangePanel.add_axes([.65, .66, .13, .19]), "", initial=str(rooms),
                          color="white", hovercolor="#edf3ed")
        rangePanel.text(.80, .72, f"{low:,}–{high:,} rooms", color=MUTED, fontsize=9)
        roomHint = "Enter a size and press Enter, or click the chart."
        roomFeedback = rangePanel.text(.65, .54, roomHint, color=MUTED, fontsize=8)

    def refresh():
        if results:
            covered = "county" if len(results) == 1 else "counties"
            coverage = f"{len(results)} {covered} with a matched STR benchmark"
        else:
            coverage = "No county has a matched STR benchmark"
        subtitle.set_text(f"{year}   |   {rooms:,} rooms   |   {scenario}   |   {coverage}")
        for name, pair in patches.items():
            fill, edge, hatch = profitStyle(results.get(name, {}), profitFor(name))
            pair[1].set_facecolor(fill)
            pair[1].set_hatch(hatch)
            for patch, normalEdge in zip(pair, ("white", edge)):
                patch.set_edgecolor(INK if name == selected else normalEdge)
                patch.set_linewidth(1.8 if name == selected else .48)
                patch.set_zorder(2 if name == selected else 1)

        # Selecting Jefferson retains Fayette as a comparison when available.
        if selected == "Jefferson":
            other = "Fayette" if "Fayette" in counties else next((n for n in counties if n != selected), None)
        else:
            other = selected
        names = [name for name in ("Jefferson", other) if name in counties]
        if roomRange:
            drawProfitRange(trendAxis, samples, rooms, results, names, budgets)
        countyTitle.set_text("Same-hotel comparison")
        fields = [("Development budget", budgetFor), ("Annual operating income", lambda n: results.get(n, {}).get("noi")),
                  ("Estimated sale price", lambda n: results.get(n, {}).get("value")),
                  ("Pre-tax sale profit", profitFor)]
        details.clear()
        details.set_axis_off()
        table = details.table(cellText=[[label] + [formatMoney(value(name)) for name in names] for label, value in fields],
                              colLabels=[""] + [n + " County" for n in names],
                              cellLoc="right", colLoc="right", bbox=(0, 0, 1, 1))
        table.auto_set_font_size(False)
        table.set_fontsize(9)
        for (row, col), cell in table.get_celld().items():
            cell.visible_edges = "B"
            cell.set_edgecolor("#cbd6cd")
            cell.set_linewidth(.6)
            cell.get_text().set_color(INK)
            if col == 0:
                cell.get_text().set_ha("left")
            if row in (0, len(fields)):
                cell.get_text().set_weight("bold")

        county = counties[selected]
        spend = county["spend"]
        spendText = "unavailable" if spend is None else f"\u0024{spend:,.2f}M"
        builds = county["builds"] if county["builds"] is not None else "—"
        costed = county["costed"] if county["costed"] is not None else "—"
        row = results.get(selected, {})
        if row.get("noi") is None:
            marketText = "Local annual room rate and occupancy pair unavailable"
        else:
            marketText = (f"Scenario occupancy {row['occupancy']:.1f}%   |   ADR ${row['rate']:,.2f} (2024 dollars)\n"
                          + textwrap.fill(f"{row['reportType']} · {row['market']} · {row['segment']}", width=58))
        evidence.set_text(selected + " County")
        evidenceText.set_text(f"2025 lodging spending   {spendText}\n"
                              f"Documented builds   {builds}   |   With costs   {costed}\n{marketText}")
        budgetBox.eventson = False
        try:
            budgetBox.set_val(f"{budgets[selected]:,}" if selected in budgets else "")
        finally:
            budgetBox.eventson = True
        budgetFeedback.set_text("Custom budget applied. Clear and press Enter to reset."
                                if selected in budgets else "Enter a whole-dollar amount and press Enter.")
        fig.canvas.draw_idle()

    def selectCounty(event):
        nonlocal selected, countyPicked
        if event.artist in patchNames and event.mouseevent.button == 1:
            toolbar = getattr(fig.canvas.manager, "toolbar", None)
            if toolbar is None or not toolbar.mode:
                selected = patchNames[event.artist]
                countyPicked = True
                refresh()

    def applyBudget(text):
        amount = text.strip().removeprefix("$").replace(",", "")
        if not amount:
            budgets.pop(selected, None)
        elif not amount.isascii() or not amount.isdigit() or len(amount) > 15 or int(amount) <= 0:
            budgetFeedback.set_text("Enter a positive whole-dollar amount.")
            fig.canvas.draw_idle()
            return
        else:
            budgets[selected] = int(amount)
        refresh()

    def printEvidence(event):
        if event.key not in ("e", "E") or budgetBox.capturekeystrokes or (roomRange and roomBox.capturekeystrokes):
            return
        records = counties[selected].get("costRecords", ())
        lines = [f"\n{selected} County | {len(records)} published cost records"]
        for record in records:
            lines.extend((f"  {record['hotel']} | {record['amount']} | {record['basis']}",
                          f"  {record['scope']}", f"  {record['source']}"))
        encoding = sys.stdout.encoding or "utf-8"
        print("\n".join(lines).encode(encoding, errors="backslashreplace").decode(encoding))

    budgetBox.on_submit(applyBudget)
    if roomRange:
        def changeRooms(text):
            nonlocal rooms, results
            raw = text.strip()
            valid = re.fullmatch(r"[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+", raw)
            digits = raw.replace(",", "").lstrip("0") or "0"
            count = int(digits) if valid and len(digits) <= len(str(high)) else 0
            if not low <= count <= high:
                roomFeedback.set_text(f"Enter a whole number from {low:,} to {high:,}.")
                fig.canvas.draw_idle()
                return
            if count != rooms:
                results = samples[count] if count in samples else resultsAt(year, count)
                rooms = count
                budgets.clear()
            roomFeedback.set_text(roomHint)
            refresh()

        def clickSize(event):
            if event.inaxes is trendAxis and event.button == 1 and event.xdata is not None:
                toolbar = getattr(fig.canvas.manager, "toolbar", None)
                if toolbar is None or not toolbar.mode:
                    roomBox.set_val(str(min(high, max(low, round(event.xdata)))))

        roomBox.on_submit(changeRooms)
        fig.canvas.mpl_connect("button_press_event", clickSize)
        fig.roomBox = roomBox
    if yearRange is not None:
        def changeYear(value):
            nonlocal year, results, samples, selected
            nextYear = int(value)
            if nextYear == year:
                return
            updated = resultsAt(nextYear, rooms)
            if roomRange:
                samples = rangeSamples(nextYear, updated)
            year, results = nextYear, updated
            if not countyPicked and results and selected not in results:
                selected = next(iter(results))
            refresh()

        yearSlider.on_changed(changeYear)
        fig.yearSlider = yearSlider
    fig.canvas.mpl_connect("pick_event", selectCounty)
    fig.canvas.mpl_connect("key_press_event", printEvidence)
    # Matplotlib widgets need a live reference for the lifetime of the figure.
    fig.budgetBox = budgetBox
    refresh()
    return fig
