"""Native editor for local hotel profiles and dated construction and sale records."""

import re
import sqlite3
from decimal import Decimal, InvalidOperation
import tkinter as tk
from tkinter import messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from historyInfo.hotelCatalog import MAP_SITE_ID, MARKET_SITE_ID, REGIONAL_GROUPS, WEBSITE_CHECKS, listCatalogSites, readCatalogRecords, saveCatalogRecord, syncCatalog
from historyInfo.hotelDimensions import formattedCount, listDatedHotelDimensions, listWebsiteSummaries, recordDimensions
from historyInfo.manualHotels import listManualHotels, readManualHotel, saveManualHotel


EVENT_KINDS = {"Completed construction": "build", "Closed sale": "sale"}
EVENT_SCOPES = {"Hotel only": "hotel", "Mixed project / portfolio / partial amount": "mixed_project"}
PAGE_SIZE = 100
DATA_ERRORS = (ValueError, OSError, sqlite3.Error, KeyError)


def fieldLabel(key):
    labels = {
        "period_or_date": "Event date", "sqft": "Floor area (sq ft)", "listed_rooms": "Listed room count",
        "value": "Recorded value", "openingPeriod": "Opening date", "sourceNote": "Source note",
        "zip5": "ZIP code", "standalone": "Standalone hotel sale", "comparable": "Eligible comparable",
        "use_for_size_model": "Use for floor-area model",
        "realRate": "Real estate tax (cents per $100 assessed)",
        "tangibleRate": "Business equipment tax (cents per $100 assessed)",
    }
    if key in labels:
        return labels[key]
    words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", key.replace("_", " ")).split()
    names = {"usd": "USD", "url": "URL", "id": "ID", "ids": "IDs", "ffe": "FF&E", "pct": "(%)",
             "sqft": "(sq ft)", "fips": "FIPS", "adr": "ADR", "revpar": "RevPAR", "ebitda": "EBITDA"}
    label = " ".join(names.get(word.casefold(), word.lower()) for word in words)
    return label[:1].upper() + label[1:]


def displayValue(key, value):
    text = str(value or "")
    moneyFields = {"price", "hotelRevenue", "hotelOperatingExpenses", "hotelOperatingIncome",
                   "hotelNetIncome", "sellerNetProceeds", "sellerAccountingGain"}
    if text and (key.endswith("_usd") or key in moneyFields):
        try:
            amount = Decimal(text)
            if amount.is_finite():
                return f"${amount:,.2f}".removesuffix(".00")
        except InvalidOperation:
            pass
    return text


def catalogSummary(record):
    fields = record["values"]
    def first(keys):
        return next((fields[k] for k in keys if fields.get(k)), "")
    detail = first(("metric", "kind", "cost_kind", "cost_basis", "category", "brand", "status",
                    "service", "report_type", "listed_name", "mapped_name", "hotel_name",
                    "hotel", "report_label", "source_scope_note", "note"))
    period = first(("period_or_date", "sale_date", "sale_period", "period", "event_date", "opening_period",
                    "openingPeriod", "cost_year", "documented_build_year", "year", "source_date", "availableBy"))
    money = ""
    for key in ("sale_price_usd", "price", "price_usd", "estimated_sale_usd", "appraisal_usd", "project_total_usd",
                "cost_usd", "certified_eligible_cost_usd", "hotel_component_usd"):
        if fields.get(key):
            money = displayValue(key, fields[key])
            break
    if fields.get("metric"):
        detail = fieldLabel(fields["metric"])
        if fields.get("unit", "").upper() == "USD":
            money = displayValue("price", fields.get("value"))
    if fields.get("occupancy_pct"):
        detail = f"{fields['occupancy_pct']}% occupancy"
        rate = first(("adr_usd", "room_rate_usd"))
        if rate:
            money = displayValue("price", rate) + " ADR"
    edited = "Yes" if record["original"] != fields else ""
    if record["source"] == WEBSITE_CHECKS:
        status = fields.get("status", "").replace("_", " ").capitalize()
        if record["original"].get("status") == "Audit summary":
            status = "Dated audit summary"
        return (status, fields.get("source", ""), fields.get("as_of") or fields.get("checked_on") or "",
                "", edited, *recordDimensions(record))
    return record["label"], detail, period, money, edited, *recordDimensions(record)


def regionalSummary(record):
    values = record["values"]
    def first(*keys):
        return next((values[k] for k in keys if values.get(k)), "")
    area = first("county", "area", "district", "market")
    if record["source"].startswith("Lexington_") and area:
        area = "Lexington · " + area
    detail = first("address", "name", "neighbor", "document", "case_name", "scenario", "cbsa_title", "basis",
                   "rate_basis", "series", "coverage_note", "directory_coverage", "site_reference")
    when = first("date", "year", "period", "as_of", "available_by", "checked", "review_date", "reviewed_through",
                 "land_sale_date")
    number = ""
    if "realRate" in values and values["realRate"]:
        number = f"{values['realRate']}¢ / $100"
    elif values.get("index"):
        number = values["index"]
    else:
        for key in ("price", "historical_or_asking_allowance_usd", "land_budget", "annualized_noi_after_reserve_usd",
                    "conditional_build_and_sell_profit", "room_rate_usd"):
            if values.get(key):
                number = displayValue("price", values[key])
                break
    return area, detail or record["label"], when, number, "Yes" if record["original"] != values else ""


