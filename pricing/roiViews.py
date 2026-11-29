"""Display owner projections and draw the Kentucky county map with native Tk widgets."""

from collections import Counter
from datetime import date
import json
from pathlib import Path
import re
import tkinter as tk
from tkinter import ttk


def dollars(amount):
    return "Unavailable" if amount is None else f"{'-' if amount < 0 else ''}${abs(amount):,.0f}"


def parseRooms(text):
    match = re.fullmatch(r"\s*([1-9][0-9]*)\s*(?:[-–—]\s*([1-9][0-9]*)\s*)?", text.replace(",", ""))
    if not match:
        raise ValueError("Enter a positive room count or inclusive range such as 50–85.")
    low, high = int(match[1]), int(match[2] or match[1])
    if low > high:
        raise ValueError("The room range must run from smaller to larger.")
    return low, high


def percent(value):
    return "Unavailable" if value is None else f"{value:,.2f}%"


def titleWords(key):
    labels = {
        "ffe": "Furniture, fixtures and equipment",
        "initialFranchiseFee": "Initial franchise fee",
        "franchise": "Recurring franchise fee",
        "noiAfterReserve": "Operating income after reserve",
        "allInBudget": "All-in project budget",
        "otherOperating": "Other operating expenses",
        "operations": "Hotel operations (payroll and room supplies)",
        "admin": "Administration",
        "marketing": "Local sales and marketing",
        "repairs": "Repairs and maintenance",
    }
    return labels.get(key, re.sub(r"(?<=[a-z])(?=[A-Z])", " ", key).capitalize())


