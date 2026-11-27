"""Interactive Kentucky comparisons for hotel acquisitions and new construction."""

import json
import math
import re
from pathlib import Path
from textwrap import shorten

import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap, Normalize
from matplotlib.patches import PathPatch
from matplotlib.ticker import MaxNLocator
from matplotlib.widgets import Button, TextBox

from historyInfo.countyHistory import FIRST_YEAR, LAST_YEAR, countyScenario, printCountyEvidence
from historyInfo.countyPlot import INK, MISSING, MUTED, PAPER, countyPath, formatMoney


PROFIT = LinearSegmentedColormap.from_list("hotelProfit", ["#993d34", "#e4ab88", "#f8f5e8", "#92bb9d", "#116656"])
BID = LinearSegmentedColormap.from_list("hotelBid", ["#d7e7ee", "#277595"])


def statValue(value, metric):
    if value is None:
        return "No data"
    if metric == "occupancy":
        return f"{value:.1f}%"
    return f"${value:,.2f}"


def hasOperatingPair(market):
    return market.get("rateNominal") is not None and market.get("occupancy") is not None


def reportedStats(market):
    """All three metrics describe the same county, reporting year and hotel sample."""
    market = market or {}
    rate, occupancy = market.get("rateNominal"), market.get("occupancy")
    revpar = market.get("reportedRevpar")
    if revpar is None and hasOperatingPair(market):
        revpar = rate * occupancy / 100
    return {"occupancy": occupancy, "rate": rate, "revpar": revpar}


def observationYears(years):
    spans = []
    for year in years:
        if spans and spans[-1][1] + 1 == year:
            spans[-1][1] = year
        else:
            spans.append([year, year])
    return ", ".join(str(a) if a == b else f"{a}–{b}" for a, b in spans) or "None"


def reportLabel(observation, *, showSegment=True):
    names = {"star": "STAR", "str": "STR (report unspecified)", "owner": "Owner", "local": "Local report", "appraisal": "Appraisal"}
    category = names.get(observation.get("report_type"), observation.get("report_type", ""))
    segment = observation.get("segment") if showSegment else ""
    return " · ".join(s for s in (category, observation.get("market_name"), segment) if s)


def drawScale(axis, values, *, profit=False, metric="financial", missingLabel="Missing inputs"):
    """Display the scale for observed values, separately identifying unknown values."""
    axis.clear()
    axis.set_axis_off()
    known = [value for value in values if value is not None]
    if len(known) < len(values):
        start = .01 if not known else .74
        axis.text(start, .62, "■", color=MISSING, fontsize=13, va="center", transform=axis.transAxes)
        axis.text(start+.045, .62, missingLabel, color=MUTED, fontsize=8, va="center", transform=axis.transAxes)
    if not known:
        return lambda value: MISSING
    smallest, largest = min(known), max(known)
    if profit:
        bound = max(abs(smallest), abs(largest), 1)
        norm, cmap = Normalize(-bound, bound), PROFIT
    else:
        norm, cmap = Normalize(smallest, largest if largest > smallest else smallest + 1), BID
    def formatTick(amount):
        if metric != "financial":
            return statValue(amount, metric)
        return f"{amount / 1e6:+,.1f}M" if profit else f"${amount / 1e6:,.1f}M"

    if smallest == largest:
        color = cmap(norm(smallest)) if profit else BID(.6)
        axis.text(.01, .48, "■", fontsize=11, color=color, va="center", transform=axis.transAxes)
        formatted = formatMoney(smallest) if metric == "financial" else statValue(smallest, metric)
        axis.text(.05, .48, f"{formatted}  ·  {len(known)}/{len(values)} counties", fontsize=8.5,
                  color=INK, va="center", transform=axis.transAxes)
        return lambda value: MISSING if value is None else color
    axis.set(xlim=(0, 1), ylim=(0, 1))
    end = .67 if len(known) < len(values) else .97
    axis.imshow([list(range(128))], cmap=cmap, aspect="auto", extent=(.02, end, .60, .82))
    for x, value, align in ((.02, norm.vmin, "left"), (end, norm.vmax, "right")):
        axis.text(x, .43, formatTick(value),
                  size=8, va="top", ha=align, color=MUTED)
    if profit:
        axis.text((end+.02)/2, .43, "$0", size=8, va="top", ha="center", color=MUTED)
    return lambda value: MISSING if value is None else cmap(norm(value))


