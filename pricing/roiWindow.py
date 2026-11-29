"""Native project worksheet for local land evidence, hotel comparables and owner returns."""

import calendar
import csv
from datetime import date
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Thread
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from historyInfo.researchFiles import hasResearchCsv, openResearchCsv
from pricing.estimatorWindow import styleWindow, countyLabel
from pricing.hotelComparables import HotelComparables
from pricing.hotelRoi import (
    DEFAULT_OPERATING_RATES,
    annualLoan,
    calculateRoi,
    firstBalloonBalance,
    loanPrincipal,
    monthlyLoanPayment,
    openingLoanRate,
    monthlyRevenue,
    readAmount,
)
from pricing.projectOutlook import BENCHMARK, CURRENT_DOLLARS, PROJECT_DOLLARS, FORMAT_COSTS, projectOutlook
from pricing.landMarkets import LandMarket
from pricing.localCosts import calculatePropertyTax, franchiseTerms, readTaxRates
from pricing.roiViews import CountyMap, dollars, parseRooms, roiReport
from pricing.revenueGuideline import projectGuidelineText
from pricing.treasuryRates import TreasuryQuote, getTreasuryRate, refreshTreasuryRate


def downloadTreasuryQuote(directory, asOf, replies):
    """Send the outcome back to Tk without touching any window from the worker."""
    try:
        replies.put(refreshTreasuryRate(directory, asOf))
    except Exception as exc:
        replies.put(exc)