def roiReport(r):
    lines = [
        f"Year-one pre-tax cash after debt service    {dollars(r['cashAfterDebt'])}",
        f"Project cost    {dollars(r['totalCost'])}    |    Owner equity ({r['ownerEquityPct']:g}%)    {dollars(r['equity'])}",
    ]
    if r["openingLoan"]:
        lines.append(f"Opening loan    {dollars(r['openingLoan'])}")
        if r.get("treasuryRate") is not None and not r.get("loanRateIsOverride"):
            dated = f" on {r['treasuryDate']}" if r.get("treasuryDate") else ""
            lines.append(
                f"Loan rate    {r['loanRate']:.2f}% = {r['treasuryRate']:.2f}% "
                f"10-year Treasury{dated} + 2 percentage points"
            )
        else:
            lines.append(f"Loan rate    {r['loanRate']:g}% entered for this project")
        lines.append(
            f"Monthly principal and interest    ${r['monthlyLoanPayment']:,.2f} "
            f"(payments spread over {r['loanYears']} years)"
        )
        if r["firstBalloonYear"] is not None:
            lines.append(
                f"First balloon due at the end of {r['firstBalloonYear']} "
                f"(year {r['balloonYears']})    {dollars(r['firstBalloonAmount'])}"
            )
            if r["firstBalloonYear"] > r["years"][-1]["year"]:
                lines.append("The planned sale pays off the outstanding loan before this balloon comes due.")
        elif r["balloonYears"]:
            lines.append("The regular payments pay off the loan by its first balloon date.")
        else:
            lines.append("Regular payments continue through the amortization term.")
        for event in r["balloonEvents"]:
            if event["action"] == "sale":
                lines.append(
                    f"End of {event['year']}    {dollars(event['amount'])} balloon paid from sale proceeds."
                )
            else:
                lines.append(
                    f"End of {event['year']}    Refinance {dollars(event['amount'])} at "
                    f"{event['rate']:g}%. New monthly payment ${event['monthlyPayment']:,.2f}."
                )
        if any(event["action"] == "refinance" for event in r["balloonEvents"]):
            lines.append(
                "The projection assumes the lender refinances the outstanding balance. "
                "It keeps the original payoff date and assumes zero refinancing fees and cash-out."
            )
    if r["remainingBudget"] is not None:
        lines.append(f"Project budget available after land    {dollars(r['remainingBudget'])}")
    if r["openingProfit"] is not None:
        lines.append(f"Profit from selling at opening at your offer    {dollars(r['openingProfit'])}")
    sale = r["exitValues"][9.5]
    lastYear = r["years"][-1]["year"]
    lines.extend(
        [
            "",
            f"Hold and sell at the end of {lastYear} · 9.5% exit cap",
            f"  {lastYear + 1} operating income after reserve    {dollars(r['terminalNoi'])}",
            f"  Gross projected sale price    {dollars(sale['gross'])}",
            f"  Less selling expenses at {r['saleCostPct']:g}%    {dollars(sale['sellingCosts'])}",
            f"  Less remaining loan payoff    {dollars(r['exitDebt'])}",
            f"  Net sale proceeds to owner    {dollars(sale['net'])}",
            f"  Plus cumulative operating cash after debt payments    {dollars(r['cashTotal'])}",
            f"  Less initial owner equity    {dollars(r['equity'])}",
            f"  Hold-and-sell profit before income tax    {dollars(sale['profit'])}",
        ]
    )
    if r["breakEvenGross"] is None:
        lines.append(
            "  Selling costs absorb the entire sale price. No gross price recovers the remaining investment."
        )
    else:
        lines.append(f"  Gross sale price needed to break even    {dollars(r['breakEvenGross'])}")
    if r["exitReason"]:
        lines.append("  " + r["exitReason"])
    lines.extend(["", "Project costs"])
    lines.extend(f"  {titleWords(key)}    {dollars(value)}" for key, value in r["costs"].items())
    lines.extend(["", "Annual operating expenses"])
    rates = r.get("expenseRates", {})
    for key, value in r["expenses"].items():
        rateText = f"    ({rates[key]:g}% of total sales)" if key in rates else ""
        if key == "franchise":
            rateText = f"    ({rates[key]:g}% × {dollars(r['totalRevenue'])} total revenue)"
        lines.append(f"  {titleWords(key)}    {dollars(value)}{rateText}")
    if rates:
        lines.append(
            "  Total sales include room revenue and other income. Expense rates are editable planning assumptions."
        )
    lines.extend(["", "First operating year"])
    for label, key in (
        ("Room revenue", "roomRevenue"),
        ("Other income", "otherIncome"),
        ("Total revenue", "totalRevenue"),
        ("Operating income before reserve", "noiBeforeReserve"),
        ("Replacement reserve", "reserve"),
        ("Operating income after reserve", "noiAfterReserve"),
        ("Loan interest", "interest"),
        ("Principal repaid", "principal"),
        ("Book depreciation", "depreciation"),
        ("Pre-tax accounting profit", "accountingProfit"),
    ):
        lines.append(f"  {label}    {dollars(r[key])}")
    if r["depreciation"] is not None:
        lines.append(
            f"  Book profit = {dollars(r['noiBeforeReserve'])} operating income before reserve "
            f"− {dollars(r['interest'])} interest − {dollars(r['depreciation'])} depreciation."
        )
    lines.append(
        f"  Cash after debt = {dollars(r['noiAfterReserve'])} operating income after reserve "
        f"− {dollars(r['interest'])} interest − {dollars(r['principal'])} loan principal."
    )
    if r.get("guestTaxes"):
        taxes = r["guestTaxes"]
        lines.extend(
            [
                "Guest taxes collected and remitted (outside operating income)",
                f"  State lodging {dollars(taxes['stateLodging'])} · local lodging {dollars(taxes['localLodging'])} · sales tax {dollars(taxes['salesTax'])}",
            ]
        )
    if r["accountingProfit"] is None:
        lines.append("  Enter building and equipment bases to calculate depreciation and accounting profit.")
    lines.extend(["", "Owner projection by month    |    Occupancy    |    Daily rate    |    Room revenue"])
    import calendar

    for m in r["months"]:
        if not m["availableNights"]:
            lines.append(f"  {calendar.month_abbr[m['month']]}    Closed    $0 room revenue")
            continue
        lines.append(
            f"  {calendar.month_abbr[m['month']]}    {m['occupancy']:.1f}%    ${m['adr']:,.2f}    {dollars(m['roomRevenue'])}"
        )
    lines.extend(["", "Annual cash flow after debt    |    Cash-on-cash return    |    Loan balance"])
    for y in r["years"]:
        lines.append(
            f"  {y['year']}    {dollars(y['cashAfterDebt'])}    {percent(y['cashOnCash'])}    {dollars(y['loanBalance'])}"
        )
    lines.extend(
        [
            "",
            f"Projected operating income for the exit valuation    {dollars(r['terminalNoi'])}",
            f"Loan payoff at exit    {dollars(r['exitDebt'])}",
            "Cap rate    |    Gross sale value    |    After selling costs and loan    |    Hold-and-sell profit",
        ]
    )
    for cap, exitRow in r["exitValues"].items():
        lines.append(
            f"  {cap:g}%    {dollars(exitRow['gross'])}    {dollars(exitRow['net'])}    {dollars(exitRow['profit'])}"
        )
    lines.extend(["", r["franchiseTerms"]["basis"], r["franchiseTerms"]["source"]])
    if r.get("treasurySource") and r["openingLoan"]:
        lines.append(f"10-year Treasury source    {r['treasurySource']}")
    return lines