class CatalogRecordWindow:
    """Field-by-field inspection and correction of one stored source row."""
    def __init__(self, parent, directory, record, title, onSaved):
        self.window = tk.Toplevel(parent)
        self.window.title(record["label"] + " · " + title)
        self.window.transient(parent)
        self.window.geometry(f"{min(720, self.window.winfo_screenwidth() - 30)}x"
                             f"{min(610, self.window.winfo_screenheight() - 70)}")
        self.directory, self.record, self.onSaved = directory, record, onSaved
        self.key = None
        self.status = tk.StringVar(self.window)
        self.currentLabel = tk.StringVar(self.window)
        self.original = tk.StringVar(self.window)
        body = ttk.Frame(self.window, padding=10)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(1, weight=1)
        sourceLabel = record["source"]
        if record["source"] == WEBSITE_CHECKS and record["original"].get("status") == "Audit summary":
            sourceLabel = "Dated audit summary. To update a measurement, edit the individual website check."
        ttk.Label(body, text=sourceLabel, wraplength=600).grid(row=0, column=0, sticky="w", pady=(0, 6))
        self.table = HotelRecordsWindow.makeTable(body, 1, ("Field", "Saved value"), (210, 420), height=7)
        self.table.bind("<<TreeviewSelect>>", self.selectField)
        ttk.Label(body, textvariable=self.currentLabel).grid(row=2, column=0, sticky="w", pady=(8, 2))
        self.value = ScrolledText(body, height=4, wrap="word", undo=True, width=20)
        self.value.grid(row=3, column=0, sticky="ew")
        self.imported = ScrolledText(body, height=2, wrap="word", width=20)
        self.imported.grid(row=4, column=0, sticky="ew", pady=3)
        buttons = ttk.Frame(body)
        buttons.grid(row=5, column=0, sticky="w", pady=4)
        review = record.get("identityReview")
        if review:
            documents = "\n\n".join(doc["title"] for doc in review["documents"])
            explanation = review["note"] + "\n\n" + documents
            ttk.Button(buttons, text="Hotel match evidence", command=lambda: messagebox.showinfo(
                "Hotel match evidence", explanation, parent=self.window)).pack(side="left", padx=(0, 6))
        self.saveButton = ttk.Button(buttons, text="Save correction", command=self.saveField)
        self.saveButton.pack(side="left")
        ttk.Button(buttons, text="Close", command=self.close).pack(side="left", padx=6)
        ttk.Label(body, textvariable=self.status, wraplength=625).grid(row=6, column=0, sticky="w")
        self.populate()
        self.window.protocol("WM_DELETE_WINDOW", self.close)

    def populate(self):
        self.table.delete(*self.table.get_children())
        values = self.record["values"]
        fields = sorted(values, key=lambda key: (
            key not in self.record["editableFields"], values[key] in ("", None)
        ))
        for key in fields:
            text = displayValue(key, values[key]).replace("\n", " ")
            self.table.insert("", "end", iid=key, values=(fieldLabel(key), text))
        if fields:
            self.showField(self.key if self.key in fields else fields[0])

    def showField(self, key):
        self.key = key
        self.table.selection_set(key)
        self.table.see(key)
        editable = key in self.record["editableFields"]
        self.currentLabel.set(fieldLabel(key) + ("" if editable else " (read-only)"))
        self.value.configure(state="normal")
        self.value.delete("1.0", "end")
        self.value.insert("1.0", self.record["values"].get(key) or "")
        self.value.edit_reset()
        self.value.configure(state="normal" if editable else "disabled")
        self.saveButton.configure(state="normal" if editable else "disabled")
        initial = self.record["original"].get(key, "")
        changed = initial != self.record["values"].get(key)
        self.original.set("Imported value · " + (displayValue(key, initial) or "(blank)") if changed else "")
        if changed:
            self.imported.grid()
            self.imported.configure(state="normal")
            self.imported.delete("1.0", "end")
            self.imported.insert("1.0", self.original.get())
            self.imported.configure(state="disabled")
        else:
            self.imported.grid_remove()

    def canDiscard(self):
        if self.key is None or self.value.get("1.0", "end-1c") == (self.record["values"].get(self.key) or ""):
            return True
        return messagebox.askyesno("Unsaved correction", "Discard this field change?", parent=self.window)

    def selectField(self, *_):
        selection = self.table.selection()
        if not selection or selection[0] == self.key:
            return
        if self.canDiscard():
            self.showField(selection[0])
            self.status.set("")
        else:
            self.table.selection_set(self.key)

    def saveField(self):
        if self.key not in self.record["editableFields"]:
            return False
        value = self.value.get("1.0", "end-1c").strip()
        if value == self.record["values"].get(self.key):
            self.status.set("This field already has that value.")
            return True
        try:
            self.record = saveCatalogRecord(self.directory, self.record, {self.key: value})
        except DATA_ERRORS as exc:
            self.status.set(str(exc))
            return False
        self.populate()
        try:
            self.onSaved()
        except DATA_ERRORS as exc:
            self.status.set(f"Saved in the database. Could not refresh the display. {exc}")
            return True
        self.status.set("Correction saved.")
        return True

    def close(self):
        if self.canDiscard():
            self.window.destroy()