def plotHistoryComparison(counties, low, high, holdYears, *, endYear=LAST_YEAR):
    """Return a native Matplotlib figure; the caller controls when to show it."""
    with Path(__file__).with_name("kentuckyCounties.json").open(encoding="utf-8") as stream:
        geometry = json.load(stream)
    shapes, bounds = geometry["counties"], geometry["viewBox"]
    rooms = low
    selected = "Fayette" if "Fayette" in counties else next(iter(counties))
    strategy = "buy"
    financeStrategy = "buy"
    reportYear = endYear
    holdYears = min(holdYears, endYear - FIRST_YEAR + 1)
    reportChoices = {}
    marketChoices = {}
    offers = {}
    budgets = {}
    purchaseTerms = {}
    results = {}
    fig = plt.figure(figsize=(13.3, 8.7), facecolor=PAPER)
    fig.canvas.manager.set_window_title("Kentucky hotel investments")

    def label(x, y, words, size=9, *, bold=False, color=INK):
        return fig.text(x, y, words, fontsize=size, color=color, weight="bold" if bold else "normal",
                        va="center", parse_math=False)

    label(.043, .951, "Kentucky hotel investments", 22, bold=True)
    statsButton = Button(fig.add_axes([.52, .931, .14, .042]), "County stats", hovercolor="#548074")
    buyButton = Button(fig.add_axes([.674, .931, .14, .042]), "Buy existing", hovercolor="#548074")
    buildButton = Button(fig.add_axes([.828, .931, .14, .042]), "Build new", hovercolor="#548074")
    subtitle = label(.044, .910, "", 10, color=MUTED)
    openingTitle = label(.044, .862, "", 14, bold=True)
    openingCaption = label(.044, .831, "", 9, color=MUTED)
    holdTitle = label(.527, .862, "", 14, bold=True)
    holdCaption = label(.527, .831, "", 9, color=MUTED)
    leftMap = fig.add_axes([.039, .584, .45, .237])
    rightMap = fig.add_axes([.521, .584, .45, .237])
    leftScale = fig.add_axes([.043, .53, .445, .045])
    rightScale = fig.add_axes([.526, .53, .445, .045])
    patches = {}
    patchNames = {}
    for axis in (leftMap, rightMap):
        axis.set(xlim=(bounds[0]-6, bounds[0]+bounds[2]+6), ylim=(bounds[1]+bounds[3]+6, bounds[1]-6), aspect="equal")
        axis.set_axis_off()
    for name, county in counties.items():
        path = countyPath(shapes[county["fips"]]["path"])
        patches[name] = []
        for axis in (leftMap, rightMap):
            patch = PathPatch(path, picker=True, facecolor=MISSING, edgecolor="white", lw=.5, gid=county["fips"])
            axis.add_patch(patch)
            patches[name].append(patch)
            patchNames[patch] = name
    localDots = rightMap.scatter([], [], s=16, color=INK, edgecolors="white", linewidths=.6, zorder=3)
    for axis in (leftMap, rightMap):
        for name, offset in (("Jefferson", (-7, 6)), ("Fayette", (6, -6))):
            if name in counties:
                shape = shapes[counties[name]["fips"]]
                axis.annotate(name, (shape["x"], shape["y"]), xytext=offset, textcoords="offset points",
                              ha="left" if offset[0] > 0 else "right", size=7.5, color=INK,
                              bbox={"facecolor": PAPER, "edgecolor": "none", "alpha": .85, "pad": .8})

    tableTitle = label(.044, .491, "", 14, bold=True)
    details = fig.add_axes([.044, .255, .548, .216])
    detailTitle = label(.628, .491, "", 13, bold=True)
    marketButton = Button(fig.add_axes([.817, .475, .151, .034]), "Switch market",
                          color="#dfeae3", hovercolor="#c6dbcd")
    marketButton.label.set_fontsize(8.5)
    sources = label(.628, .438, "", 8.5)
    costLine = label(.044, .222, "", 8, color=MUTED)
    bottomTitle = label(.064, .183, "", 11, bold=True)
    trend = fig.add_axes([.086, .075, .497, .089])
    notes = [label(.044, .128, "", 9), label(.044, .1, "", 9)]

    captions = {}
    def textBox(x, y, width, title, initial):
        box = TextBox(fig.add_axes([x, y, width, .033]), "", initial, color="white", hovercolor="#e9f2ec")
        captions[box] = label(x, y+.045, title, 8.5, bold=True)
        return box

    countyBox = textBox(.628, .341, .146, "County name", selected)
    holdBox = textBox(.792, .341, .073, "Hold years", str(holdYears))
    yearBox = textBox(.883, .341, .087, "Ending year", str(reportYear))
    def reportControl(x, y, text):
        button = Button(fig.add_axes([x, y, .166, .039]), text, color="#dfeae3", hovercolor="#c6dbcd")
        button.label.set_fontsize(8.5)
        return button

    reportButton = reportControl(.628, .258, "Next report this year")
    benchmarkButton = reportControl(.803, .258, "Browse STAR/STR reports")
    benchmarkCountyButton = reportControl(.628, .190, "Next STAR/STR county")
    replayButton = reportControl(.803, .190, "Replay this market for 1 year")
    offerBox = textBox(.628, .261, .155, "Opening offer per room ($)", "")
    budgetBox = textBox(.803, .261, .167, "County opening budget ($)", "")
    purchaseBox = textBox(.628, .261, .155, "Whole-hotel purchase price ($)", "")
    renovationBox = textBox(.803, .261, .167, "Total renovation budget ($)", "")
    feesBox = textBox(.628, .190, .155, "Total buyer closing costs ($)", "")
    closureBox = textBox(.803, .190, .167, "Months closed for renovation", "")
    buyFields = {"purchasePrice": purchaseBox, "renovationBudget": renovationBox,
                 "acquisitionCosts": feesBox, "closureMonths": closureBox}
    roomBox = None
    if low < high:
        roomBox = textBox(.628, .118, .155, f"Rooms ({low:,}–{high:,})", str(rooms))
    buttonX = .803 if roomBox else .628
    evidenceButton = Button(fig.add_axes([buttonX, .118, .167, .037]), "Sources & financials (E)",
                            color="#dfeae3", hovercolor="#c6dbcd")
    evidenceButton.label.set_fontsize(8.5)
    message = label(.628, .089, "", 8, color="#884434")
    controlHint = label(.628, .061, "", 8, color=MUTED)
    footer = label(.044, .022, "", 8, color=MUTED)

    def setBox(box, text):
        if box.text == text:
            return
        box.eventson = False
        try:
            box.set_val(text)
        finally:
            box.eventson = True

    def marketIdFor(name):
        return marketChoices.get(name, counties[name].get("defaultMarket"))

    def marketSeries(name):
        return counties[name].get("marketHistory", {}).get(marketIdFor(name), {})

    def recalculate():
        results.clear()
        results.update({name: countyScenario(county, rooms, holdYears, endYear=reportYear,
                                             marketId=marketIdFor(name), offerPerRoom=offers.get(name),
                                             openingBudget=budgets.get(name), **purchaseTerms.get((name, rooms), {}))
                        for name, county in counties.items()})

    def chosenReport(name, year):
        annual = counties[name]["annual"].get(year, {})
        records = annual.get("observations") or [annual]
        return records[reportChoices.get((name, year), 0)]

    def drawTrend(names):
        trend.clear()
        trend.set_facecolor(PAPER)
        profitKey = "buyProfit" if strategy == "buy" else "holdProfit"
        for name, color in zip(names, ("#17665b", "#934829")):
            endpoints = [countyScenario(counties[name], n, holdYears, endYear=reportYear,
                                        marketId=marketIdFor(name))[profitKey] for n in (low, high)]
            if None not in endpoints:
                trend.plot((low, high), [v / 1e6 for v in endpoints], color=color, lw=1.6, label=name)
            active = results[name][profitKey]
            if active is not None:
                custom = bool(purchaseTerms.get((name, rooms))) if strategy == "buy" else name in budgets
                trend.plot(rooms, active / 1e6, marker="D" if custom else "o", color=color, markersize=4, clip_on=False)
        trend.axvline(rooms, ls=":", lw=.7, color=MUTED)
        trend.set(xlim=(low, high), ylabel="USD millions")
        trend.yaxis.label.set_size(8)
        trend.tick_params(labelsize=7)
        trend.grid(axis="y", lw=.45, alpha=.5)
        trend.xaxis.set_major_locator(MaxNLocator(nbins=6, integer=True))
        trend.yaxis.set_major_locator(MaxNLocator(nbins=3))
        if trend.get_legend_handles_labels()[0]:
            trend.legend(loc="best", framealpha=.8, fontsize=7, ncol=2)
        else:
            trend.text(.5, .5, "County inputs insufficient for a profit estimate", transform=trend.transAxes,
                       color=MUTED, ha="center", va="center", fontsize=8)

    def drawOccupancyTrend(names):
        trend.clear()
        trend.set_facecolor(PAPER)
        years = range(FIRST_YEAR, LAST_YEAR+1)
        for name, color in zip(names, ("#17665b", "#934829")):
            key = chosenReport(name, reportYear).get("market_id")
            if not key:
                continue
            localSeries = {year: record["occupancy"] for year, annual in counties[name]["annual"].items()
                           for record in annual["observations"] if record["market_id"] == key}
            values = [localSeries.get(year) for year in years]
            if any(value is not None for value in values):
                trend.plot(years, [math.nan if value is None else value for value in values],
                           color=color, marker="o", markersize=4, linestyle="none", label=name)
        trend.axvline(reportYear, ls=":", lw=.7, color=MUTED)
        trend.set(xlim=(FIRST_YEAR, LAST_YEAR), ylim=(0, 100), ylabel="% occupied")
        trend.xaxis.set_major_locator(MaxNLocator(nbins=6, integer=True))
        trend.ticklabel_format(axis="x", useOffset=False)
        trend.yaxis.set_major_locator(MaxNLocator(nbins=3))
        trend.yaxis.label.set_size(8)
        trend.tick_params(labelsize=7)
        trend.grid(axis="y", lw=.45, alpha=.5)
        if trend.get_legend_handles_labels()[0]:
            trend.legend(loc="best", framealpha=.8, fontsize=7, ncol=2)
        else:
            trend.text(.5, .5, "No reported occupancy for these counties", transform=trend.transAxes,
                       color=MUTED, ha="center", va="center", fontsize=8)

    def refresh():
        buying = strategy == "buy"
        stats = strategy == "stats"
        rightKey = "buyProfit" if buying else "holdProfit"
        firstHoldYear = reportYear - holdYears + 1
        period = str(reportYear) if firstHoldYear == reportYear else f"{firstHoldYear}–{reportYear}"
        subtitle.set_text(f"{len(counties)} Kentucky counties   |   {rooms:,} rooms   |   {period} operating replay   |   2024 dollars   |   One in-county STAR/STR market per hotel scenario")
        footer.set_text("Pre-tax, unlevered and undiscounted. Resale uses in-county sales from the full 2016–26 study in 2024 dollars. Press Enter to apply an input.")
        yearsText = f"{holdYears} {'year' if holdYears == 1 else 'years'}"
        if stats:
            subtitle.set_text(f"{len(counties)} counties   |   {reportYear} county reports and in-county hotel samples   |   ADR and RevPAR in {reportYear} dollars")
            footer.set_text("Occupancy is the share of available room nights sold. ADR is average daily room rate. RevPAR is room revenue per available room. Click Sources & financials for the selected report.")
            openingTitle.set_text(f"Hotel occupancy · {reportYear}")
            holdTitle.set_text(f"Average daily room rate · {reportYear}")
            byCounty = {name: reportedStats(chosenReport(name, reportYear)) for name in counties}
            leftValues = {name: v["occupancy"] for name, v in byCounty.items()}
            rightValues = {name: v["rate"] for name, v in byCounty.items()}
            openingCaption.set_text(f"{sum(v is not None for v in leftValues.values())} counties with occupancy in the reports shown")
            holdCaption.set_text(f"{sum(v is not None for v in rightValues.values())} counties with room rates in the reports shown")
            leftColor = drawScale(leftScale, list(leftValues.values()), metric="occupancy", missingLabel="No report")
            rightColor = drawScale(rightScale, list(rightValues.values()), metric="rate", missingLabel="No report")
            tableTitle.set_text(f"County hotel performance · {reportYear}")
        elif buying:
            leftKey = "maxPurchase"
            openingTitle.set_text("Break-even purchase price")
            openingCaption.set_text("A negative price shows the shortfall if the property were acquired for $0")
            holdTitle.set_text(f"Buy, operate {yearsText} and resell · pre-tax profit")
            tableTitle.set_text("Existing hotel purchase and resale")
            fields = (("Purchase price", "purchase"), ("Total acquisition investment", "buyBasis"),
                      ("Operating income during hold", "buyNoi"), ("Gross operating resale", "exit"),
                      ("Break-even resale price", "buyBreakEven"), ("Break-even purchase price", "maxPurchase"),
                      ("Buy-and-resell profit", "buyProfit"))
        else:
            leftKey = "openingProfit" if offers else "breakEven"
            openingTitle.set_text("Sell at opening · pre-tax profit" if offers else "Sell at opening · break-even bid")
            openingCaption.set_text("Counties with an entered offer per room" if offers else
                                    "Gross bid required to recover the assumed opening budget after 2% selling costs")
            holdTitle.set_text(f"Build, operate {yearsText} and sell · pre-tax profit")
            tableTitle.set_text("New hotel development and sale")
            fields = (("Opening budget", "atOpening"), ("Opening break-even bid", "breakEven"),
                      ("Profit at opening offer", "openingProfit"), ("Cumulative operating income", "totalNoi"),
                      ("Gross operating resale", "exit"), ("Hold-and-sell profit", "holdProfit"))
        localDots.set_visible(not stats)
        if not stats:
            measured = [shapes[c["fips"]] for name, c in counties.items() if any(
                firstHoldYear <= year <= reportYear and hasOperatingPair(m)
                for year, m in marketSeries(name).items())]
            localDots.set_offsets([(shape["x"], shape["y"]) for shape in measured] or [(math.nan, math.nan)])
            countyCount = "1 county has" if len(measured) == 1 else f"{len(measured)} counties have"
            holdCaption.set_text(f"● {countyCount} paired STAR/STR market data during this hold")
            leftValues = {name: row[leftKey] for name, row in results.items()}
            rightValues = {name: row[rightKey] for name, row in results.items()}
            leftColor = drawScale(leftScale, list(leftValues.values()), profit=leftKey == "openingProfit")
            rightColor = drawScale(rightScale, list(rightValues.values()), profit=True)
        for name, (left, right) in patches.items():
            left.set_facecolor(leftColor(leftValues[name]))
            right.set_facecolor(rightColor(rightValues[name]))
            for patch in (left, right):
                patch.set_edgecolor(INK if name == selected else "white")
                patch.set_linewidth(1.8 if name == selected else .5)
                patch.set_zorder(2 if name == selected else 1)
        other = "Fayette" if selected == "Jefferson" else selected
        names = list(dict.fromkeys(name for name in ("Jefferson", other, selected) if name in counties))
        if stats:
            data = [[title] + [statValue(byCounty[n][key], key) for n in names] for title, key in (
                ("Occupancy", "occupancy"), ("Average daily rate (ADR)", "rate"), ("Revenue per available room", "revpar"))]
            data.append(["Years with paired hotel data"] + [str(sum(
                any(hasOperatingPair(obs) for obs in m.get("observations", [m])) for m in counties[n]["annual"].values()))
                + f"/{LAST_YEAR-FIRST_YEAR+1}" for n in names])
            data.append(["Operating sale comparables"] + [str(len(counties[n]["comps"]["peers"])) for n in names])
            data.append(["Candidate hotel sites (directory)"] + [str(counties[n]["sites"]) if counties[n].get("sites") is not None
                                                               else "No data" for n in names])
            data.append(["Hotel/motel establishments (2023)"] + [str(counties[n]["establishments"]) if counties[n].get("establishments") is not None
                                                                 else "No data" for n in names])
        else:
            data = [[title] + [formatMoney(results[n][key]) for n in names] for title, key in fields]
        details.clear()
        details.set_axis_off()
        table = details.table(cellText=data,
                              colLabels=[""] + ["Louisville / Jefferson" if n == "Jefferson" else n+" County" for n in names],
                              cellLoc="right", colLoc="right", bbox=(0,0,1,1))
        table.auto_set_font_size(False)
        table.set_fontsize(9)
        for (r,c), cell in table.get_celld().items():
            cell.visible_edges = "B"
            cell.set_edgecolor("#cbd6cd")
            cell.set_linewidth(.6)
            cell.get_text().set_color(INK)
            if c == 0:
                cell.get_text().set_ha("left")
            if r == 0 or (not stats and r == len(data)):
                cell.get_text().set_weight("bold")
        county = counties[selected]
        comp = county["comps"]
        detailTitle.set_text(selected + " County")
        setBox(countyBox, selected)
        setBox(yearBox, str(reportYear))
        setBox(holdBox, str(holdYears))
        captions[yearBox].set_text("Report year" if stats else "Ending year")
        availableYears = sorted(county["annual"])
        if stats:
            marketButton.ax.set_visible(False)
            market = chosenReport(selected, reportYear)
            scope = market.get("scope") or "No hotel observations for this county and year"
            count = len(county["annual"].get(reportYear, {}).get("observations", []))
            index = reportChoices.get((selected, reportYear), 0) + 1
            prefix = f"Report {index}/{count} · " if count > 1 else ""
            reportButton.ax.set_visible(count > 1)
            benchmarkButton.ax.set_visible(bool(county.get("markets")))
            benchmarkCountyButton.ax.set_visible(any(c.get("markets") for c in counties.values()))
            replayButton.ax.set_visible(market.get("market_id") in county.get("markets", {})
                                        and hasOperatingPair(market))
            sourceLabel = reportLabel(market, showSegment=False)
            sourceLines = [prefix + sourceLabel, market.get("segment"), scope,
                           f"Years with observations: {observationYears(availableYears)}"]
            sources.set_text("\n".join(shorten(line, width=69, placeholder="…") for line in sourceLines if line))
            bottomTitle.set_text("Occupancy over time for each displayed hotel market")
            costLine.set_text("RevPAR uses the published figure when available, otherwise ADR × occupancy from the same report.")
            controlHint.set_text(f"Type a year ({FIRST_YEAR}–{LAST_YEAR}) or click the trend. E lists every report.")
            drawOccupancyTrend(names)
            fig.canvas.draw_idle()
            return
        eligible = list(county.get("markets", {}))
        chosenId = marketIdFor(selected)
        marketButton.ax.set_visible(bool(eligible) and (len(eligible) > 1 or chosenId is None))
        if chosenId in eligible:
            marketButton.label.set_text(f"Switch market  ({eligible.index(chosenId)+1}/{len(eligible)})")
        else:
            marketButton.label.set_text("Choose local market")
        marketName = county.get("markets", {}).get(chosenId)
        series = marketSeries(selected)
        observedYears = [y for y in series if firstHoldYear <= y <= reportYear]
        marketYears = sorted(y for y, m in series.items() if hasOperatingPair(m))
        paired = [y for y in marketYears if firstHoldYear <= y <= reportYear]
        headline = "No paired observations in this hold" if marketName else (
            "Choose a local STAR/STR market" if eligible else "No eligible county STAR/STR market")
        scopeLine = shorten(marketName, width=68, placeholder="…") + "\n" if marketName else ""
        if observedYears:
            latestYear = max(observedYears)
            observed = series[latestYear]
            values = reportedStats(observed)
            headline = (f"{latestYear} nominal · occupancy {statValue(values['occupancy'], 'occupancy')}  |  "
                        f"ADR {statValue(values['rate'], 'rate')}  |  RevPAR {statValue(values['revpar'], 'rate')}")
            labelText = reportLabel(observed, showSegment=False) or marketName or observed.get("scope") or "County hotel report"
            scopeLine = shorten(labelText, width=67, placeholder="…") + "\n"
            if observed.get("segment"):
                scopeLine += shorten(observed["segment"], width=67, placeholder="…") + "\n"
        coverage = f"{len(paired)}/{holdYears} required market years · {len(comp['peers'])} local sale comparables"
        yearsHint = f"\nPaired market data: {observationYears(marketYears)}" if marketName and len(paired) < holdYears else ""
        sources.set_text(f"{scopeLine}{headline}\n{coverage}{yearsHint}")
        if buying:
            terms = purchaseTerms.get((selected, rooms), {})
            if comp.get("perRoom") is None:
                costLine.set_text(f"No comparable operating resale value for {selected} County. A purchase price can still be entered.")
            elif "purchasePrice" in terms:
                costLine.set_text("The purchase uses your whole-hotel price. Resale uses this county’s comparable sales.")
            else:
                costLine.set_text("Default purchase and resale use the same county comparable-sale value in 2024 dollars.")
            for key, box in buyFields.items():
                value = terms.get(key)
                display = f"{value:,}" if value is not None else ("" if key == "purchasePrice" else "0")
                setBox(box, display)
            controlHint.set_text("Clear a field to reset. Purchase terms apply to this county and room count.")
            bottomTitle.set_text("Buy-and-resell profit across the room range" if low < high else "Acquisition assumptions")
            if low == high:
                notes[0].set_text("Renovation and buyer closing costs default to $0. The hotel starts open.")
                notes[1].set_text("First-year closure reduces nights sold. Fixed operating expenses continue.")
        else:
            budget = results[selected]["budget"]
            costLine.set_text("Prototype allowances  ·  Hard " + formatMoney(budget["hard"]) +
                              "    Soft " + formatMoney(budget["soft"]) + "    FF&E " + formatMoney(budget["ffe"]))
            controlHint.set_text("Clear a dollar field to reset. Changing room count clears county build budgets.")
            bottomTitle.set_text("Hold-and-sell profit across the room range" if low < high else "Development assumptions")
            if low == high:
                notes[0].set_text("The opening budget uses national limited-service costs per room and a site allowance.")
                notes[1].set_text("The model adds a separate net stabilization allowance for the operating strategy.")
        setBox(offerBox, f"{offers[selected]:,.2f}".rstrip("0").rstrip(".") if selected in offers else "")
        setBox(budgetBox, f"{budgets[selected]:,}" if selected in budgets else "")
        if low < high:
            drawTrend(names)
        fig.canvas.draw_idle()

    def selectCounty(value):
        nonlocal selected
        normalized = value.strip().casefold().removesuffix(" county")
        if normalized == "louisville":
            normalized = "jefferson"
        name = next((n for n in counties if n.casefold()==normalized or counties[n]["fips"]==normalized), None)
        if name is None:
            message.set_text("Enter a Kentucky county name or its five-digit FIPS code.")
            fig.canvas.draw_idle()
            return
        selected = name
        message.set_text("")
        refresh()

    def setStrategy(name):
        nonlocal strategy, financeStrategy
        strategy = name
        if strategy != "stats":
            financeStrategy = strategy
        buying = strategy == "buy"
        stats = strategy == "stats"
        controls = [(offerBox, strategy == "build"), (budgetBox, strategy == "build"),
                    (holdBox, not stats)] + [(box, buying) for box in buyFields.values()]
        if roomBox:
            controls.append((roomBox, not stats))
        for box, visible in controls:
            if not visible and box.capturekeystrokes:
                box.stop_typing()
            box.ax.set_visible(visible)
            captions[box].set_visible(visible)
        for button in (reportButton, benchmarkButton, benchmarkCountyButton, replayButton):
            button.ax.set_visible(False)
        trend.set_visible(stats or low < high)
        for note in notes:
            note.set_visible(not stats and low == high)
        for button, active in ((buyButton, buying), (buildButton, strategy == "build"), (statsButton, stats)):
            button.color = INK if active else "#e3eae3"
            button.hovercolor = "#385e52" if active else "#c6dbcd"
            button.ax.set_facecolor(button.color)
            button.label.set_color("white" if active else INK)
            button.label.set_weight("bold" if active else "normal")
        message.set_text("")
        refresh()

    def applyPurchaseTerm(field, text):
        raw = text.strip()
        value = None
        if raw:
            if field == "closureMonths":
                if not re.fullmatch(r"[0-9]{1,2}", raw) or int(raw) > 12:
                    message.set_text("Enter 0 through 12 whole months closed at acquisition.")
                    fig.canvas.draw_idle()
                    return
                value = int(raw)
            else:
                try:
                    value = float(raw.removeprefix("$").replace(",", ""))
                except ValueError:
                    value = None
                if value is None or not math.isfinite(value) or value < 0:
                    message.set_text("Enter a nonnegative dollar amount or clear the field.")
                    fig.canvas.draw_idle()
                    return
        terms = purchaseTerms.setdefault((selected, rooms), {})
        if value is None or (value == 0 and field != "purchasePrice"):
            terms.pop(field, None)
        else:
            terms[field] = value
        if not terms:
            purchaseTerms.pop((selected, rooms), None)
        message.set_text("")
        recalculate()
        refresh()

    def applySetting(field, text):
        nonlocal rooms, holdYears
        raw = text.strip()
        if field in ("rooms", "years"):
            start, stop = (low, high) if field == "rooms" else (1, reportYear-FIRST_YEAR+1)
            if not re.fullmatch(r"[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+", raw):
                value = None
            else:
                digits = raw.replace(",","").lstrip("0") or "0"
                value = int(digits) if len(digits) <= len(str(stop)) else None
            if value is None or not start <= value <= stop:
                message.set_text(f"Enter a whole number from {start:,} to {stop:,}.")
                fig.canvas.draw_idle()
                return
            if field == "years":
                holdYears = value
            elif rooms != value:
                rooms = value
                budgets.clear()
        else:
            value = None
            if raw:
                try:
                    value = float(raw.removeprefix("$").replace(",", ""))
                except ValueError:
                    value = None
                if value is None or not math.isfinite(value) or value <= 0:
                    message.set_text("Enter a positive dollar amount or clear the field.")
                    fig.canvas.draw_idle()
                    return
            if field == "offer":
                if value is None:
                    offers.pop(selected, None)
                else:
                    offers[selected] = value
            elif value is None:
                budgets.pop(selected, None)
            else:
                budgets[selected] = value
        message.set_text("")
        recalculate()
        refresh()

    def clickCounty(event):
        name = patchNames.get(event.artist)
        toolbar = getattr(fig.canvas.manager, "toolbar", None)
        if name is not None and event.mouseevent.button == 1 and not getattr(toolbar, "mode", None):
            selectCounty(name)

    def clickSize(event):
        toolbar = getattr(fig.canvas.manager, "toolbar", None)
        if event.inaxes is trend and event.xdata is not None and event.button == 1 and not getattr(toolbar, "mode", None):
            if strategy == "stats":
                yearBox.set_val(str(max(FIRST_YEAR, min(LAST_YEAR, round(event.xdata)))))
            elif roomBox:
                roomBox.set_val(str(max(low, min(high, round(event.xdata)))))

    def selectYear(text):
        nonlocal reportYear, holdYears
        digits = text.strip()
        if not re.fullmatch(r"[0-9]{4}", digits) or not FIRST_YEAR <= int(digits) <= LAST_YEAR:
            message.set_text(f"Enter a reporting year from {FIRST_YEAR} through {LAST_YEAR}.")
            fig.canvas.draw_idle()
            return
        reportYear = int(digits)
        previousHold = holdYears
        holdYears = min(holdYears, reportYear - FIRST_YEAR + 1)
        message.set_text(f"Hold shortened to {holdYears} to stay within the study." if previousHold != holdYears else "")
        recalculate()
        refresh()

    def nextReport(event):
        key = (selected, reportYear)
        reports = counties[selected]["annual"].get(reportYear, {}).get("observations", [])
        if reports:
            reportChoices[key] = (reportChoices.get(key, 0) + 1) % len(reports)
            refresh()

    def browseBenchmarks(name, *, first=False):
        nonlocal selected
        selected = name
        county = counties[name]
        available = [(year, index) for year in sorted(county["annual"], reverse=True)
                     for index, row in enumerate(county["annual"][year].get("observations", []))
                     if row.get("market_id") in county.get("markets", {})]
        if available:
            current = (reportYear, reportChoices.get((name, reportYear), 0))
            index = available.index(current) + 1 if current in available and not first else 0
            year, reportIndex = available[index % len(available)]
            reportChoices[(name, year)] = reportIndex
            selectYear(str(year))

    def nextBenchmarkCounty(event):
        names = sorted(n for n, county in counties.items() if county.get("markets"))
        if names:
            nextName = next((name for name in names if name > selected), names[0])
            browseBenchmarks(nextName, first=True)

    def replayReport(event):
        nonlocal holdYears
        row = chosenReport(selected, reportYear)
        key = row.get("market_id")
        if key in counties[selected].get("markets", {}) and hasOperatingPair(row):
            marketChoices[selected] = key
            holdYears = 1
            recalculate()
            setStrategy(financeStrategy)

    def nextMarket(event):
        choices = list(counties[selected].get("markets", {}))
        if choices:
            selection = marketIdFor(selected)
            index = choices.index(selection) if selection in choices else -1
            marketChoices[selected] = choices[(index + 1) % len(choices)]
            recalculate()
            refresh()

    def showEvidence(event=None):
        county = counties[selected]
        if strategy != "stats":
            printCountyEvidence(selected, county, rooms, holdYears, results[selected])
            return
        market = county["annual"].get(reportYear, {})
        print(f"\n{selected} County hotel statistics · {reportYear}")
        if not market:
            print("  No local hotel report available for this county and year.")
            return
        for index, observation in enumerate(market.get("observations", [market])):
            values = reportedStats(observation)
            current = " [shown on map]" if index == reportChoices.get((selected, reportYear), 0) else ""
            print("  " + observation.get("scope", "County hotel report") + current)
            if reportLabel(observation):
                print("    " + reportLabel(observation))
            print(f"    Geographic coverage: {observation['geography_evidence']}")
            print(f"    Source attribution: {observation['source_basis']}")
            print(f"    Occupancy {statValue(values['occupancy'], 'occupancy')} | ADR {statValue(values['rate'], 'rate')} | "
                  f"RevPAR {statValue(values['revpar'], 'rate')} in {reportYear} dollars")
            if values["revpar"] is not None:
                print("    RevPAR published by the source." if observation.get("reportedRevpar") is not None
                      else "    RevPAR calculated from ADR and occupancy in this report.")
            for source in dict.fromkeys(observation.get(field) for field in ("rate_source", "occupancy_source", "source")):
                if source:
                    print("    " + source)

    def keyPress(event):
        boxes = (countyBox, holdBox, yearBox, offerBox, budgetBox, roomBox, *buyFields.values())
        if event.key in ("E","e") and not any(box.capturekeystrokes for box in boxes if box is not None):
            showEvidence()

    countyBox.on_submit(selectCounty)
    holdBox.on_submit(lambda value: applySetting("years", value))
    yearBox.on_submit(selectYear)
    reportButton.on_clicked(nextReport)
    benchmarkButton.on_clicked(lambda event: browseBenchmarks(selected))
    benchmarkCountyButton.on_clicked(nextBenchmarkCounty)
    replayButton.on_clicked(replayReport)
    marketButton.on_clicked(nextMarket)
    offerBox.on_submit(lambda value: applySetting("offer", value))
    budgetBox.on_submit(lambda value: applySetting("budget", value))
    for field, box in buyFields.items():
        box.on_submit(lambda value, field=field: applyPurchaseTerm(field, value))
    if roomBox:
        roomBox.on_submit(lambda value: applySetting("rooms", value))
    fig.canvas.mpl_connect("pick_event", clickCounty)
    fig.canvas.mpl_connect("button_press_event", clickSize)
    fig.canvas.mpl_connect("key_press_event", keyPress)
    evidenceButton.on_clicked(showEvidence)
    buyButton.on_clicked(lambda event: setStrategy("buy"))
    buildButton.on_clicked(lambda event: setStrategy("build"))
    statsButton.on_clicked(lambda event: setStrategy("stats"))
    fig.roomBox, fig.holdBox, fig.offerBox, fig.budgetBox = roomBox, holdBox, offerBox, budgetBox
    fig.countyBox, fig.evidenceButton = countyBox, evidenceButton
    fig.purchaseBox, fig.renovationBox, fig.feesBox, fig.closureBox = purchaseBox, renovationBox, feesBox, closureBox
    fig.buyButton, fig.buildButton = buyButton, buildButton
    fig.statsButton, fig.yearBox, fig.reportButton = statsButton, yearBox, reportButton
    fig.marketButton = marketButton
    fig.benchmarkButton, fig.benchmarkCountyButton, fig.replayButton = benchmarkButton, benchmarkCountyButton, replayButton
    recalculate()
    setStrategy(strategy)
    return fig