LAND_COLORS = {
    "closed sales": "#287858",
    "owner quote": "#266b83",
    "listing scenario": "#d19539",
    "sale reference": "#8393be",
    "commercial sale reference": "#8393be",
    "hotel project sale references": "#8393be",
    "commercial sales": "#437c63",
    "local asking median": "#d19539",
    "commercial asking": "#d19539",
    "surrounding sale average": "#6f93ac",
    "surrounding asking average": "#b58eae",
    "land price needed": "#d8ded9",
}


class CountyMap:
    def __init__(self, frame, market, names, openCounty):
        self.market, self.names, self.openCounty = market, names, openCounty
        self.reviews = {}
        self.outlooks = {}
        self.acres = 2
        self.entries = []
        self.rows = {}
        geo = json.loads((Path(__file__).resolve().parents[1] / "kentuckyCounties.json").read_text())
        self.polygons = {}
        for fips, shape in geo["counties"].items():
            if fips in names:
                self.polygons[names[fips]] = [
                    [float(s) for s in re.findall(r"-?\d+(?:\.\d+)?", part)]
                    for part in shape["path"].split("M")[1:]
                ]
        controls = ttk.Frame(frame)
        controls.pack(fill="x")
        self.metro = tk.StringVar(value="All Kentucky")
        metro = ttk.Combobox(
            controls,
            textvariable=self.metro,
            state="readonly",
            values=("All Kentucky", *sorted(market.metros)),
            width=38,
        )
        self.metroBox = metro
        metro.pack(side="left")
        self.display = tk.StringVar(value="Land evidence")
        fmt = ttk.Combobox(
            controls,
            textvariable=self.display,
            state="readonly",
            values=("Land evidence", "Cash-on-cash return", "Hold-and-sell profit"),
            width=22,
        )
        fmt.pack(side="left", padx=4)
        self.design = tk.StringVar(value="Current project")
        self.projects = ttk.Combobox(controls, textvariable=self.design, state="readonly", width=33)
        self.projects.pack(side="left", fill="x", expand=True)
        for w in (metro, fmt, self.projects):
            w.bind("<<ComboboxSelected>>", lambda e: self.drawTable())
        self.summary = tk.StringVar()
        ttk.Label(frame, textvariable=self.summary, wraplength=850).pack(anchor="w", pady=5)
        self.canvas = tk.Canvas(frame, height=230, background="#f4f7f2", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda e: self.drawMap())
        headings = (
            "County",
            "Land evidence",
            "Site price",
            "Land price basis",
            "Annual property tax",
            "Cash-on-cash",
            "Hold profit at 9.5%",
        )
        holder = ttk.Frame(frame)
        holder.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(holder, columns=headings, show="headings", height=7)
        for label, width in zip(headings, (95, 112, 150, 154, 120, 90, 124)):
            self.tree.heading(label, text=label)
            self.tree.column(label, width=width, minwidth=width)
        bar = ttk.Scrollbar(holder, command=self.tree.yview)
        horizontal = ttk.Scrollbar(holder, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=bar.set, xscrollcommand=horizontal.set)
        holder.rowconfigure(0, weight=1)
        holder.columnconfigure(0, weight=1)
        self.tree.grid(row=0, column=0, sticky="nsew")
        bar.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        self.tree.bind("<Double-1>", self.choose)
        self.tree.bind("<Return>", self.choose)
        self.legend = tk.StringVar()
        ttk.Label(frame, textvariable=self.legend, wraplength=850).pack(anchor="w", pady=2)
        ttk.Button(frame, text="Open selected county", command=self.choose).pack(anchor="w")

    def choose(self, event=None):
        selected = self.tree.selection()
        if selected:
            self.openCounty(selected[0])

    def replaceMarket(self, market):
        self.market = market
        self.metroBox.configure(values=("All Kentucky", *sorted(market.metros)))
        if self.metro.get() != "All Kentucky" and self.metro.get() not in market.metros:
            self.metro.set("All Kentucky")

    def refresh(self, acres, reviews, design=None, outlooks=None):
        self.inputAcres, self.reviews = acres, reviews
        self.outlooks = outlooks or {}
        groups = sorted({r["design"] for r in reviews.values()})
        choices = ["Current project", *groups]
        self.projects.configure(values=choices)
        if design in choices:
            self.design.set(design)
        elif outlooks is not None or self.design.get() not in choices:
            self.design.set("Current project")
        self.drawTable()

    def drawTable(self):
        visible = (
            self.market.counties
            if self.metro.get() == "All Kentucky"
            else self.market.metros[self.metro.get()]
        )
        self.rows = {}
        self.tree.delete(*self.tree.get_children())
        design = self.design.get()
        local = {r["county"]: r for r in self.reviews.values() if r["design"] == design}
        forecasts = self.outlooks if design == "Current project" else {}
        self.acres = self.inputAcres
        designAcres = next(
            (r["state"]["acres"] for r in local.values() if r.get("state", {}).get("acres")), None
        )
        if designAcres:
            self.acres = float(str(designAcres).replace(",", ""))
        referencePrices = {}
        for county in visible:
            estimate = self.market.estimate(county, self.acres)
            if estimate.lowPerAcre is not None:
                low, high = estimate.lowPerAcre * self.acres, estimate.highPerAcre * self.acres
                referencePrices[county] = dollars(low) if low == high else f"{dollars(low)}–{dollars(high)}"
            review = local.get(county)
            budget = review or forecasts.get(county)
            basis = budget["basis"] if budget else estimate.status
            self.rows[county] = (basis, budget["land"] if budget else estimate.amount, review)

        def rank(county):
            basis, _, r = self.rows[county]
            metric = "holdProfit" if self.display.get() == "Hold-and-sell profit" else "cashOnCash"
            result = r[metric] if r else None
            return (
                {
                    "closed sales": 0,
                    "sale reference": 1,
                    "commercial sale reference": 1,
                    "hotel project sale references": 1,
                    "owner quote": 2,
                    "listing scenario": 3,
                    "local asking median": 3,
                    "commercial sales": 4,
                    "commercial asking": 5,
                    "surrounding sale average": 6,
                    "surrounding asking average": 7,
                }.get(basis, 9),
                result is None,
                -result if result is not None else 0,
                county,
            )

        for county in sorted(visible, key=rank):
            basis, amount, r = self.rows[county]
            budget = r or forecasts.get(county, {})
            sitePrice = dollars(amount)
            priceBasis = "—"
            if amount is None and basis == "sale reference":
                sitePrice = referencePrices.get(county, "Choose a parcel")
                if county in referencePrices:
                    priceBasis = f"Evidence as of {date.today().year}"
            elif amount is not None:
                if budget:
                    year = budget.get("year") or budget.get("state", {}).get("year", "")
                    method = budget.get("landMethod") or "budget"
                    priceBasis = f"{year} {method}".strip()
                else:
                    priceBasis = f"Evidence as of {date.today().year}"
            tax = "—"
            if budget.get("propertyTax") is not None:
                tax = dollars(budget["propertyTax"])
            elif budget.get("realRate") is not None:
                tax = f"{budget['realRate']:.2f}¢/$100 real"
            self.tree.insert(
                "",
                "end",
                iid=county,
                values=(
                    county,
                    basis.title(),
                    sitePrice,
                    priceBasis,
                    tax,
                    percent(r["cashOnCash"]) if r else "—",
                    dollars(r["holdProfit"]) if r else "—",
                ),
            )
        counts = Counter(x[0] for x in self.rows.values())
        labels = {
            "closed sales": "with a closed-sale estimate",
            "sale reference": "with individual sale references",
            "commercial sale reference": "using local commercial sale references",
            "hotel project sale references": "using recorded hotel development land sales",
            "listing scenario": "with asking prices",
            "commercial sales": "using local commercial sales",
            "commercial asking": "using local commercial asking prices",
            "local asking median": "using local asking prices",
            "surrounding sale average": "using nearby sales",
            "surrounding asking average": "using nearby asking prices",
            "land price needed": "needing a price",
            "owner quote": "using owner quotes",
        }
        summary = f"{len(visible)} counties  ·  {self.acres:g} proposed acres  ·  " + "  ·  ".join(
            f"{n} {labels.get(key, key)}" for key, n in sorted(counts.items())
        )
        if forecasts:
            years = sorted({str(f["year"]) for f in forecasts.values() if f.get("year")})
            scope = f" for {', '.join(years)}" if years else ""
            summary += (
                f"\nCounty land and tax estimates{scope}. Tax rates in ¢/$100 apply to real-estate "
                "assessments where an annual dollar estimate is unavailable."
            )
        if self.metro.get() != "All Kentucky":
            yearText = next((str(row["year"]) for row in forecasts.values() if row.get("year")), "")
            if not yearText and local:
                yearText = str(next(iter(local.values())).get("state", {}).get("year", ""))
            year = int(yearText) if yearText.isdigit() else date.today().year
            asOf = min(date.today(), date(year, 12, 31))
            metro = self.market.metroBenchmark(self.metro.get(), self.acres, asOf=asOf, projectYear=year)
            summary += (
                f"\n{year} KY metro site allowance: {dollars(metro['projectedAmount'])} · {metro['status']}."
            )
            if metro.get("forecastNote"):
                summary += " " + metro["forecastNote"]
        self.summary.set(summary)
        legend = {
            "Land evidence": "Green = local sales · gold = local asks · violet = local sale reference · blue-gray = nearby sales · mauve = nearby asks · gray = price needed.",
            "Cash-on-cash return": "Rust = loss · pale green = 0–5% · green = 5–10% · dark green = 10% or higher. Gray needs a local calculation.",
            "Hold-and-sell profit": "At a 9.5% exit cap: rust = loss · pale green = up to $500k · green = $500k–$1M · dark green = $1M or more. Gray needs an estimate.",
        }
        self.legend.set(legend[self.display.get()] + " Rows rank within each price basis.")
        self.drawMap()

    def drawMap(self):
        self.canvas.delete("all")
        width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        scale = min((width - 10) / 1000, (height - 8) / 441)
        if scale <= 0:
            return
        dx, dy = (width - 1000 * scale) / 2, (height - 441 * scale) / 2
        for county, parts in self.polygons.items():
            row = self.rows.get(county)
            color = "#f0f2ef"
            if row:
                basis, _, r = row
                if self.display.get() == "Land evidence":
                    color = LAND_COLORS.get(basis, "#266b83")
                else:
                    profit = self.display.get() == "Hold-and-sell profit"
                    value = r["holdProfit" if profit else "cashOnCash"] if r else None
                    middle, high = (500_000, 1_000_000) if profit else (5, 10)
                    color = (
                        "#d8ded9"
                        if value is None
                        else "#b85f4b"
                        if value < 0
                        else "#a8c8aa"
                        if value < middle
                        else "#4a9979"
                        if value < high
                        else "#146448"
                    )
            for poly in parts:
                if len(poly) < 6:
                    continue
                coords = [v * scale + (dx if i % 2 == 0 else dy) for i, v in enumerate(poly)]
                item = self.canvas.create_polygon(coords, fill=color, outline="white", width=0.7)
                if row:
                    self.canvas.tag_bind(item, "<Button-1>", lambda e, n=county: self.openCounty(n))