class HotelRecordsWindow:
    def __init__(self, parent, directory, counties, service, onSaved):
        self.window = tk.Toplevel(parent)
        self.window.title("Hotel records")
        self.window.geometry(
            f"{min(1180, self.window.winfo_screenwidth() - 30)}x{min(710, self.window.winfo_screenheight() - 65)}"
        )
        self.directory, self.counties, self.service, self.onSaved = (
            directory,
            tuple(counties),
            service,
            onSaved,
        )
        self.hotel = self.observation = self.siteId = None
        self.listings = {}
        self.manual = {}
        self.directorySites = {}
        self.datedSizes = {}
        self.websiteSummaries = {}
        self.catalogRows = []
        self.catalogText = []
        self.filteredRows = []
        self.catalogStart = 0
        self.catalogSite = None
        self.regionalIds = {groupId for _, groupId in REGIONAL_GROUPS}
        self.catalogPlace = tk.StringVar(self.window, "All locations")
        self.catalogQuery = tk.StringVar(self.window)
        self.catalogCount = tk.StringVar(self.window)
        self.siteCount = tk.StringVar(self.window)
        self.search = tk.StringVar(self.window)
        self.heading = tk.StringVar(self.window, "New hotel")
        self.sizeSummary = tk.StringVar(self.window)
        self.status = tk.StringVar(self.window)
        self.profile = {}
        self.entry = {}

        body = ttk.Frame(self.window, padding=10)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)
        body.columnconfigure(1, weight=2)
        body.rowconfigure(0, weight=1)
        left = ttk.Frame(body, padding=(0, 0, 8, 0))
        left.grid(row=0, column=0, sticky="nsew")
        left.columnconfigure(0, weight=1)
        left.rowconfigure(2, weight=1)
        ttk.Label(left, text="Find by hotel, street or county").grid(row=0, column=0, sticky="w")
        ttk.Entry(left, textvariable=self.search).grid(row=1, column=0, sticky="ew", pady=(3, 8))
        self.matches = self.makeTable(left, 2, ("Hotel", "County", "Rooms", "Area (sq ft)"),
                                      (173, 80, 100, 146), horizontal=True)
        self.matches.bind("<<TreeviewSelect>>", self.selectListedHotel)
        ttk.Button(left, text="New hotel", command=self.newHotel).grid(row=3, column=0, sticky="w", pady=6)
        ttk.Button(left, text="Louisville case study", command=self.showCaseStudy).grid(
            row=4, column=0, sticky="w"
        )

        other = ttk.Menubutton(left, text="Other records")
        other.grid(row=5, column=0, sticky="w", pady=4)
        menu = tk.Menu(other, tearoff=False)
        for label, groupId in (("Unmatched hotel records", None), ("Map observations", MAP_SITE_ID),
                               ("Market reports", MARKET_SITE_ID)):
            menu.add_command(label=label, command=lambda groupId=groupId, label=label: self.showCatalogGroup(groupId, label))
        regional = tk.Menu(menu, tearoff=False)
        for label, groupId in REGIONAL_GROUPS:
            regional.add_command(label=label, command=lambda groupId=groupId, label=label:
                                 self.showCatalogGroup(groupId, label))
        menu.add_cascade(label="County and study data", menu=regional)
        other.configure(menu=menu)
        ttk.Label(left, textvariable=self.siteCount).grid(row=6, column=0, sticky="w")

        right = ttk.Frame(body)
        right.grid(row=0, column=1, sticky="nsew")
        ttk.Label(right, textvariable=self.heading, font=("Segoe UI", 13, "bold"), wraplength=440).pack(
            anchor="w", pady=(0, 5)
        )
        self.sizeLabel = ttk.Label(right, textvariable=self.sizeSummary, wraplength=550)
        self.pages = ttk.Notebook(right)
        self.pages.pack(fill="both", expand=True)
        details = ttk.Frame(self.pages, padding=8)
        eventsPage = ttk.Frame(self.pages, padding=8)
        self.recordsPage = ttk.Frame(self.pages, padding=8)
        self.pages.add(self.recordsPage, text="Existing records")
        self.pages.add(details, text="Hotel details")
        self.pages.add(eventsPage, text="Manual entries")
        catalog = self.recordsPage
        catalog.columnconfigure(0, weight=1)
        catalog.rowconfigure(2, weight=1)
        ttk.Label(catalog, text="Filter source records").grid(row=0, column=0, sticky="w")
        filters = ttk.Frame(catalog)
        filters.grid(row=1, column=0, sticky="ew", pady=(3, 7))
        self.placeBox = ttk.Frame(filters)
        self.placeSelector = ttk.Combobox(self.placeBox, textvariable=self.catalogPlace, state="readonly",
                                          width=15, values=("All locations",))
        self.placeSelector.pack()
        self.placeSelector.bind("<<ComboboxSelected>>", self.filterCatalogRecords)
        ttk.Entry(filters, textvariable=self.catalogQuery).pack(side="left", fill="x", expand=True)
        self.catalogTree = self.makeTable(catalog, 2, ("Record type", "Detail", "Date", "Amount", "Edited",
                                                       "Rooms", "Area (sq ft)"),
                                          (132, 109, 85, 89, 48, 117, 225), height=6, horizontal=True)
        actions = ttk.Frame(catalog)
        actions.grid(row=3, column=0, sticky="ew", pady=6)
        self.openRecordButton = ttk.Button(actions, text="View or edit record", command=self.openCatalogRecord,
                                           state="disabled")
        self.openRecordButton.pack(side="left")
        self.paging = ttk.Frame(actions)
        self.previousPage = ttk.Button(self.paging, text="Previous",
                                       command=lambda: self.showCatalogPage(max(0, self.catalogStart - PAGE_SIZE)))
        self.previousPage.pack(side="left", padx=(5, 2))
        self.nextPage = ttk.Button(self.paging, text="Next",
                                   command=lambda: self.showCatalogPage(self.catalogStart + PAGE_SIZE))
        self.nextPage.pack(side="left")
        ttk.Label(actions, textvariable=self.catalogCount).pack(side="left", padx=(8, 0))
        self.catalogTree.bind("<<TreeviewSelect>>", lambda _: self.openRecordButton.configure(
            state="normal" if self.catalogTree.selection() else "disabled"))
        self.catalogTree.bind("<Double-1>", self.openCatalogRecord)
        self.catalogTree.bind("<Return>", self.openCatalogRecord)
        self.catalogHint = ttk.Label(catalog, wraplength=440)
        self.catalogHint.grid(row=4, column=0, sticky="w")
        self.catalogQuery.trace_add("write", self.filterCatalogRecords)
        eventsPage.rowconfigure(0, weight=1)
        eventsPage.columnconfigure(0, weight=1)
        canvas = tk.Canvas(eventsPage, highlightthickness=0, width=380, height=340, takefocus=False)
        canvas.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(eventsPage, orient="vertical", command=canvas.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        canvas.configure(yscrollcommand=scrollbar.set)
        events = ttk.Frame(canvas)
        item = canvas.create_window(0, 0, anchor="nw", window=events)
        canvas.bind("<Configure>", lambda event: canvas.itemconfigure(item, width=event.width))
        events.bind("<Configure>", lambda _: canvas.configure(scrollregion=canvas.bbox("all")))
        for page in (details, events):
            page.columnconfigure((0, 1), weight=1, uniform="fields")
        self.detailsPage, self.eventsPage = details, eventsPage
        for i, (key, label) in enumerate(
            (
                ("name", "Hotel name"),
                ("county", "Kentucky county"),
                ("street", "Street address"),
                ("city", "City"),
                ("rooms", "Current room count"),
                ("sqft", "Whole-hotel floor area (sq ft)"),
            )
        ):
            self.field(
                details,
                self.profile,
                key,
                label,
                i // 2,
                i % 2,
                options=self.counties if key == "county" else None,
            )
        self.field(details, self.profile, "notes", "Property notes", 3, 0, wide=True, multiline=True)
        ttk.Button(details, text="Save hotel details", command=self.saveProfile).grid(
            row=4, column=0, sticky="w", pady=8
        )
        ttk.Label(details, text="Use guest rooms and total hotel floor area across all floors. "
                  "Leave unknown values blank. Dated measurements belong in the sale or construction entry.",
                  wraplength=480).grid(row=5, column=0, columnspan=2, sticky="w")

        self.history = self.makeTable(
            events, 0, ("Record", "Period", "Scope", "Amount ($)", "Rooms", "Area (sq ft)"),
            (110, 78, 88, 100, 55, 90), height=3, span=2, horizontal=True
        )
        self.history.bind("<<TreeviewSelect>>", self.selectObservation)
        ttk.Button(events, text="New entry", command=self.newObservation).grid(
            row=1, column=0, sticky="w", pady=4
        )
        self.field(events, self.entry, "kind", "Record type", 2, 0, options=tuple(EVENT_KINDS))
        self.field(events, self.entry, "scope", "What the amount covers", 2, 1, options=tuple(EVENT_SCOPES))
        self.field(events, self.entry, "period", "Completion or closing date", 3, 0)
        self.field(events, self.entry, "amount", "Recorded amount ($)", 3, 1)
        self.field(events, self.entry, "rooms", "Rooms at that date (optional)", 4, 0)
        self.field(events, self.entry, "sqft", "Floor area then (sq ft, optional)", 4, 1)
        self.field(
            events,
            self.entry,
            "sourceNote",
            "Source note (e.g. deed book and page or final cost statement)",
            5,
            0,
            wide=True,
            multiline=True,
        )
        self.field(events, self.entry, "availableBy", "Document available on (YYYY-MM-DD)", 6, 0, wide=True)
        ttk.Label(
            events,
            text="A completion or closing can use YYYY, YYYY-MM or YYYY-MM-DD. A blank document date uses today.",
            wraplength=450,
        ).grid(row=7, column=0, columnspan=2, sticky="w", pady=3)
        self.saveEventButton = ttk.Button(eventsPage, text="Save entry", command=self.saveEntry)
        self.saveEventButton.grid(row=1, column=0, sticky="w", pady=4)
        ttk.Label(body, textvariable=self.status, wraplength=760).grid(
            row=1, column=0, columnspan=2, sticky="w", pady=(5, 0)
        )
        self.search.trace_add("write", self.filterHotels)
        self.previousProfile = self.previousEntry = {}
        self.resetProfile()
        try:
            syncCatalog(self.directory)
            self.reloadList()
            if self.listings:
                self.heading.set("Select a hotel")
                self.pages.select(self.recordsPage)
        except DATA_ERRORS as exc:
            self.status.set(str(exc))
        self.window.protocol("WM_DELETE_WINDOW", self.close)

    @staticmethod
    def makeTable(parent, row, columns, widths, height=12, span=1, horizontal=False):
        box = ttk.Frame(parent)
        box.grid(row=row, column=0, columnspan=span, sticky="nsew")
        tree = ttk.Treeview(box, columns=columns, show="headings", selectmode="browse", height=height)
        if horizontal:
            scroll = ttk.Scrollbar(box, orient="horizontal", command=tree.xview)
            scroll.pack(side="bottom", fill="x")
            tree.configure(xscrollcommand=scroll.set)
        bar = ttk.Scrollbar(box, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        tree.pack(side="left", fill="both", expand=True)
        for name, width in zip(columns, widths):
            tree.heading(name, text=name)
            tree.column(name, width=width, minwidth=width if horizontal else 44, stretch=True)
        return tree

    def field(self, parent, fields, key, label, row, column, options=None, wide=False, multiline=False):
        box = ttk.Frame(parent)
        box.grid(row=row, column=column, columnspan=2 if wide else 1, sticky="ew", padx=3, pady=2)
        ttk.Label(box, text=label).pack(anchor="w")
        if multiline:
            widget = tk.Text(box, height=2, width=18, wrap="word", undo=True)
            fields[key] = widget
        else:
            value = tk.StringVar(self.window)
            fields[key] = value
            widget = (
                ttk.Entry(box, textvariable=value, width=15)
                if options is None
                else ttk.Combobox(box, textvariable=value, values=options, state="readonly", width=15)
            )
        widget.pack(fill="x")

    @staticmethod
    def read(fields):
        return {
            key: (field.get("1.0", "end-1c") if isinstance(field, tk.Text) else field.get()).strip()
            for key, field in fields.items()
        }

    @staticmethod
    def fill(fields, data):
        for key, field in fields.items():
            value = data.get(key)
            text = "" if value is None else str(value)
            if isinstance(field, tk.Text):
                field.delete("1.0", "end")
                field.insert("1.0", text)
            else:
                field.set(text)

    def canDiscard(self, *, entryOnly=False):
        if self.read(self.entry) == self.previousEntry and (
            entryOnly or self.read(self.profile) == self.previousProfile
        ):
            return True
        return messagebox.askyesno(
            "Unsaved hotel record", "Discard the edits to this record?", parent=self.window
        )

    def close(self):
        if self.canDiscard():
            self.window.destroy()

    def showCaseStudy(self):
        from pricing.caseStudy import caseReport, hasExample, installExample

        window = tk.Toplevel(self.window)
        window.title("Louisville hotel case study")
        report = ScrolledText(window, wrap="word", width=84, height=24, padx=8, pady=8)
        report.pack(fill="both", expand=True)
        report.configure(state="disabled")

        def write(lines):
            report.configure(state="normal")
            report.delete("1.0", "end")
            report.insert("1.0", "\n".join(lines))
            report.configure(state="disabled")

        def show():
            try:
                if hasExample(self.directory):
                    button.pack_forget()
                    write(caseReport(self.directory))
                else:
                    write(
                        [
                            "The case study uses recorded hotel costs and sale prices.",
                            "Add its example records to this data folder to see the comparison.",
                        ]
                    )
                    button.pack(anchor="w", padx=8, pady=5)
            except DATA_ERRORS as exc:
                write([str(exc)])

        def install():
            try:
                installExample(self.directory)
                self.reloadList()
                self.onSaved()
            except DATA_ERRORS as exc:
                write([str(exc)])
                return
            show()

        button = ttk.Button(window, text="Add example records", command=install)
        show()
        return window

    def showCatalogGroup(self, groupId, label):
        if not self.canDiscard():
            return
        self.resetProfile()
        self.heading.set(label)
        self.loadCatalogRecords(groupId)
        self.pages.select(self.recordsPage)
        for page in (self.detailsPage, self.eventsPage):
            self.pages.tab(page, state="disabled")

    def loadCatalogRecords(self, siteId, *, keepFilters=False):
        self.catalogSite = siteId
        self.catalogRows = readCatalogRecords(self.directory, siteId)
        self.catalogText = []
        locations = set()
        for row in self.catalogRows:
            values = row["values"]
            location = values.get("county") or values.get("area") or values.get("district") or ""
            if location:
                locations.add(location)
            search = " ".join((row["label"], row["source"], *(str(v) for v in values.values() if v))).casefold()
            self.catalogText.append((location, search))
        regional = siteId in self.regionalIds
        columns = ("Record type", "Detail", "Date", "Amount", "Edited") if (
            regional or siteId in (MAP_SITE_ID, MARKET_SITE_ID)
        ) else ("Record type", "Date", "Rooms", "Area (sq ft)", "Amount", "Detail", "Edited")
        self.catalogTree.configure(displaycolumns=columns)
        self.catalogTree.heading("Record type", text="Location" if regional else "Record type")
        self.catalogTree.heading("Amount", text="Value" if regional else "Amount")
        self.catalogHint.configure(text="" if regional else
            "Each row shows what its source reported. Check the date and scope before using a measurement.")
        self.placeSelector.configure(values=("All locations", *sorted(locations)))
        if len(locations) > 1:
            self.placeBox.pack(side="right", padx=(6, 0))
        else:
            self.placeBox.pack_forget()
        if keepFilters:
            if self.catalogPlace.get() not in locations:
                self.catalogPlace.set("All locations")
        else:
            self.catalogPlace.set("All locations")
            self.catalogQuery.set("")
        self.filterCatalogRecords()

    def filterCatalogRecords(self, *_):
        terms = self.catalogQuery.get().casefold().split()
        place = self.catalogPlace.get()
        self.filteredRows = [index for index, (location, text) in enumerate(self.catalogText)
                             if (place == "All locations" or location == place) and all(term in text for term in terms)]
        self.showCatalogPage(0)

    def showCatalogPage(self, start):
        self.catalogStart = start
        self.catalogTree.delete(*self.catalogTree.get_children())
        count = len(self.filteredRows)
        stop = min(start + PAGE_SIZE, count)
        summary = regionalSummary if self.catalogSite in self.regionalIds else catalogSummary
        for index in self.filteredRows[start:stop]:
            self.catalogTree.insert("", "end", iid=str(index), values=summary(self.catalogRows[index]))
        self.openRecordButton.configure(state="disabled")
        if count <= PAGE_SIZE:
            self.paging.pack_forget()
            self.catalogCount.set(f"{count:,} source record{'s' if count != 1 else ''}")
            return
        self.paging.pack(side="right")
        self.catalogCount.set(f"{start + 1:,}–{stop:,} of {count:,}")
        self.previousPage.configure(state="normal" if start else "disabled")
        self.nextPage.configure(state="normal" if stop < count else "disabled")

    def openCatalogRecord(self, *_):
        choice = self.catalogTree.selection()
        if not choice:
            return
        if not self.canDiscard():
            return
        index = int(choice[0])
        item = self.catalogRows[index]
        try:
            latest = readCatalogRecords(self.directory, self.catalogSite)
        except DATA_ERRORS as exc:
            self.status.set(str(exc))
            return
        selected = next((r for r in latest if (r["source"], r["id"]) == (item["source"], item["id"])), None)
        if selected is None:
            self.status.set("This record has moved or been withdrawn. Select the hotel or dataset again.")
            return
        self.catalogRows[index] = selected
        summary = regionalSummary if self.catalogSite in self.regionalIds else catalogSummary
        self.catalogTree.item(choice[0], values=summary(selected))

        def changed():
            self.onSaved()
            self.reloadList()
            if self.siteId:
                self.loadProfile(self.siteId)
            else:
                pageStart = self.catalogStart
                self.loadCatalogRecords(self.catalogSite, keepFilters=True)
                lastPage = max(0, (len(self.filteredRows) - 1) // PAGE_SIZE * PAGE_SIZE)
                self.showCatalogPage(min(pageStart, lastPage))
            for item in self.catalogTree.get_children():
                row = self.catalogRows[int(item)]
                if (row["source"], row["id"]) == (selected["source"], selected["id"]):
                    self.catalogTree.selection_set(item)
                    self.catalogTree.see(item)
                    break
        editor = CatalogRecordWindow(self.window, self.directory, selected, self.heading.get(), changed)
        if self.window.winfo_viewable():
            editor.window.grab_set()
        return editor

    def reloadList(self):
        self.manual = {row["siteId"]: row for row in listManualHotels(self.directory)}
        self.directorySites = {row["siteId"]: row for row in listCatalogSites(self.directory)}
        self.datedSizes = listDatedHotelDimensions(self.directory)
        self.websiteSummaries = listWebsiteSummaries(self.directory)
        self.filterHotels()

    def displaySize(self, siteId, *, labelDirectory=False):
        manual = self.manual.get(siteId, {})
        summary = self.websiteSummaries.get(siteId, {})
        flags = set(summary.get("size_scope", "").split("|"))
        dated = self.datedSizes.get(siteId, {})
        listed = formattedCount(self.directorySites.get(siteId, {}).get("rooms"))
        rooms, area = formattedCount(manual.get("rooms")), formattedCount(manual.get("sqft"))
        if not rooms and flags.isdisjoint(("closed", "rooms_conflict")):
            directoryText = f"{listed} (directory)" if listed and labelDirectory else listed
            rooms = summary.get("summary_rooms") or directoryText or dated.get("rooms")
        if not area and flags.isdisjoint(("closed", "sqft_conflict")):
            area = summary.get("summary_sqft") or dated.get("sqft")
        return rooms, area

    def filterHotels(self, *_):
        terms = self.search.get().strip().casefold().split()
        records = {}
        for siteId in self.directorySites.keys() | self.manual.keys():
            directory = self.directorySites.get(siteId, {})
            row = {**directory, **self.manual.get(siteId, {})}
            if not row.get("rooms"):
                row["rooms"] = directory.get("rooms")
            label = " ".join(str(values.get(key) or "") for values in (directory, row)
                             for key in ("name", "county", "street", "city", "aliases")).casefold()
            if all(term in label for term in terms):
                records[siteId] = row
        if terms and self.service is not None:
            for row in self.service.findHotels(None, " ".join(terms)):
                records.setdefault(row["id"], self.directorySites.get(row["id"], row))
        self.listings = records
        self.matches.delete(*self.matches.get_children())
        for siteId, row in sorted(records.items(), key=lambda item: (item[1]["name"].casefold(), item[1]["county"])):
            rooms, area = self.displaySize(siteId)
            self.matches.insert("", "end", iid=siteId, values=(
                row["name"], row["county"], rooms or "—", area or "—",
            ))
        self.siteCount.set(f"{len(records):,} hotel{'s' if len(records) != 1 else ''}")
        if self.siteId in records:
            self.matches.selection_set(self.siteId)

    def selectListedHotel(self, *_):
        selected = self.matches.selection()
        if not selected or selected[0] == self.siteId:
            return
        if not self.canDiscard():
            self.matches.selection_remove(*selected)
            if self.siteId in self.listings:
                self.matches.selection_set(self.siteId)
            return
        siteId = selected[0]
        try:
            self.loadProfile(siteId)
            self.pages.select(self.recordsPage if self.catalogRows else self.detailsPage)
            self.status.set("")
        except DATA_ERRORS as exc:
            self.status.set(str(exc))

    def loadProfile(self, siteId):
        for page in (self.detailsPage, self.eventsPage):
            self.pages.tab(page, state="normal")
        self.loadCatalogRecords(siteId)
        hotel = readManualHotel(self.directory, siteId)
        self.hotel, self.siteId = hotel, siteId
        profile = hotel or self.listings.get(siteId, {})
        if hotel is None and siteId in self.websiteSummaries:
            profile = {**profile, "rooms": "", "sqft": ""}
        self.fill(self.profile, profile)
        self.previousProfile = self.read(self.profile)
        self.heading.set(self.previousProfile["name"])
        rooms, area = self.displaySize(siteId, labelDirectory=True)
        note = self.websiteSummaries.get(siteId, {}).get("note", "")
        text = f"Rooms: {rooms or 'Unknown'}       Whole-hotel floor area (sq ft): {area or 'Unknown'}"
        self.sizeSummary.set(text + ("\n" + note if note else ""))
        self.sizeLabel.pack(before=self.pages, anchor="w", pady=(0, 6))
        self.resetObservation()
        self.history.delete(*self.history.get_children())
        for fact in (hotel or {}).get("observations", []):
            kind = "Completed build" if fact["kind"] == "build" else "Closed sale"
            self.history.insert(
                "",
                "end",
                iid=str(fact["observationId"]),
                values=(
                    kind,
                    fact["period"],
                    "Hotel" if fact["scope"] == "hotel" else "Mixed / partial",
                    f"{fact['amount']:,.2f}",
                    formattedCount(fact["rooms"]) or "—",
                    formattedCount(fact["sqft"]) or "—",
                ),
            )

    def newHotel(self):
        if self.canDiscard():
            self.resetProfile()
            self.status.set("")

    def resetProfile(self):
        self.siteId = self.hotel = None
        for page in (self.detailsPage, self.eventsPage):
            self.pages.tab(page, state="normal")
        self.catalogRows = []
        self.catalogText = []
        self.catalogSite = None
        self.placeBox.pack_forget()
        self.catalogPlace.set("All locations")
        self.catalogQuery.set("")
        self.matches.selection_remove(*self.matches.selection())
        self.fill(self.profile, {})
        self.previousProfile = self.read(self.profile)
        self.history.delete(*self.history.get_children())
        self.resetObservation()
        self.heading.set("New hotel")
        self.sizeSummary.set("")
        self.sizeLabel.pack_forget()
        self.pages.select(self.detailsPage)

    def resetObservation(self):
        self.observation = None
        self.history.selection_remove(*self.history.selection())
        self.fill(self.entry, {"kind": next(iter(EVENT_KINDS)), "scope": next(iter(EVENT_SCOPES))})
        self.previousEntry = self.read(self.entry)
        self.saveEventButton.configure(text="Save entry")

    def newObservation(self):
        if self.canDiscard(entryOnly=True):
            self.resetObservation()
            self.status.set("")

    def selectObservation(self, *_):
        selected = self.history.selection()
        if not selected or (self.observation and str(self.observation["observationId"]) == selected[0]):
            return
        if not self.canDiscard(entryOnly=True):
            self.history.selection_remove(*selected)
            if self.observation:
                self.history.selection_set(str(self.observation["observationId"]))
            return
        event = next(v for v in self.hotel["observations"] if str(v["observationId"]) == selected[0])
        self.observation = event
        display = dict(event)
        display["kind"] = next(k for k, v in EVENT_KINDS.items() if v == event["kind"])
        display["scope"] = next(k for k, v in EVENT_SCOPES.items() if v == event["scope"])
        self.fill(self.entry, display)
        self.previousEntry = self.read(self.entry)
        self.saveEventButton.configure(text="Save correction")
        self.status.set(event.get("modelStatus", ""))

    def saveProfile(self):
        if self.read(self.entry) != self.previousEntry:
            self.status.set(
                "Save your edited construction or sale entry first. Its save also includes your hotel details."
            )
            self.pages.select(self.eventsPage)
            return False
        return self.save(False)

    def saveEntry(self):
        return self.save(True)

    def save(self, includeEvent):
        profile = self.read(self.profile)
        if not all(profile[key] for key in ("name", "county", "street")):
            self.pages.select(self.detailsPage)
            self.status.set("Enter the hotel name, county and street address.")
            return False
        for key in ("rooms", "sqft"):
            profile[key] = profile[key].replace(",", "") or None
        if self.siteId and not self.hotel and profile["rooms"] == self.previousProfile["rooms"]:
            # Keep an unchanged directory count tied to its listing when saving other hotel details.
            profile["rooms"] = None
        observation = None
        if includeEvent:
            observation = self.read(self.entry)
            observation["kind"] = EVENT_KINDS[observation["kind"]]
            observation["scope"] = EVENT_SCOPES[observation["scope"]]
            observation["amount"] = observation["amount"].removeprefix("$").replace(",", "").strip()
            for key in ("rooms", "sqft"):
                observation[key] = observation[key].replace(",", "") or None
        isNew = self.hotel is None
        newSite = self.siteId is None
        try:
            siteId = saveManualHotel(
                self.directory,
                **profile,
                siteId=self.siteId,
                observation=observation,
                previousObservation=self.observation if includeEvent else None,
                previousHotel=self.hotel,
                createOnly=isNew,
            )
        except DATA_ERRORS as exc:
            self.status.set(str(exc))
            return False
        try:
            self.reloadList()
            self.loadProfile(siteId)
            if siteId in self.listings:
                self.matches.selection_set(siteId)
                self.matches.see(siteId)
            self.onSaved()
            if includeEvent:
                self.status.set("Saved. Select a history row to read or correct it.")
            elif newSite:
                self.pages.select(self.eventsPage)
                self.status.set(
                    "Hotel saved. Add a completed construction cost or a closed sale when you have one."
                )
            else:
                self.status.set("Hotel details saved.")
        except DATA_ERRORS as exc:
            self.status.set(f"Saved in the database. Could not refresh the display. {exc}")
        return True