class RoiWindow:
    def __init__(self, root, directory, service, priceWindow, recordsChanged=None):
        self.root, self.directory, self.service = root, Path(directory), service
        self.recordEditor = None
        self.recordsChanged = recordsChanged or self.reloadHotelRecords
        self.land = LandMarket(directory)
        self.comps = HotelComparables(directory)
        self.reviews = {}
        self.countyInputs = {}
        self.vars = {}
        self.widgets = {}
        self.months = []
        self.recordIds = {}
        self.taxNote = ""
        self.financeCost = None
        self.treasuryQuote = None
        self.quoteAsOf = None
        self.quoteRevision = 0
        self.pinnedQuoteYear = None
        self.treasuryTimer = None
        self.treasuryCheckNote = ""
        self.refreshTimer = None
        self.lastCounty = None
        self.lastRun = None
        styleWindow(root)
        root.title("Kentucky hotel estimator")
        icon = Path(__file__).resolve().parents[1] / "hotel.ico"
        if icon.exists():
            root.iconbitmap(default=str(icon))
        root.geometry(f"{min(970, root.winfo_screenwidth() - 24)}x{min(800, root.winfo_screenheight() - 70)}")
        root.minsize(610, 450)
        body = ttk.Frame(root, padding=12)
        body.pack(fill="both", expand=True)
        header = ttk.Frame(body)
        header.pack(fill="x")
        ttk.Label(header, text="Kentucky hotel development", style="Title.TLabel").pack(side="left")
        ttk.Button(header, text="Sale price classifier", command=priceWindow).pack(side="right")
        ttk.Button(header, text="Hotel records", command=self.openHotelRecords).pack(side="right", padx=3)
        ttk.Button(header, text="Example project", command=self.exampleProject).pack(side="right", padx=4)
        self.tabs = ttk.Notebook(body)
        self.tabs.pack(fill="both", expand=True, pady=7)
        self.pages = {}
        self.tabFrames = {}
        self.scrollers = {}
        for name in ("Project", "Budget & financing", "Results", "County map"):
            page = ttk.Frame(self.tabs, padding=8)
            self.tabs.add(page, text=name)
            self.tabFrames[name] = page
            self.pages[name] = (
                self.scrollPage(page, name) if name in {"Project", "Budget & financing"} else page
            )
        self.makeProject()
        self.makeBudget()
        self.makeResults()
        with openResearchCsv(self.directory / "Kentucky_120_county_comparison.csv") as stream:
            names = {r["county_fips"]: r["county"] for r in csv.DictReader(stream)}
        self.map = CountyMap(self.pages["County map"], self.land, names, self.openCounty)
        ttk.Button(
            self.pages["County map"],
            text="Compare the same hotel across counties…",
            command=self.compareCounties,
        ).pack(anchor="w", pady=3)
        foot = ttk.Frame(body)
        foot.pack(fill="x")
        self.status = tk.StringVar(
            root, value="Start with your project and budget, or open the example to try the calculator."
        )
        ttk.Label(foot, textvariable=self.status, wraplength=540).pack(side="left", fill="x", expand=True)
        ttk.Button(foot, text="Calculate return", style="Action.TButton", command=self.calculate).pack(
            side="right"
        )
        self.updateBudgetMethod()
        self.countyChanged()
        self.map.refresh(2, self.reviews)
        self.tabs.bind("<<NotebookTabChanged>>", self.tabChanged)
        root.bind("<MouseWheel>", self.scrollWheel, add="+")
        # Never leave a previous calculation displayed as a new set of assumptions.
        for key, var in self.vars.items():
            var.trace_add("write", self.edited)
        for key in ("rooms", "roomRange"):
            self.vars[key].trace_add("write", lambda *_: self.brandChanged())
        self.vars["propertyTax"].trace_add("write", lambda *_: setattr(self, "taxNote", ""))
        self.previewTimer = None
        for name in (
            "year",
            "acres",
            "landQuote",
            "submarket",
            "latitude",
            "longitude",
            "rooms",
            "roomRange",
            "brand",
            "format",
            "budgetType",
            "withGc",
            "hardBasis",
            "hardCost",
            "siteWork",
            "softCost",
            "ffe",
            "allInBudget",
            "propertyTax",
            "buildingBasis",
            "ffeBasis",
            "permits",
            "financeFees",
            "preOpening",
            "constructionTax",
            "averageConstructionDebt",
            "constructionMonths",
            "loanRate",
            "initialFranchiseFee",
        ):
            self.vars[name].trace_add("write", self.queuePreview)
        root.bind("<Destroy>", self.cancelPreview, add="+")
        self.queuePreview()
        self.scheduleTreasuryCheck()

    def openHotelRecords(self):
        from pricing.hotelRecordsWindow import HotelRecordsWindow

        if self.recordEditor and self.recordEditor.window.winfo_exists():
            self.recordEditor.window.lift()
            self.recordEditor.window.focus_set()
        else:
            self.recordEditor = HotelRecordsWindow(
                self.root, self.directory, self.land.counties, self.service, self.recordsChanged
            )
        return self.recordEditor

    def reloadHotelRecords(self):
        from pricing.estimatorService import loadEstimator

        self.refreshService(loadEstimator(self.directory))

    def refreshService(self, service):
        self.service = service
        self.land = LandMarket(self.directory)
        self.map.replaceMarket(self.land)
        self.comps = HotelComparables(self.directory)
        self.widgets["brand"].configure(values=self.comps.brands)
        if self.recordEditor and self.recordEditor.window.winfo_exists():
            self.recordEditor.service = service
            self.recordEditor.reloadList()
        self.edited()
        self.reviewLand(quiet=True)
        self.tabChanged()

    def cancelPreview(self, event):
        if event.widget == self.root:
            for timer in (self.previewTimer, self.refreshTimer, self.treasuryTimer):
                if timer:
                    self.root.after_cancel(timer)
            self.previewTimer = self.refreshTimer = self.treasuryTimer = None

    def queuePreview(self, *_):
        if self.previewTimer:
            self.root.after_cancel(self.previewTimer)

        def refresh():
            self.previewTimer = None
            self.reviewLand(quiet=True)

        self.previewTimer = self.root.after(160, refresh)

    def edited(self, *_):
        if self.lastRun is not None:
            self.lastRun = None
            self.headline.set("Inputs changed · calculate again")
            self.setText(self.results, "")
            self.status.set("Project inputs changed. Calculate to update the return.")

    def scrollPage(self, parent, name):
        canvas = tk.Canvas(parent, highlightthickness=0, bg="#f6f8f4")
        bar = ttk.Scrollbar(parent, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        inner = ttk.Frame(canvas, padding=(0, 0, 4, 0))
        item = canvas.create_window(0, 0, window=inner, anchor="nw")
        inner.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(item, width=e.width))
        self.scrollers[name] = canvas
        return inner

    def scrollWheel(self, event):
        name = self.tabs.tab(self.tabs.select(), "text")
        canvas = self.scrollers.get(name)
        if (
            canvas
            and event.widget.winfo_toplevel() == self.root
            and not isinstance(event.widget, ttk.Combobox)
        ):
            low, high = canvas.yview()
            if high - low < 1:
                canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")

    def tabChanged(self, event=None):
        if self.tabs.tab(self.tabs.select(), "text") == "County map":
            try:
                acres = self.number("acres") or 2
                self.map.refresh(
                    acres,
                    self.reviews,
                    self.map.design.get() if self.lastRun else "Current project",
                    outlooks=self.countyOutlooks(),
                )
            except (ValueError, KeyError, OSError) as exc:
                self.status.set(str(exc))

    def countyOutlooks(self):
        """Show cost and tax evidence on the map before any county revenue forecast is entered."""
        raw, fields, _ = self.rawProjectInputs(preview=True)
        year = raw.get("year")
        if year is None or not float(year).is_integer() or not 1000 <= year <= 9999:
            raise ValueError("Enter a four-digit opening year.")
        year = int(year)
        asOf = min(date.today(), date(year, 12, 31))
        acres = self.number("acres")
        results = {}
        for county in self.land.counties:
            inputs = dict(raw)
            land = None
            if county == self.countyName():
                land = self.landEstimate()
            else:
                # The selected parcel bill applies only to its own county.
                inputs.pop("propertyTax", None)
                if acres is not None:
                    land = self.land.estimate(county, acres, asOf=asOf)
            result = projectOutlook(
                self.directory,
                county,
                inputs,
                land,
                acres,
                fields["budgetType"],
                fields["format"],
                fields["hardBasis"],
            )
            results[county] = {
                "basis": land.status if land else "land price needed",
                "land": result["landPrice"],
                "landMethod": result["landMethod"],
                "year": year,
                "propertyTax": result["tax"]["amount"],
                "realRate": result["tax"]["realRate"],
            }
        return results

    def selectTab(self, name):
        self.tabs.select(self.tabFrames[name])

    def field(self, parent, row, col, key, label, default="", choices=None, editable=False):
        frame = ttk.Frame(parent)
        frame.grid(row=row, column=col, sticky="ew", padx=4, pady=2)
        parent.columnconfigure(col, weight=1)
        ttk.Label(frame, text=label).pack(anchor="w")
        var = tk.StringVar(self.root, str(default))
        self.vars[key] = var
        if choices is None:
            widget = ttk.Entry(frame, textvariable=var, width=19)
        else:
            widget = ttk.Combobox(
                frame, textvariable=var, values=choices, width=19, state="normal" if editable else "readonly"
            )
        widget.pack(fill="x")
        self.widgets[key] = widget
        return widget

    def makeProject(self):
        page = self.pages["Project"]
        self.countyLabels = {countyLabel(c): c for c in self.land.counties}
        first = next(
            (k for k, v in self.countyLabels.items() if v == "Jefferson"), next(iter(self.countyLabels))
        )
        county = self.field(page, 0, 0, "county", "County", first, tuple(self.countyLabels))
        county.bind("<<ComboboxSelected>>", lambda e: self.countyChanged())
        brand = self.field(page, 0, 1, "brand", "Hotel brand", "Hampton Inn", self.comps.brands, True)
        brand.bind("<<ComboboxSelected>>", lambda e: self.brandChanged())
        brand.bind("<FocusOut>", lambda e: self.brandChanged())
        self.field(page, 0, 2, "roomRange", "Rooms or inclusive range", "90")
        self.field(page, 1, 0, "year", "Opening year", date.today().year)
        self.field(page, 1, 1, "acres", "Proposed site (acres)", "2")
        self.field(page, 2, 0, "occupancy", "Expected occupancy (%)")
        self.field(page, 2, 1, "adr", "Average daily room rate ($)")
        self.field(page, 1, 2, "holdYears", "Years before selling", "5")
        self.field(page, 3, 0, "landQuote", "Land price override ($)")
        self.field(page, 3, 1, "propertyTax", "Annual tax override ($)")
        self.outlookSummary = tk.StringVar()
        ttk.Label(
            page,
            textvariable=self.outlookSummary,
            wraplength=790,
            justify="left",
            font=("Segoe UI", 10, "bold"),
        ).grid(row=4, column=0, columnspan=3, sticky="w", padx=4, pady=(10, 3))
        actions = ttk.Frame(page)
        actions.grid(row=5, column=0, columnspan=3, sticky="w", pady=4)
        ttk.Button(actions, text="Cost forecast details", command=self.showOutlook).pack(side="left", padx=2)
        ttk.Button(actions, text="Review land parcels", command=self.showLand).pack(side="left", padx=2)
        ttk.Button(actions, text="Tax districts and assessments", command=self.taxDialog).pack(
            side="left", padx=2
        )
        self.landSummary = tk.StringVar()
        ttk.Label(page, textvariable=self.landSummary, wraplength=790, justify="left").grid(
            row=6, column=0, columnspan=3, sticky="w", padx=4, pady=3
        )
        self.reference = self.field(page, 7, 0, "landRecord", "Use a different comparable parcel", "", ("",))
        self.reference.bind("<<ComboboxSelected>>", lambda e: self.reviewLand(quiet=True))
        ttk.Button(
            page, text="Budget and expense assumptions", command=lambda: self.selectTab("Budget & financing")
        ).grid(row=7, column=1, columnspan=2, sticky="w", padx=4)
        advanced = ttk.Frame(page)
        advanced.grid(row=9, column=0, columnspan=3, sticky="ew")
        advanced.grid_remove()

        def toggle():
            if advanced.winfo_manager():
                advanced.grid_remove()
                toggleButton.configure(text="More project options")
            else:
                advanced.grid()
                toggleButton.configure(text="Fewer project options")

        toggleButton = ttk.Button(page, text="More project options", command=toggle)
        toggleButton.grid(row=8, column=0, sticky="w", padx=4, pady=6)
        self.field(advanced, 0, 0, "rooms", "Rooms to price (blank = low end)")
        self.field(advanced, 0, 1, "sqft", "Hotel floor area (sq ft)")
        self.field(advanced, 0, 2, "targetRoomRevenue", "Room revenue target ($)")
        self.field(
            advanced, 1, 0, "stage", "Comparable sale stage", "established", ("established", "newly opened")
        )
        self.field(
            advanced, 1, 1, "serviceLevel", "Comparable service level", "", ("", "limited", "select", "full")
        )
        self.field(advanced, 1, 2, "stayType", "Comparable stay type", "", ("", "transient", "extended"))
        self.field(
            advanced, 2, 0, "format", "Construction format", "From brand", ("From brand", *FORMAT_COSTS)
        )
        self.field(advanced, 2, 1, "submarket", "District / submarket")
        self.field(advanced, 3, 0, "latitude", "Site latitude")
        self.field(advanced, 3, 1, "longitude", "Site longitude")
        ttk.Button(advanced, text="Find site by address", command=self.findAddress).grid(row=3, column=2)
        ttk.Button(advanced, text="Find comparable sales", command=self.showComps).grid(row=4, column=0)
        ttk.Button(advanced, text="Monthly projections", command=self.editMonths).grid(row=4, column=1)
        ttk.Button(advanced, text="Preview room revenue", command=self.previewRevenue).grid(row=4, column=2)
        ttk.Label(
            advanced, text="For a revenue target, leave either occupancy or daily rate blank.", wraplength=710
        ).grid(row=5, column=0, columnspan=3, sticky="w", pady=5)

    def previewRevenue(self):
        try:
            rooms, _ = self.selectedRooms()
            year = self.number("year")
            if year is None or not year.is_integer() or not 1 <= year <= 9999:
                raise ValueError("Enter a calendar year.")
            forecast = {k: self.number(k) for k in ("occupancy", "adr", "targetRoomRevenue")}
            if self.months:
                forecast["monthProjections"] = self.months
            months = monthlyRevenue(forecast, rooms, int(year))
            revenue = sum(r["roomRevenue"] for r in months)
            sold = sum(r["soldNights"] for r in months)
            available = sum(r["availableNights"] for r in months)
            rate = dollars(revenue / sold) if sold else "Unavailable"
            occ = f"{100 * sold / available:.2f}%" if available else "Closed"
            lines = [
                f"{self.countyName()} · {rooms} rooms in {int(year)}",
                f"Projected room revenue   {dollars(revenue)}",
                f"Projected occupancy   {occ} · Average daily rate   {rate}",
                "",
                "Month   |   Occupancy   |   Rate   |   Room revenue",
            ]
            for m in months:
                lines.append(
                    f"{calendar.month_abbr[m['month']]}   {m['occupancy']:g}%   {dollars(m['adr'])}   {dollars(m['roomRevenue'])}"
                    if m["availableNights"]
                    else f"{calendar.month_abbr[m['month']]}   Closed"
                )
            self.showText("Projected room revenue", lines)
        except (ValueError, OverflowError) as exc:
            self.status.set(str(exc))

    def makeBudget(self):
        page = self.pages["Budget & financing"]
        self.budgetTabs = ttk.Notebook(page)
        self.budgetTabs.pack(fill="both", expand=True)
        self.costPages = {}
        for name in ("Project cost", "Operations", "Loan & sale"):
            tab = ttk.Frame(self.budgetTabs, padding=6)
            self.budgetTabs.add(tab, text=name)
            self.costPages[name] = tab
        project = self.costPages["Project cost"]
        self.fixedOption = self.field(
            project,
            0,
            0,
            "budgetType",
            "Build budget method",
            BENCHMARK,
            (BENCHMARK, "All-in budget", "Itemized budget"),
        )
        self.fixedOption.bind("<<ComboboxSelected>>", lambda e: self.updateBudgetMethod())
        self.field(
            project, 0, 1, "withGc", "General contractor", "With GC", ("With GC", "Owner-builder (20% less)")
        )
        self.field(project, 1, 0, "allInBudget", "All-in GC budget ($)")
        self.field(
            project,
            1,
            1,
            "hardBasis",
            "Itemized hard and site cost basis",
            CURRENT_DOLLARS,
            (CURRENT_DOLLARS, PROJECT_DOLLARS),
        )
        specs = [
            ("hardCost", "Hard construction"),
            ("softCost", "Design and professional fees"),
            ("ffe", "Furniture, fixtures & equipment"),
            ("permits", "Permits and inspections"),
            ("preOpening", "Pre-opening / working capital"),
            ("initialFranchiseFee", "Initial franchise fee"),
            ("constructionTax", "Construction-period taxes"),
            ("financeFees", "Loan and financing fees"),
            ("averageConstructionDebt", "Average construction debt"),
            ("constructionMonths", "Construction months"),
            ("siteWork", "Site preparation and utilities"),
        ]
        for i, (key, label) in enumerate(specs):
            self.field(project, 2 + i // 3, i % 3, key, label)
        ttk.Button(project, text="Permit and project cost sources", command=self.showPermits).grid(
            row=6, column=0, columnspan=2, sticky="w", pady=7
        )
        ops = self.costPages["Operations"]
        mode = self.field(
            ops,
            0,
            0,
            "expenseMethod",
            "Operating budget method",
            "Percent of sales",
            ("Percent of sales", "Annual dollars"),
        )
        mode.bind("<<ComboboxSelected>>", lambda _: self.updateExpenses())
        self.rateFrame, self.fixedFrame = ttk.Frame(ops), ttk.Frame(ops)
        for box in (self.rateFrame, self.fixedFrame):
            box.grid(row=1, column=0, columnspan=2, sticky="ew")
        rateLabels = (
            "Operations incl. payroll and supplies",
            "Administration",
            "Local sales and marketing",
            "Utilities",
            "Repairs and maintenance",
        )
        for i, ((key, rate), label) in enumerate(zip(DEFAULT_OPERATING_RATES.items(), rateLabels)):
            self.field(self.rateFrame, i // 2, i % 2, key, label + " (% of sales)", rate)
        for i, (key, label) in enumerate(
            (
                ("payroll", "Operating payroll"),
                ("admin", "Administration"),
                ("marketing", "Sales and marketing"),
                ("utilities", "Utilities"),
                ("repairs", "Repairs and maintenance"),
                ("suppliesPerSoldNight", "Supplies per sold night"),
            )
        ):
            self.field(
                self.fixedFrame,
                i // 2,
                i % 2,
                key,
                label + " ($)",
                "0" if key == "suppliesPerSoldNight" else "",
            )
        specs = [
            ("franchisePct", "Recurring franchise fee (% of total revenue)", "15"),
            ("managementPct", "Management (% of sales)", "4"),
            ("insurancePct", "Insurance (% of sales)", "4"),
            ("reservePct", "Replacement reserve (% of sales)", "5"),
            ("otherOperating", "Other expenses per year ($)", "0"),
            ("localLodgingPct", "Local guest tax (%, optional)", ""),
            ("taxableRoomSharePct", "Room revenue subject to guest taxes (%)", ""),
        ]
        for i, (key, label, dflt) in enumerate(specs):
            self.field(ops, 2 + i // 2, i % 2, key, label, dflt)
        self.franchiseSummary = tk.StringVar()

        def explainFranchise(*_):
            try:
                rate = self.number("franchisePct")
                if rate is None:
                    rooms, _ = self.selectedRooms()
                    rate = franchiseTerms(self.vars["brand"].get(), rooms)["recurringPct"]
                rate = readAmount({"rate": rate}, "rate", maximum=100)
                self.franchiseSummary.set(
                    f"Franchise fee: ${rate:g} of every $100 in hotel revenue (rooms and other income). "
                    "The initial franchise fee is a separate project cost."
                )
            except ValueError as exc:
                self.franchiseSummary.set(str(exc))

        self.vars["franchisePct"].trace_add("write", explainFranchise)
        explainFranchise()
        ttk.Label(ops, textvariable=self.franchiseSummary, wraplength=720).grid(
            row=6, column=0, columnspan=2, sticky="w", pady=5
        )
        self.updateExpenses()
        loan = self.costPages["Loan & sale"]
        self.field(loan, 0, 0, "ownerEquityPct", "Your share of total project cost (%)", "20")
        self.field(
            loan,
            0,
            1,
            "balloonYears",
            "Years until the loan comes due",
            "7",
            ("5", "6", "7", "8", "9", "10", "At end of amortization"),
        )
        self.treasurySummary = tk.StringVar()
        ttk.Label(loan, textvariable=self.treasurySummary, wraplength=535, justify="left").grid(
            row=1, column=0, sticky="w", padx=4, pady=6
        )
        self.refreshButton = ttk.Button(loan, text="Update Treasury rate", command=self.refreshTreasury)
        self.refreshButton.grid(row=1, column=1, sticky="w", padx=4)
        self.loanSummary = tk.StringVar()
        ttk.Label(loan, textvariable=self.loanSummary, wraplength=720, justify="left").grid(
            row=2, column=0, columnspan=2, sticky="w", padx=4, pady=6
        )
        details = ttk.Frame(loan)
        details.grid(row=4, column=0, columnspan=2, sticky="ew")
        details.grid_remove()

        def toggle():
            if details.winfo_manager():
                details.grid_remove()
                button.configure(text="Loan overrides and sale assumptions")
            else:
                details.grid()
                button.configure(text="Hide loan overrides and sale assumptions")

        button = ttk.Button(loan, text="Loan overrides and sale assumptions", command=toggle)
        button.grid(row=3, column=0, columnspan=2, sticky="w", padx=4, pady=5)
        specs = [
            ("loanAmount", "Override loan amount ($, e.g. 10.6m)", ""),
            ("loanRate", "Override opening interest rate (%)", ""),
            ("loanYears", "Years used to calculate monthly payments", "25"),
            ("refinanceRate", "Interest rate after refinancing (%, optional)", ""),
            ("buildingBasis", "Depreciable building basis ($)", ""),
            ("ffeBasis", "Depreciable equipment basis ($)", ""),
            ("saleCostPct", "Selling costs (%)", "2"),
            ("openingOffer", "Offer at opening ($, optional)", ""),
        ]
        for i, (key, label, dflt) in enumerate(specs):
            self.field(details, i // 2, i % 2, key, label, dflt)
        ttk.Label(
            details,
            text="An entered loan amount sets how much you borrow. Enter 0 for a fully equity-funded build. "
            "Land is excluded from the depreciable basis.",
            wraplength=700,
        ).grid(row=4, column=0, columnspan=2, sticky="w", pady=5)
        for key in (
            "ownerEquityPct",
            "loanAmount",
            "loanRate",
            "loanYears",
            "balloonYears",
            "refinanceRate",
            "holdYears",
        ):
            self.vars[key].trace_add("write", self.previewLoan)

    def benchmarkDate(self):
        year = self.number("year")
        if year is None or not year.is_integer() or not 1000 <= year <= 9999:
            raise ValueError("Enter a four-digit opening year.")
        today = date.today()
        return date(int(year), 1, 1) if year < today.year else today

    def activeQuote(self):
        asOf = self.benchmarkDate()
        if self.pinnedQuoteYear is not None:
            if self.pinnedQuoteYear == int(self.number("year")):
                return self.treasuryQuote
            self.pinnedQuoteYear = None
            self.quoteAsOf = None
        if asOf != self.quoteAsOf:
            self.treasuryQuote = getTreasuryRate(self.directory, asOf)
            self.quoteAsOf = asOf
            self.quoteRevision += 1
        return self.treasuryQuote

    def scheduleTreasuryCheck(self, delayMs=None):
        if self.treasuryTimer is not None:
            self.root.after_cancel(self.treasuryTimer)
        if delayMs is None:
            self.treasuryTimer = self.root.after_idle(self.dailyTreasuryCheck)
        else:
            self.treasuryTimer = self.root.after(delayMs, self.dailyTreasuryCheck)

    def dailyTreasuryCheck(self):
        self.scheduleTreasuryCheck(24 * 60 * 60 * 1000)
        self.refreshTreasury(automatic=True)

    def refreshTreasury(self, automatic=False):
        if self.refreshTimer is not None:
            return
        asOf = date.today()
        if not automatic:
            try:
                self.activeQuote()
                asOf = self.benchmarkDate()
            except ValueError as exc:
                self.status.set(str(exc))
                return
        revision = self.quoteRevision
        replies = SimpleQueue()
        # Closing the app never has to wait for a network timeout.
        Thread(
            target=downloadTreasuryQuote,
            args=(self.directory, asOf, replies),
            name="Treasury rate update",
            daemon=True,
        ).start()
        self.refreshButton.configure(state="disabled", text="Checking Treasury…")

        def complete():
            try:
                quote = replies.get_nowait()
            except Empty:
                self.refreshTimer = self.root.after(120, complete)
                return
            self.refreshTimer = None
            self.refreshButton.configure(state="normal", text="Update Treasury rate")
            if isinstance(quote, Exception) or quote is None:
                self.treasuryCheckNote = (
                    "Treasury update unavailable. You can retry with Update Treasury rate."
                )
                if not automatic:
                    self.status.set(str(quote) if quote else self.treasuryCheckNote)
                self.previewLoan()
                return
            self.treasuryCheckNote = f"Checked Treasury on {date.today():%b %d, %Y}."
            try:
                eligible = self.benchmarkDate() == asOf
            except ValueError:
                eligible = False
            if automatic:
                eligible = eligible and self.pinnedQuoteYear is None
            else:
                eligible = eligible and revision == self.quoteRevision
            if eligible:
                changed = self.treasuryQuote != quote
                self.quoteAsOf, self.treasuryQuote = asOf, quote
                if changed:
                    self.quoteRevision += 1
                    if not self.vars["loanRate"].get().strip() and self.lastRun is not None:
                        self.edited()
                        self.status.set(
                            "The Treasury benchmark changed. Calculate again for the updated return."
                        )
                    self.showOutlook(summaryOnly=True)
                if not automatic:
                    self.status.set(f"Treasury rate updated through {quote.date.isoformat()}.")
            self.previewLoan()

        self.refreshTimer = self.root.after(120, complete)

    def previewLoan(self, *_):
        try:
            fixedLoan = bool(self.vars["loanAmount"].get().strip())
            self.widgets["ownerEquityPct"].configure(state="disabled" if fixedLoan else "normal")
            quote = self.activeQuote()
            override = self.number("loanRate")
            if quote:
                benchmark = f"{quote.note(self.quoteAsOf)} Treasury + 2 points gives {quote.rate + 2:g}%."
            else:
                benchmark = "No Treasury observation is available for this date."
            if override is not None:
                benchmark += f" This project uses your lender rate of {override:g}%."
            if self.treasuryCheckNote:
                benchmark += " " + self.treasuryCheckNote
            self.treasurySummary.set(benchmark)
            values = {
                key: self.number(key)
                for key in (
                    "loanAmount",
                    "loanRate",
                    "loanYears",
                    "balloonYears",
                    "refinanceRate",
                    "holdYears",
                )
            }
            if not fixedLoan:
                values["ownerEquityPct"] = self.number("ownerEquityPct")
            if self.financeCost is None:
                self.loanSummary.set("Enter the build budget to see your equity and loan in dollars.")
                return
            principal = loanPrincipal(values, self.financeCost)
            equity = self.financeCost - principal
            funding = (
                f"Project cost {dollars(self.financeCost)} · Your equity {dollars(equity)} "
                f"({100 * equity / self.financeCost:.1f}%) · Opening loan {dollars(principal)}"
            )
            if principal == 0:
                self.loanSummary.set(funding + "\nAll equity. There are no loan payments.")
                return
            if quote:
                values["treasuryRate"] = quote.rate
            if not quote and values["loanRate"] is None:
                self.loanSummary.set(funding + "\nEnter a lender rate or update the Treasury rate.")
                return
            rate = openingLoanRate(values)
            term = readAmount(values, "loanYears", 25, maximum=100, integer=True)
            balloon = readAmount(values, "balloonYears", 7, integer=True)
            hold = readAmount(values, "holdYears", 5, maximum=100, integer=True)
            payment = monthlyLoanPayment(principal, rate, term)
            interest, repaid, balance = annualLoan(principal, rate / 1200, payment, term * 12)
            due = firstBalloonBalance(principal, rate, term, balloon)
            lines = [
                funding,
                f"{rate:g}% opening interest · {term}-year amortization · Monthly payment ${payment:,.2f}",
                f"First-year interest {dollars(interest)} · Principal repaid {dollars(repaid)} · Year-end balance {dollars(balance)}.",
            ]
            if due:
                if hold < balloon:
                    timing = f"The planned year-{hold} sale pays off the loan before maturity."
                elif hold == balloon:
                    timing = "The planned sale pays off this balance at maturity."
                else:
                    refinanceRate = readAmount(values, "refinanceRate", rate, maximum=100)
                    timing = f"The plan refinances that balance at {refinanceRate:g}% with {term - balloon} amortization years left."
                lines.append(f"Balloon balance due at the end of year {balloon}: {dollars(due)}. {timing}")
            else:
                lines.append(f"The loan is fully paid by year {term}, or paid off earlier at sale.")
            self.loanSummary.set("\n".join(lines))
        except (ValueError, ArithmeticError, OSError) as exc:
            self.loanSummary.set(str(exc))

    def updateExpenses(self):
        rates = self.vars["expenseMethod"].get() == "Percent of sales"
        shown, hidden = (self.rateFrame, self.fixedFrame) if rates else (self.fixedFrame, self.rateFrame)
        hidden.grid_remove()
        shown.grid()

    def makeResults(self):
        page = self.pages["Results"]
        self.headline = tk.StringVar(value="Calculate a project to see the return")
        ttk.Label(page, textvariable=self.headline, style="Range.TLabel").pack(anchor="w")
        self.results = ScrolledText(page, wrap="word", font=("Segoe UI", 10), height=12)
        self.results.pack(fill="both", expand=True)
        self.results.configure(state="disabled")
        tools = ttk.Frame(page)
        tools.pack(fill="x", pady=5)
        for label, fn in (
            ("Compare on county map", lambda: self.selectTab("County map")),
            ("Save comparison…", self.saveReviews),
            ("Open comparison…", self.loadReviews),
        ):
            ttk.Button(tools, text=label, command=fn).pack(side="left", padx=2)

    def countyName(self):
        return self.countyLabels[self.vars["county"].get()]

    def countyChanged(self):
        county = self.countyName()
        if self.lastCounty and county != self.lastCounty:
            self.countyInputs[self.lastCounty] = self.localInputs()
        if county != self.lastCounty:
            saved = self.countyInputs.get(county, {})
            for key in self.localKeys():
                self.vars[key].set(saved.get(key, ""))
            self.months = saved.get("months", [])
            self.taxNote = saved.get("taxNote", "")
            self.lastCounty = county
        self.reviewLand(quiet=True)

    def localKeys(self):
        return (
            "landQuote",
            "submarket",
            "landRecord",
            "propertyTax",
            "localLodgingPct",
            "taxableRoomSharePct",
            "occupancy",
            "adr",
            "targetRoomRevenue",
            "latitude",
            "longitude",
            "payroll",
            "admin",
            "marketing",
            "utilities",
            "repairs",
        )

    def localInputs(self):
        return {
            **{k: self.vars[k].get() for k in self.localKeys()},
            "months": self.months,
            "taxNote": self.taxNote,
        }

    def openCounty(self, county):
        label = next(k for k, v in self.countyLabels.items() if v == county)
        self.vars["county"].set(label)
        self.countyChanged()
        review = self.map.rows.get(county, (None, None, None))[2]
        if review:
            self.applyState(review["state"], review["months"], review["taxNote"])
        self.selectTab("Project")

    def updateBudgetMethod(self):
        method = self.vars["budgetType"].get()
        for key in (
            "allInBudget",
            "hardBasis",
            "hardCost",
            "softCost",
            "ffe",
            "permits",
            "preOpening",
            "constructionTax",
            "siteWork",
            "constructionMonths",
            "averageConstructionDebt",
            "initialFranchiseFee",
            "financeFees",
        ):
            enabled = method == ("All-in budget" if key == "allInBudget" else "Itemized budget")
            widget = self.widgets[key]
            state = "readonly" if isinstance(widget, ttk.Combobox) else "normal"
            widget.configure(state=state if enabled else "disabled")
        self.brandChanged()

    def brandChanged(self):
        brand = self.vars["brand"].get().strip().casefold()
        try:
            rooms, _ = self.selectedRooms()
        except ValueError:
            return
        terms = franchiseTerms(brand, rooms)
        defaults = {"franchisePct": terms["recurringPct"], "initialFranchiseFee": terms["initial"]}
        reset = getattr(self, "franchiseBrand", None) != brand
        previous = getattr(self, "franchiseDefaults", {})
        for key, amount in defaults.items():
            if reset or self.vars[key].get() == previous.get(key):
                self.vars[key].set("" if amount is None else amount)
        self.franchiseDefaults = {
            key: "" if amount is None else str(amount) for key, amount in defaults.items()
        }
        self.franchiseBrand = brand

    def landEstimate(self):
        v = self.vars
        acres = self.number("acres")
        selected = self.recordIds.get(v["landRecord"].get())
        year = self.number("year")
        if year is None or not year.is_integer() or not 1000 <= year <= 9999:
            raise ValueError("Enter a four-digit opening year.")
        asOf = min(date.today(), date(int(year), 12, 31))
        criteria = dict(
            quote=self.number("landQuote"),
            asOf=asOf,
            submarket=v["submarket"].get().strip() or None,
            latitude=self.number("latitude"),
            longitude=self.number("longitude"),
        )
        return self.land.estimate(self.countyName(), acres, selectedId=selected, **criteria)

    def reviewLand(self, quiet=False):
        try:
            current = self.vars["landRecord"].get()
            selectedId = self.recordIds.get(current)
            self.recordIds = {}
            estimate = self.landEstimate()
            self.recordIds = {
                f"{r.kind.title()} · {r.address} · {dollars(r.price)} · {r.date}": r.recordId
                for r in estimate.records
            }
            self.reference.configure(values=("", *self.recordIds))
            if current not in self.recordIds and current:
                label = next((label for label, recordId in self.recordIds.items() if recordId == selectedId), "")
                self.vars["landRecord"].set(label)
            estimate = self.landEstimate()
            sales = sum(r.kind == "sale" for r in estimate.records)
            listings = sum(r.kind == "listing" for r in estimate.records)
            description = f"{sales} qualifying local sales · {listings} local asking prices"
            self.landSummary.set(f"{estimate.county} County · {description}\n{estimate.basisNote}")
            self.showOutlook(summaryOnly=True)
            return estimate
        except (ValueError, KeyError) as exc:
            self.landSummary.set(str(exc))
            self.outlookSummary.set("")
            self.financeCost = None
            self.previewLoan()
            if not quiet:
                self.status.set(str(exc))

    def showOutlook(self, summaryOnly=False):
        try:
            _, _, _, info = self.collectInputs(preview=True)
            self.financeCost = info["financingCost"]
            self.previewLoan()
            year = self.vars["year"].get()
            tax = info["tax"]
            land = dollars(info["landPrice"])
            costText = "Build budget " + dollars(info["cost"])
            if info["components"] and info["cost"] is None:
                costText = "Build before land (with GC) " + dollars(sum(info["components"].values()))
            taxText = dollars(tax["amount"])
            if tax["amount"] is None and tax["realRate"] is not None:
                taxText = f"{tax['realRate']:.2f}¢ / $100 real estate"
            self.outlookSummary.set(
                f"{year} · Land {land}   |   {costText}   |   Annual property tax {taxText}"
            )
            if info["missing"] and not summaryOnly:
                self.status.set(info["missing"][0])
            if not summaryOnly:
                self.showText("Project cost forecast", [self.outlookSummary.get(), *self.outlookLines(info)])
        except (KeyError, ValueError, ArithmeticError, OSError) as exc:
            self.outlookSummary.set(str(exc))
            self.financeCost = None
            self.previewLoan()
            if not summaryOnly:
                self.status.set(str(exc))

    def outlookLines(self, info):
        tax = info["tax"]
        lines = list(info["missing"]) + ["", *info["notes"]]
        current = info.get("currentEstimate")
        if current:
            opening = int(info["inputs"]["year"])
            lines += [
                "",
                f"Same hotel and site  |  {date.today().year}  →  {opening}",
                f"  Land    {dollars(current['landPrice'])}  →  {dollars(info['landPrice'])}",
                f"  Build budget    {dollars(current['cost'])}  →  {dollars(info['cost'])}",
                f"  Annual property tax    {dollars(current['tax']['amount'])}  →  {dollars(tax['amount'])}",
            ]
        if info["components"]:
            lines += ["", "Projected construction budget before land and owner-builder adjustments"]
            lines += [f"  {key}   {dollars(value)}" for key, value in info["components"].items()]
        lines += ["", f"Annual property tax   {dollars(tax['amount'])}", tax["note"]]
        if tax["method"] != "owner amount":
            lines.extend(dict.fromkeys(s for s in (tax["source"], tax["stateSource"]) if s))
            lines.append(
                "Hold-period tax projections keep the opening assessment constant and update local rates by year."
            )
        elif self.taxNote:
            lines.append(self.taxNote)
        return lines

    def showLand(self):
        est = self.reviewLand()
        if not est:
            return
        lines = [est.basisNote, ""]
        sections = []
        if est.donorCounties:
            sections.append(("Parcels used from surrounding counties", est.basisRecords))
        for section, items in (
            *sections,
            ("Qualifying local parcels", est.records),
            ("Other in-county references", est.references),
        ):
            lines.extend([section, ""])
            for r in items:
                distance = f" · {r.distanceMiles:.1f} miles" if r.distanceMiles is not None else ""
                lines.extend(
                    [
                        f"{r.address} · {r.county} County · {r.date} · {r.kind}{distance}",
                        f"{dollars(r.price)} · {r.acres or 'unknown'} acres · {dollars(r.pricePerAcre)}/acre",
                        f"{r.zoning} · {r.hotelUse} · {r.notes}",
                        r.source,
                        r.zoningSource,
                        "",
                    ]
                )
            if not items:
                lines.append("None recorded for this selection.\n")
        county = self.land.geography.get(self.countyName(), {})
        if county.get("review_date"):
            lines.extend(
                [
                    "County data coverage",
                    county.get("coverage", ""),
                    f"Review {county['review_date']} · {county.get('pva_review', '')} · "
                    f"{county.get('state_inventory_records_screened', '0')} state site records screened.",
                    county.get("assessor_url", ""),
                    county.get("state_inventory_source", ""),
                ]
            )
        self.showText("Local land evidence", lines)

    def number(self, key):
        value = self.vars[key].get().strip().replace(",", "").removeprefix("$").removesuffix("%")
        if not value:
            return None
        if key == "balloonYears" and value == "At end of amortization":
            return 0.0
        try:
            from math import isfinite

            if key == "loanAmount" and value.lower().endswith(("million", "m")):
                suffix = "million" if value.lower().endswith("million") else "m"
                result = float(value[: -len(suffix)].strip()) * 1_000_000
            else:
                result = float(value)
            if not isfinite(result):
                raise ValueError
            return result
        except ValueError:
            raise ValueError(f"Enter a finite number for {key}.") from None

    def selectedRooms(self):
        low, high = parseRooms(self.vars["roomRange"].get())
        value = self.number("rooms")
        if value is None:
            return low, (low, high)
        if not value.is_integer() or not low <= value <= high:
            raise ValueError(f"Choose a whole room count between {low} and {high}.")
        return int(value), (low, high)

    def compLines(self):
        rooms, span = self.selectedRooms()
        scope = rooms if span[0] == span[1] else span
        v = self.vars
        matches = self.comps.matchSales(
            self.countyName(),
            v["brand"].get(),
            scope,
            v["stage"].get(),
            serviceLevel=v["serviceLevel"].get() or None,
            stayType=v["stayType"].get() or None,
        )
        lines = []
        for key, title in (
            ("exact", "Exact brand in county"),
            ("peers", "Other in-county hotels with comparable service and stay type"),
        ):
            lines.append(f"{title} · {len(matches[key])}")
            for row in matches[key]:
                lines.extend(
                    [
                        f"{row['hotel']} · {row['period']} · {row['brand']}",
                        f"{row['rooms']} rooms · {dollars(row['price'])} · {dollars(row['pricePerRoom'])}/room · {dollars(row['pricePerSqft'])}/sq ft",
                        row["reason"],
                        row["source"],
                        "",
                    ]
                )
                for key, label in (
                    ("hotelRevenue", "Reported hotel revenue"),
                    ("hotelOperatingIncome", "Reported hotel operating income"),
                    ("hotelNetIncome", "Reported hotel net income"),
                    ("sellerNetProceeds", "Seller net proceeds"),
                    ("sellerAccountingGain", "Seller accounting gain"),
                ):
                    if row.get(key) is not None:
                        lines.append(
                            f"{label} · {dollars(row[key])} · {row.get('financePeriod') or 'sale disclosure'}"
                        )
        return lines

    def showComps(self):
        try:
            self.showText("Comparable hotel sales", self.compLines())
        except (ValueError, KeyError) as exc:
            self.status.set(str(exc))

    def showPermits(self):
        from historyInfo.manualHotels import manualCountyBuilds
        from pricing.localCosts import permitDocuments

        lines = [self.countyName() + " County", ""]
        for name, source in permitDocuments(self.directory, self.countyName()):
            lines.extend((name, source, ""))
        lines.extend(
            [
                "Project-specific permit and inspection quotes belong in the itemized budget.",
                "",
                "Local construction disclosures (historical nominal dollars)",
            ]
        )
        buildFile = self.directory / "Kentucky_build_area_evidence.csv"
        projects = []
        if hasResearchCsv(buildFile):
            with openResearchCsv(buildFile) as stream:
                projects = [r for r in csv.DictReader(stream) if r["county"] == self.countyName()]
        for row in projects:
            high = f" to {dollars(float(row['cost_high_usd']))}" if row["cost_high_usd"] else ""
            area = f"{int(row['sqft']):,} sq ft" if row["sqft"] else "Floor area unknown"
            lines.extend(
                [
                    f"{row['hotel']} · {row['period']} · {row['cost_kind'].replace('_', ' ')}",
                    f"{dollars(float(row['cost_usd']))}{high} · {area}",
                    row["cost_scope"],
                    row["cost_source"],
                    "",
                ]
            )
        manualBuilds = manualCountyBuilds(self.directory, self.countyName())
        if manualBuilds:
            lines.append("Recorded locally in Hotel records")
        for row in manualBuilds:
            area = f"{row['sqft']:,} sq ft" if row["sqft"] else "Floor area unknown"
            scope = "Whole hotel" if row["scope"] == "hotel" else "Mixed project or partial amount (reference only)"
            lines.extend((
                f"{row['name']} · {row['period']} · {dollars(row['amount'])} · {area}",
                f"{scope} · Document available {row['availableBy']}", row["sourceNote"], "",
            ))
        if not projects and not manualBuilds:
            lines.append("No reviewed construction disclosure for this county.")
        lines.extend(
            [
                "",
                "National HVS construction-cost survey",
                "https://www.hvs.com/article/10509-hvs-us-hotel-development-cost-survey-2026",
            ]
        )
        self.showText("Permit and project cost sources", lines)

    def showText(self, title, lines):
        popup = tk.Toplevel(self.root)
        popup.title(title)
        top = ScrolledText(popup, wrap="word", font=("Segoe UI", 10), width=84, height=25, padx=10, pady=10)
        top.pack(fill="both", expand=True)
        self.setText(top, "\n".join(lines))

    def setText(self, widget, content):
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", content)
        widget.configure(state="disabled")

    def editMonths(self):
        popup = tk.Toplevel(self.root)
        popup.title(f"{self.countyName()} · Monthly room projections")
        popup.transient(self.root)
        popup.grab_set()
        for i, label in enumerate(("Month", "Occupancy %", "Daily rate $")):
            ttk.Label(popup, text=label).grid(row=0, column=i, padx=5)
        inputs = []
        for i, name in enumerate(calendar.month_abbr[1:]):
            ttk.Label(popup, text=name).grid(row=i + 1, column=0)
            old = self.months[i] if self.months else {}
            pair = []
            for j, key in enumerate(("occupancy", "adr"), 1):
                field = ttk.Entry(popup, width=15)
                field.grid(row=i + 1, column=j, padx=4)
                field.insert(0, old.get(key, self.vars[key].get()))
                pair.append(field)
            inputs.append(pair)

        def apply():
            try:
                values = [{"occupancy": float(a.get()), "adr": float(b.get())} for a, b in inputs]
                if any(not 0 <= v["occupancy"] <= 100 or not 0 <= v["adr"] < float("inf") for v in values):
                    raise ValueError
            except ValueError:
                messagebox.showerror(
                    "Monthly projections",
                    "Enter each month's occupancy (0–100) and daily rate (zero or more).",
                    parent=popup,
                )
                return
            self.months = values
            self.edited()
            self.status.set("Using your 12 monthly projections.")
            popup.destroy()

        def annual():
            self.months = []
            self.edited()
            self.status.set("Using your annual projection.")
            popup.destroy()

        ttk.Button(popup, text="Use annual inputs", command=annual).grid(
            row=13, column=0, columnspan=2, pady=6
        )
        ttk.Button(popup, text="Use these months", command=apply).grid(row=13, column=2, pady=6)

    def taxDialog(self, bookYear=None):
        county = self.countyName()
        latest = readTaxRates(self.directory, county)
        forecastYear = self.vars["year"].get().strip()
        if latest and bookYear is None:
            bookYear = (
                min(int(forecastYear), latest[0]["year"]) if forecastYear.isdigit() else latest[0]["year"]
            )
        rows = readTaxRates(self.directory, county, bookYear) if latest else []
        if not rows:
            self.status.set(f"Enter an annual parcel tax bill for {county} County. Rate data is unavailable.")
            return
        popup = tk.Toplevel(self.root)
        popup.title(f"{county} County · {rows[0]['year']} property taxes")
        popup.transient(self.root)
        popup.grab_set()
        years = [
            year
            for year in range(latest[0]["year"] - 15, latest[0]["year"] + 1)
            if readTaxRates(self.directory, county, year)
        ]
        yearBox = ttk.Combobox(popup, values=years, state="readonly", width=8)
        yearBox.set(str(bookYear))
        yearBox.grid(row=7, column=1, sticky="w", padx=6)
        ttk.Label(popup, text="Published rate book year").grid(row=7, column=0, sticky="w", padx=6)

        def changeYear(event):
            chosen = int(yearBox.get())
            popup.destroy()
            self.taxDialog(chosen)

        yearBox.bind("<<ComboboxSelected>>", changeYear)
        try:
            _, _, _, forecast = self.collectInputs(preview=True)
            basis = forecast["tax"]
        except (KeyError, ValueError, ArithmeticError):
            basis = {}
        defaults = (basis.get("realAssessment"), basis.get("tangibleAssessment"), 0)
        fields = []
        for i, label in enumerate(
            ("Assessed real estate ($)", "Assessed business furniture ($)", "Other flat charges ($)")
        ):
            ttk.Label(popup, text=label).grid(row=i, column=0, sticky="w", padx=6)
            box = ttk.Entry(popup)
            box.grid(row=i, column=1, sticky="ew")
            if defaults[i] is not None:
                box.insert(0, f"{defaults[i]:.2f}")
            fields.append(box)
        ttk.Label(
            popup,
            text="Select the parcel's school, city (if applicable) and special districts. State and countywide rates are included.",
            wraplength=570,
        ).grid(row=3, column=0, columnspan=2, sticky="w", padx=6)
        districts = [r for r in rows if r["kind"] not in ("state", "county")]
        listFrame = ttk.Frame(popup)
        listFrame.grid(row=4, column=0, columnspan=2, sticky="ew", padx=6)
        box = tk.Listbox(
            listFrame,
            height=min(14, max(4, len(districts))),
            selectmode="multiple",
            exportselection=False,
            width=76,
        )
        bar = ttk.Scrollbar(listFrame, command=box.yview)
        box.configure(yscrollcommand=bar.set)
        box.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")
        for r in districts:
            box.insert(
                "end",
                f"{r['kind'].title()} · {r['name']} · real {r['realRate']:g}¢, tangible {r['tangibleRate']:g}¢ per $100",
            )
        for i, district in enumerate(districts):
            if (
                district["kind"] == "school"
                and district["name"].casefold() == f"general {county.casefold()} county"
            ):
                box.selection_set(i)
        notes = " ".join(dict.fromkeys(r.get("notes", "") for r in rows if r.get("notes")))
        ttk.Label(popup, text=notes, wraplength=570).grid(row=5, column=0, columnspan=2, sticky="w", padx=6)

        def apply():
            try:
                chosen = [r for r in rows if r["kind"] in ("state", "county")] + [
                    districts[i] for i in box.curselection()
                ]
                assessments = [float(field.get().replace(",", "")) for field in fields]
                tax = calculatePropertyTax(assessments[0], assessments[1], chosen, assessments[2])
            except ValueError as exc:
                messagebox.showerror("Property tax", str(exc), parent=popup)
                return
            self.vars["propertyTax"].set(f"{tax:.2f}")
            self.taxNote = (
                f"{county}, {rows[0]['year']} district rates · "
                + ", ".join(r["name"] for r in chosen)
                + "\n"
                + rows[0]["source"]
            )
            self.status.set(f"{county} annual property tax {dollars(tax)}.")
            popup.destroy()

        ttk.Button(popup, text="Use calculated tax", command=apply).grid(row=6, column=1, pady=6)

    def rawProjectInputs(self, preview=False, roomOverride=None):
        value = {k: v.get().strip() for k, v in self.vars.items()}
        rooms, span = self.selectedRooms()
        isPercent = value["expenseMethod"] == "Percent of sales"
        inputs = {
            "mode": "build",
            "rooms": roomOverride or rooms,
            "brand": value["brand"],
            "withGc": value["withGc"] == "With GC",
            "operatingExpenseMode": "percent" if isPercent else "fixed",
        }
        if not value["brand"]:
            raise ValueError("Select or enter a hotel brand, or choose Independent.")
        skip = {
            "county",
            "roomRange",
            "rooms",
            "brand",
            "withGc",
            "stage",
            "serviceLevel",
            "stayType",
            "landRecord",
            "budgetType",
            "submarket",
            "latitude",
            "longitude",
            "acres",
            "landQuote",
            "sqft",
            "format",
            "hardBasis",
            "expenseMethod",
        }
        skip.update(
            ("payroll", "admin", "marketing", "utilities", "repairs", "suppliesPerSoldNight")
            if isPercent
            else DEFAULT_OPERATING_RATES
        )
        previewKeys = {
            "year",
            "allInBudget",
            "propertyTax",
            "hardCost",
            "softCost",
            "ffe",
            "buildingBasis",
            "ffeBasis",
            "siteWork",
            "permits",
            "preOpening",
            "financeFees",
            "constructionTax",
            "initialFranchiseFee",
            "constructionMonths",
            "averageConstructionDebt",
            "loanRate",
        }
        for key in self.vars.keys() - skip:
            if preview and key not in previewKeys or str(self.widgets[key].cget("state")) == "disabled":
                continue
            val = self.number(key)
            if val is not None:
                inputs[key] = val
        quote = self.activeQuote()
        if quote is not None:
            inputs.update(
                treasuryDate=quote.date.isoformat(), treasuryRate=quote.rate, treasurySource=quote.source
            )
        if roomOverride is not None:
            for fee, key in (("initialFranchiseFee", "initial"), ("franchisePct", "recurringPct")):
                if value[fee] == self.franchiseDefaults.get(fee):
                    inputs[fee] = franchiseTerms(inputs["brand"], roomOverride)[key]
        if self.months:
            inputs["monthProjections"] = self.months
        return inputs, value, span

    def collectInputs(self, preview=False, roomOverride=None):
        inputs, value, span = self.rawProjectInputs(preview, roomOverride)
        land = self.landEstimate()
        info = projectOutlook(
            self.directory,
            self.countyName(),
            inputs,
            land,
            self.number("acres"),
            value["budgetType"],
            value["format"],
            value["hardBasis"],
            includeHold=not preview,
        )
        if (
            inputs["year"] > date.today().year
            and self.number("landQuote") is None
            and value["budgetType"] == BENCHMARK
        ):
            current = projectOutlook(
                self.directory,
                self.countyName(),
                dict(inputs, year=date.today().year),
                land,
                self.number("acres"),
                BENCHMARK,
                value["format"],
                value["hardBasis"],
            )
            info["currentEstimate"] = current
        if not preview and info["missing"]:
            raise ValueError(" ".join(info["missing"]))
        return info["inputs"], land, span, info

    def calculate(self):
        try:
            inputs, est, span, info = self.collectInputs()
            r = calculateRoi(inputs)
            county = self.countyName()
            sqft = self.number("sqft")
            if sqft is not None and (sqft <= 0 or not sqft.is_integer()):
                raise ValueError("Floor area must be a positive whole number.")
            comps = self.compLines()
            basis = est.status
            contractor = "GC" if inputs["withGc"] else "owner-builder"
            design = (
                f"{inputs['brand']} · {inputs['rooms']} rooms · {int(inputs['year'])} / "
                f"{int(inputs['holdYears'])} years · {self.vars['budgetType'].get()} · {contractor}"
            )
            state = self.projectState()
            if self.recordIds.get(state["landRecord"]):
                state["parcelId"] = self.recordIds[state["landRecord"]]
            acreage = self.number("acres")
            design += f" · {acreage:g} ac" if acreage is not None else " · quoted site, acreage unspecified"
            if sqft is not None:
                design += f" · {sqft:,.0f} sq ft"
            note = f"{county} County · {design}"
            from pricing.roiViews import percent

            self.headline.set(f"{percent(r['cashOnCash'])} annual cash-on-cash return")
            landLine = f"{basis.capitalize()} · projected site cost {dollars(info['landPrice'])}"
            if est.status == "listing scenario":
                recordId = self.recordIds.get(state["landRecord"])
                parcel = next(
                    (
                        v
                        for v in est.records
                        if v.kind == "listing" and (not recordId or v.recordId == recordId)
                    ),
                    None,
                )
                if parcel:
                    landLine += f" · whole listing at {parcel.address}, {parcel.acres:g} acres"
            lines = [note, landLine, est.basisNote]
            if est.amount is None:
                lines.append("All-in budget supplied. The land allocation is unknown.")
            if est.lowPerAcre is not None:
                lines.append(
                    f"Local closed-sale range {dollars(est.lowPerAcre)}–{dollars(est.highPerAcre)}/acre."
                )
            lines.extend(self.outlookLines(info))
            lines += roiReport(r)
            if span[0] != span[1]:
                lines.extend(
                    [
                        "",
                        "Room-range sensitivity · same site, operating budgets and financing",
                        "Rooms    |    Annual revenue    |    Cash-on-cash return",
                    ]
                )
                for count in sorted({span[0], inputs["rooms"], (span[0] + span[1]) // 2, span[1]}):
                    try:
                        altered, _, _, _ = self.collectInputs(roomOverride=count)
                        alternative = calculateRoi(altered)
                        lines.append(
                            f"{count}    {dollars(alternative['totalRevenue'])}    {percent(alternative['cashOnCash'])}"
                        )
                    except ValueError as exc:
                        lines.append(f"{count}    {exc}")
            if self.service is not None:
                lines += ["", "Statewide sale-price classifier"]
                lines.append(projectGuidelineText(inputs["rooms"], r["months"]))
                try:
                    prediction = self.service.estimate(
                        county,
                        rooms=inputs["rooms"],
                        sqft=int(sqft) if sqft else None,
                        brand=inputs["brand"],
                    )
                    lines.append(
                        f"{prediction['tier']} tier · {prediction['band']} · {prediction['localCount']} in-county training sales out of {prediction['trainCount']}."
                    )
                    lines.append(self.service.historicalScores())
                except ValueError as exc:
                    lines.append(str(exc))
            lines += ["", "Observed hotel sales"] + comps
            self.setText(self.results, "\n".join(lines))
            review = {
                "county": county,
                "design": design,
                "basis": basis,
                "land": info["landPrice"],
                "landMethod": info["landMethod"],
                "propertyTax": inputs["propertyTax"],
                "cashOnCash": r["cashOnCash"],
                "holdProfit": r["exitValues"][9.5]["profit"],
                "state": state,
                "months": self.months,
                "taxNote": self.taxNote,
            }
            self.reviews[(county, design)] = review
            self.countyInputs[county] = self.localInputs()
            self.map.refresh(self.number("acres") or 2, self.reviews, design)
            self.status.set(
                f"{county} · {inputs['rooms']} rooms · return calculated. Select another county to compare."
            )
            self.lastRun = r
            self.selectTab("Results")
        except (ValueError, KeyError, OSError, ArithmeticError) as exc:
            self.status.set(str(exc))
            self.headline.set("Inputs needed")
            return False
        return True

    def saveReviews(self):
        import json

        if not self.reviews:
            self.status.set("Calculate at least one county before saving.")
            return
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title="Save county comparison",
            defaultextension=".json",
            filetypes=[("Hotel comparison", "*.json")],
            initialfile="Kentucky hotel comparison.json",
        )
        if path:
            data = {
                "version": 1,
                "projects": [
                    {"state": r["state"], "months": r["months"], "taxNote": r["taxNote"]}
                    for r in self.reviews.values()
                ],
            }
            try:
                from tempfile import NamedTemporaryFile

                with NamedTemporaryFile("w", encoding="utf-8", dir=Path(path).parent, delete=False) as stream:
                    temporary = Path(stream.name)
                    try:
                        json.dump(data, stream, indent=2)
                    except (OSError, ValueError, TypeError):
                        stream.close()
                        temporary.unlink(missing_ok=True)
                        raise
                try:
                    temporary.replace(path)
                finally:
                    temporary.unlink(missing_ok=True)
                self.status.set(f"Saved {len(data['projects'])} county scenarios.")
            except OSError as exc:
                self.status.set(str(exc))

    def loadReviews(self):
        import json

        path = filedialog.askopenfilename(
            parent=self.root, title="Open county comparison", filetypes=[("Hotel comparison", "*.json")]
        )
        if not path:
            return
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            if data["version"] != 1 or not isinstance(data["projects"], list):
                raise ValueError("Unsupported comparison file.")
            builds = []
            skipped = 0
            for i, project in enumerate(data["projects"], 1):
                mode = project["state"].get("mode")
                if mode == "Buy existing":
                    skipped += 1
                elif mode == "Build new":
                    builds.append((i, project))
                else:
                    raise ValueError(f"Unrecognized project type in saved project {i}.")
            if not builds:
                raise ValueError("The comparison contains no new-build projects.")
        except (ValueError, TypeError, AttributeError, KeyError, OSError) as exc:
            self.status.set(f"Could not open the comparison. {exc}")
            return

        from copy import deepcopy

        previousQuote = self.treasuryQuote, self.quoteAsOf, self.pinnedQuoteYear
        previousState = self.projectState()
        previousMonths, previousNote = self.months, self.taxNote
        previousReviews, previousCounties = self.reviews, deepcopy(self.countyInputs)
        previousDesign = self.map.design.get()
        previousAcres = self.map.acres
        previousTab = self.tabs.tab(self.tabs.select(), "text")
        previousRun = self.lastRun
        previousText = self.results.get("1.0", "end-1c")
        previousHeadline = self.headline.get()
        try:
            self.reviews = {}
            self.countyInputs = {}
            for i, project in builds:
                state = project["state"]
                if state["county"] not in self.countyLabels:
                    raise ValueError(f"Unknown county in saved project {i}.")
                self.applyState(state, project.get("months", []), project.get("taxNote", ""))
                if state.get("landRecord") and not self.vars["landRecord"].get():
                    raise ValueError(f"Project {i}: the saved land parcel no longer qualifies for this site.")
                if not self.calculate():
                    raise ValueError(f"Project {i}: {self.status.get()}")
            self.selectTab("County map")
            message = f"Recalculated {len(builds)} saved new-build project(s)."
            if skipped:
                message += f" Skipped {skipped} existing-hotel purchase project(s)."
            self.status.set(message)
        except (ValueError, TypeError, AttributeError, KeyError, OSError) as exc:
            self.reviews = previousReviews
            self.applyState(previousState, previousMonths, previousNote, draftQuote=previousQuote)
            self.countyInputs = previousCounties
            self.map.refresh(previousAcres, self.reviews, previousDesign)
            self.selectTab(previousTab)
            self.lastRun = previousRun
            self.headline.set(previousHeadline)
            self.setText(self.results, previousText)
            self.status.set(f"Could not open the comparison. {exc}")

    def findAddress(self):
        county = self.countyName()
        file = self.directory / "Kentucky_hotel_source_records.csv"
        sites = {}
        if hasResearchCsv(file):
            with openResearchCsv(file) as stream:
                for row in csv.DictReader(stream):
                    if (
                        row["county"] == county
                        and row["street"]
                        and row.get("latitude")
                        and row.get("longitude")
                    ):
                        name = f"{row['street']} · {row['city']}"
                        sites.setdefault(name, set()).add((row["latitude"], row["longitude"]))
        popup = tk.Toplevel(self.root)
        popup.title(f"Find a recorded site in {county} County")
        popup.transient(self.root)
        popup.grab_set()
        ttk.Label(
            popup, text="Search a recorded hotel address, or enter site coordinates on the project form."
        ).pack(anchor="w", padx=6)
        term = tk.StringVar()
        entry = ttk.Entry(popup, textvariable=term)
        entry.pack(fill="x", padx=6, pady=4)
        matches = tk.Listbox(popup, width=70, height=12)
        matches.pack(fill="both", expand=True)

        def search(*_):
            matches.delete(0, "end")
            for name, points in sorted(sites.items()):
                if len(points) == 1 and term.get().casefold() in name.casefold():
                    matches.insert("end", name)

        def use():
            if matches.curselection():
                address = matches.get(matches.curselection()[0])
                lat, lon = next(iter(sites[address]))
                self.vars["latitude"].set(lat)
                self.vars["longitude"].set(lon)
                self.reviewLand()
                popup.destroy()

        term.trace_add("write", search)
        matches.bind("<Double-1>", lambda e: use())
        ttk.Button(popup, text="Use selected site", command=use).pack(anchor="e")
        search()
        entry.focus_set()

    def exampleProject(self):
        if not messagebox.askyesno(
            "Example project",
            "Load a hypothetical 90-room Hampton budget and operating forecast into the form? This replaces the displayed inputs.",
            parent=self.root,
        ):
            return
        self.quoteAsOf = None
        self.pinnedQuoteYear = None
        self.vars["brand"].set("Hampton Inn")
        self.vars["budgetType"].set("All-in budget")
        self.vars["withGc"].set("With GC")
        self.updateBudgetMethod()
        for key, value in {
            "expenseMethod": "Percent of sales",
            **DEFAULT_OPERATING_RATES,
            "roomRange": 90,
            "rooms": "",
            "sqft": "",
            "allInBudget": 14000000,
            "acres": 2,
            "occupancy": 65,
            "adr": 140,
            "propertyTax": "" if readTaxRates(self.directory, self.countyName()) else 100000,
            "payroll": 620000,
            "admin": 110000,
            "marketing": 60000,
            "utilities": 115000,
            "repairs": 75000,
            "ownerEquityPct": 20,
            "loanAmount": "",
            "loanRate": "",
            "balloonYears": 7,
            "refinanceRate": "",
            "loanYears": 25,
            "holdYears": 5,
            "buildingBasis": 9500000,
            "ffeBasis": 850000,
            "landQuote": "",
            "submarket": "",
            "latitude": "",
            "longitude": "",
            "suppliesPerSoldNight": 8,
            "otherOperating": 0,
            "targetRoomRevenue": "",
            "openingOffer": "",
            "reservePct": 5,
            "insurancePct": 4,
            "managementPct": 4,
            "franchisePct": 15,
            "saleCostPct": 2,
            "stage": "established",
            "serviceLevel": "",
            "stayType": "",
        }.items():
            self.vars[key].set(value)
        self.updateExpenses()
        self.months = []
        self.taxNote = "Illustrative annual property tax." if self.vars["propertyTax"].get() else ""
        self.reviewLand(quiet=True)
        self.status.set(
            "Illustrative 90-room project loaded. Edit the assumptions or choose Calculate return."
        )
        self.selectTab("Project")

    def compareCounties(self):
        """Use an owner's common design, costs and loan with each county's local inputs."""
        popup = tk.Toplevel(self.root)
        popup.title("Compare the same hotel across counties")
        ttk.Label(
            popup,
            text="Enter each county’s expected occupancy and daily rate. The app calculates local land and property tax where data is available, using the current hotel design, operating assumptions and loan.",
            wraplength=760,
        ).pack(anchor="w", padx=8, pady=6)
        ttk.Label(
            popup,
            text="Enter one county per line. Leave the land price blank to use local parcel evidence.",
            wraplength=760,
        ).pack(anchor="w", padx=8)
        box = ScrolledText(popup, height=10, width=88, wrap="none")
        box.pack(fill="both", expand=True, padx=8, pady=4)
        columns = ("county", "occupancy", "adr", "propertyTax", "landQuote")
        box.insert("1.0", ",".join(columns) + "\n")
        editor = ttk.Frame(popup, padding=6)
        editor.pack(fill="x", before=box)
        edits = {}
        for i, (key, label) in enumerate(
            zip(
                columns,
                ("County", "Occupancy %", "Daily rate $", "Tax override $", "Land override $"),
            )
        ):
            ttk.Label(editor, text=label).grid(row=0, column=i, sticky="w")
            var = tk.StringVar()
            edits[key] = var
            if key == "county":
                widget = ttk.Combobox(
                    editor, textvariable=var, values=self.land.counties, state="readonly", width=15
                )
            else:
                widget = ttk.Entry(editor, textvariable=var, width=10)
            widget.grid(row=1, column=i, padx=2, sticky="ew")

        def addRow():
            import io

            if not edits["county"].get():
                error.set("Choose a county to add.")
                return
            line = io.StringIO()
            csv.writer(line, lineterminator="").writerow(
                edits[key].get().strip().replace(",", "") for key in columns
            )
            box.insert("end-1c", line.getvalue() + "\n")
            for var in edits.values():
                var.set("")

        ttk.Button(editor, text="Add county", command=addRow).grid(row=1, column=len(columns), padx=3)
        error = tk.StringVar()
        ttk.Label(popup, textvariable=error, wraplength=740).pack(anchor="w", padx=8)

        def run():
            import io

            records = csv.DictReader(io.StringIO(box.get("1.0", "end").strip()))
            if tuple(records.fieldnames or ()) != columns:
                error.set("Keep the five column headers. Enter dollar amounts without thousands separators.")
                return
            template = self.projectState()
            candidates = []
            for i, row in enumerate(records, 2):
                try:
                    name = next(
                        (
                            n
                            for n in self.land.counties
                            if n.casefold()
                            == (row["county"] or "").strip().removesuffix(" County").casefold()
                        ),
                        None,
                    )
                    if (
                        not name
                        or None in row
                        or not all((row[k] or "").strip() for k in ("occupancy", "adr"))
                    ):
                        raise ValueError("Enter a Kentucky county, occupancy and daily rate.")
                    state = dict(template)
                    state.update({k: (row[k] or "").strip() for k in columns[1:]})
                    state.update(
                        county=next(k for k, v in self.countyLabels.items() if v == name),
                        submarket="",
                        landRecord="",
                        latitude="",
                        longitude="",
                        targetRoomRevenue="",
                        localLodgingPct="",
                        taxableRoomSharePct="",
                    )
                    candidates.append((i, state))
                except ValueError as exc:
                    error.set(f"Line {i} · {exc}")
                    return
            if not candidates:
                error.set("Enter one or more county rows below the header.")
                return
            failures = []
            for i, state in candidates:
                self.applyState(
                    state, [], "Owner-entered annual property tax." if state.get("propertyTax") else ""
                )
                if not self.calculate():
                    failures.append(f"Line {i}: {self.status.get()}")
            self.map.display.set("Cash-on-cash return")
            self.selectTab("County map")
            if failures:
                error.set(f"{len(candidates) - len(failures)} calculated. " + "  ".join(failures))
            else:
                self.status.set(
                    f"Compared {len(candidates)} county scenarios. Rows rank by cash-on-cash return within each land-price basis."
                )
                popup.destroy()

        ttk.Button(popup, text="Calculate county rows", command=run).pack(anchor="e", padx=8, pady=5)

    def projectState(self):
        state = {key: var.get() for key, var in self.vars.items()}
        state["mode"] = "Build new"
        if self.treasuryQuote:
            state.update(
                treasuryDate=self.treasuryQuote.date.isoformat(), treasuryRate=self.treasuryQuote.rate
            )
        return state

    def applyState(self, state, months, taxNote, *, draftQuote=None):
        state = dict(state)
        if state.get("mode") != "Build new":
            raise ValueError("Choose a saved new-build project.")
        # Earlier comparisons treated a blank loan as all equity, and had no balloon.
        if "ownerEquityPct" not in state:
            state.update(
                ownerEquityPct="20",
                loanAmount=state.get("loanAmount") or "0",
                loanRate=state.get("loanRate") or "7.25",
                balloonYears="0",
                refinanceRate="",
            )
        for key, default in (
            ("loanAmount", ""),
            ("loanRate", ""),
            ("refinanceRate", ""),
            ("balloonYears", "7"),
        ):
            state.setdefault(key, default)
        if str(state["balloonYears"]) == "0":
            state["balloonYears"] = "At end of amortization"
        state.setdefault("expenseMethod", "Annual dollars")
        state.setdefault("hardBasis", PROJECT_DOLLARS)
        state.setdefault("format", "From brand")
        self.vars["county"].set(state["county"])
        self.countyChanged()
        for key in ("budgetType", "brand"):
            self.vars[key].set(state[key])
        self.updateBudgetMethod()
        for key in self.vars.keys() & state.keys():
            self.vars[key].set(state[key])
        self.updateExpenses()
        self.months = months
        self.taxNote = taxNote
        self.quoteRevision += 1
        self.quoteAsOf = None
        self.pinnedQuoteYear = None
        self.treasuryQuote = None
        if draftQuote is not None:
            self.treasuryQuote, self.quoteAsOf, self.pinnedQuoteYear = draftQuote
        elif state.get("treasuryDate") is not None and state.get("treasuryRate") is not None:
            asOf = self.benchmarkDate()
            savedDate = date.fromisoformat(state["treasuryDate"])
            if savedDate > asOf:
                raise ValueError("The saved Treasury observation falls after the project financing date.")
            savedRate = readAmount(state, "treasuryRate", maximum=98)
            self.treasuryQuote = TreasuryQuote(savedDate, savedRate)
            self.pinnedQuoteYear = int(self.number("year"))
            self.quoteAsOf = asOf
        self.reviewLand(quiet=True)
        if state.get("parcelId"):
            self.vars["landRecord"].set(
                next(
                    (label for label, recordId in self.recordIds.items() if recordId == state["parcelId"]), ""
                )
            )
            self.reviewLand(quiet=True)
