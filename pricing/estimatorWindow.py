"""Windows desktop interface for estimating the price of a whole Kentucky hotel."""

import csv
import re
import sqlite3
import sys
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, font, messagebox, ttk
from weakref import WeakSet

from pricing.estimatorService import loadEstimator
from pricing.revenueGuideline import benchmarkDescription, revenueGuidelineText


PAPER = "#f6f8f4"
WHITE = "#ffffff"
INK = "#16392f"
MUTED = "#53665b"
GREEN = "#155741"
LINE = "#c7d4c8"
ERROR = "#8e3527"
DATA_ERRORS = (OSError, ValueError, KeyError, sqlite3.Error, csv.Error)
CITY_ALIASES = {"Jefferson": "Louisville", "Fayette": "Lexington"}
MANUAL_OPERATING_DATA = "Enter my own occupancy and ADR"


def countyLabel(county):
    city = CITY_ALIASES.get(county)
    return f"{county} ({city})" if city else county


def positiveWhole(raw, description):
    text = raw.strip()
    if not text:
        return None
    if not re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)", text):
        raise ValueError(f"Enter a positive whole number for {description}, or leave it blank.")
    value = int(text.replace(",", ""))
    if not 0 < value < 2**63:
        raise ValueError(f"Enter a positive whole number for {description}, or leave it blank.")
    return value


def displayValue(value):
    if isinstance(value, (int, float)):
        return f"{value:,.2f}".rstrip("0").rstrip(".")
    return str(value)


def styleWindow(root):
    styles = ttk.Style(root)
    if "clam" in styles.theme_names():
        styles.theme_use("clam")
    availableFonts = {f.casefold() for f in font.families(root)}
    body = next((f for f in ("Source Sans 3", "Segoe UI", "Arial") if f.casefold() in availableFonts), "TkDefaultFont")
    heading = next((f for f in ("STIX Two Text", "Georgia", "Times New Roman") if f.casefold() in availableFonts), body)
    root.option_add("*Font", (body, 11))
    styles.configure(".", font=(body, 11), background=PAPER, foreground=INK)
    styles.configure("TFrame", background=PAPER)
    styles.configure("Card.TFrame", background=WHITE)
    styles.configure("TLabel", background=PAPER)
    styles.configure("Title.TLabel", font=(heading, 28), foreground=INK)
    styles.configure("Card.TLabel", background=WHITE)
    styles.configure("Field.TLabel", background=WHITE, font=(body, 11, "bold"))
    styles.configure("Note.TLabel", background=WHITE, foreground=MUTED, font=(body, 10))
    styles.configure("Subtle.TLabel", foreground=MUTED, font=(body, 10))
    styles.configure("Error.TLabel", background=WHITE, foreground=ERROR)
    styles.configure("Range.TLabel", background=WHITE, font=(heading, 23), foreground=GREEN)
    styles.configure("TEntry", padding=5, fieldbackground=WHITE)
    styles.configure("TCombobox", padding=4)
    styles.map("TCombobox", fieldbackground=[("readonly", WHITE)])
    styles.configure("Action.TButton", padding=(15, 8), background=GREEN, foreground=WHITE, font=(body, 11, "bold"))
    styles.map("Action.TButton", background=[("pressed", "#103f30"), ("active", "#104c38")], foreground=[("!disabled", WHITE)])
    styles.configure("Quiet.TButton", padding=(6, 4), font=(body, 10))


class EstimatorWindow:
    def __init__(self, root, service):
        self.root = root
        self.service = service
        self.directory = None
        self.lastResult = None
        self.detailsVisible = False
        self.brand = tk.StringVar(root)
        self.county, self.city = tk.StringVar(root), tk.StringVar(root)
        self.rooms, self.sqft = tk.StringVar(root), tk.StringVar(root)
        self.occupancy, self.adr = tk.StringVar(root), tk.StringVar(root)
        self.guidelineText = tk.StringVar(root)
        self.benchmarks = []
        self.benchmark = None
        self.benchmarkNote = tk.StringVar(root)
        self.benchmarkOccupancy, self.benchmarkAdr = tk.StringVar(root), tk.StringVar(root)
        self.rangeText, self.supportText, self.errorText = [tk.StringVar(root) for _ in range(3)]
        self.detailText, self.subjectText = tk.StringVar(root), tk.StringVar(root)
        root.title("Kentucky hotel estimator")
        iconPath = Path(__file__).resolve().parents[1] / "hotel.ico"
        if sys.platform == "win32" and iconPath.is_file():
            root.iconbitmap(default=str(iconPath))
        styleWindow(root)
        screenWidth, screenHeight = root.winfo_screenwidth(), root.winfo_screenheight()
        root.geometry(f"{min(760, screenWidth - 30)}x{min(760, screenHeight - 85)}")
        root.minsize(min(410, screenWidth - 30), min(400, screenHeight - 85))
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(root, background=PAPER, highlightthickness=0, borderwidth=0, takefocus=False)
        self.bar = ttk.Scrollbar(root, orient="vertical", command=self.canvas.yview, takefocus=False)
        self.canvas.configure(yscrollcommand=self.bar.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.bar.grid(row=0, column=1, sticky="ns")
        self.body = ttk.Frame(self.canvas, padding=(19, 16))
        self.body.columnconfigure(0, weight=1)
        self.innerWindow = self.canvas.create_window(0, 0, window=self.body, anchor="nw")
        self.canvas.bind("<Configure>", self.resize)
        self.body.bind("<Configure>", lambda event: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        root.bind("<MouseWheel>", self.scrollWheel, add="+")
        root.bind("<FocusIn>", self.followFocus, add="+")
        root.bind("<Return>", self.enter, add="+")
        ttk.Label(self.body, text="New hotel sale-price estimate", style="Title.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(self.body, text="Estimate your proposed hotel’s sale-price range from recorded Kentucky sales.", style="Subtle.TLabel").grid(row=1, column=0, sticky="w", pady=(0, 12))
        self.form = self.card(2)
        self.buildForm()
        self.result = self.card(3)
        self.buildResult()
        self.footer = ttk.Frame(self.body)
        self.footer.grid(row=4, column=0, sticky="ew", pady=(8, 0))
        self.footer.columnconfigure(0, weight=1)
        self.dateText = tk.StringVar(root)
        ttk.Label(self.footer, textvariable=self.dateText, style="Subtle.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Button(self.footer, text="Change data folder…", command=self.changeFolder, style="Quiet.TButton").grid(row=0, column=1, sticky="e")
        self.county.trace_add("write", lambda *_: self.countyChanged())
        for var in (self.brand, self.city):
            var.trace_add("write", lambda *_: self.resetBenchmark())
        for var in (self.rooms, self.sqft, self.occupancy, self.adr):
            var.trace_add("write", lambda *_: self.inputChanged())
        self.refreshService(service)
        self.countyBox.focus_set()

    def card(self, row):
        frame = ttk.Frame(self.body, padding=(15, 12), style="Card.TFrame", borderwidth=1, relief="solid")
        frame.grid(row=row, column=0, sticky="ew", pady=(0, 6))
        frame.columnconfigure(0, weight=1)
        return frame

    def buildForm(self):
        form = self.form
        self.proposed = ttk.Frame(form, style="Card.TFrame")
        self.proposed.grid(row=0, column=0, sticky="ew")
        self.proposed.columnconfigure((0, 1), weight=1, uniform="proposed")
        ttk.Label(self.proposed, text="Kentucky county", style="Field.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(self.proposed, text="City (optional)", style="Field.TLabel").grid(row=0, column=1, sticky="w", padx=(8, 0))
        self.countyBox = ttk.Combobox(self.proposed, textvariable=self.county, state="readonly", width=16)
        self.countyBox.grid(row=1, column=0, sticky="ew", pady=(3, 0))
        self.cityEntry = ttk.Entry(self.proposed, textvariable=self.city, width=12)
        self.cityEntry.grid(row=1, column=1, sticky="ew", padx=(8, 0), pady=(3, 0))
        sizes = ttk.Frame(form, style="Card.TFrame")
        sizes.grid(row=1, column=0, sticky="ew", pady=(9, 0))
        sizes.columnconfigure((0, 1), weight=1, uniform="size")
        ttk.Label(sizes, text="Planned rooms (optional)", style="Field.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(sizes, text="Planned floor area (sq ft, optional)", style="Field.TLabel").grid(row=0, column=1, sticky="w", padx=(8, 0))
        self.roomsEntry = ttk.Entry(sizes, textvariable=self.rooms, width=12)
        self.sqftEntry = ttk.Entry(sizes, textvariable=self.sqft, width=12)
        self.roomsEntry.grid(row=1, column=0, sticky="ew", pady=(3, 0))
        self.sqftEntry.grid(row=1, column=1, sticky="ew", padx=(8, 0), pady=(3, 0))
        from pricing.hotelComparables import BRAND_FORMATS
        ttk.Label(sizes,text="Planned brand (optional)",style="Field.TLabel").grid(row=2,column=0,sticky="w")
        ttk.Combobox(sizes,textvariable=self.brand,values=("",*sorted(BRAND_FORMATS))).grid(row=3,column=0,sticky="ew")
        ttk.Label(sizes, text="Use Kentucky operating data (optional)", style="Field.TLabel").grid(
            row=4, column=0, columnspan=2, sticky="w", pady=(7, 0))
        self.benchmarkBox = ttk.Combobox(
            sizes, state="readonly", width=20, values=(MANUAL_OPERATING_DATA,), postcommand=self.loadBenchmarks)
        self.benchmarkBox.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(3, 0))
        self.benchmarkBox.bind("<<ComboboxSelected>>", self.applyBenchmark)
        ttk.Label(sizes, text="Projected occupancy (0–100%, optional)", style="Field.TLabel").grid(
            row=6, column=0, sticky="w", pady=(7, 0))
        ttk.Label(sizes, text="Average daily rate ($, optional)", style="Field.TLabel").grid(
            row=6, column=1, sticky="w", padx=(8, 0), pady=(7, 0))
        self.occupancyEntry = ttk.Entry(sizes, textvariable=self.occupancy, width=12)
        self.adrEntry = ttk.Entry(sizes, textvariable=self.adr, width=12)
        self.occupancyEntry.grid(row=7, column=0, sticky="ew", pady=(3, 0))
        self.adrEntry.grid(row=7, column=1, sticky="ew", padx=(8, 0), pady=(3, 0))
        self.benchmarkNoteLabel = ttk.Label(sizes, textvariable=self.benchmarkNote, style="Note.TLabel", justify="left")
        self.benchmarkNoteLabel.grid(row=8, column=0, columnspan=2, sticky="w", pady=(3, 0))
        self.errorLabel = ttk.Label(form, textvariable=self.errorText, style="Error.TLabel")
        self.errorLabel.grid(row=2, column=0, sticky="w", pady=(4, 0))
        self.estimateButton = ttk.Button(form, text="Estimate sale price", command=self.estimate, style="Action.TButton")
        self.estimateButton.grid(row=3, column=0, sticky="w", pady=(9, 0))

    def buildResult(self):
        self.subjectLabel = ttk.Label(self.result, textvariable=self.subjectText, style="Note.TLabel")
        self.subjectLabel.grid(row=0, column=0, sticky="w")
        ttk.Label(self.result, text="Estimated hotel sale price", style="Field.TLabel").grid(row=1, column=0, sticky="w", pady=(4, 0))
        self.priceLabel = ttk.Label(self.result, textvariable=self.rangeText, style="Range.TLabel")
        self.priceLabel.grid(row=2, column=0, sticky="w")
        self.supportLabel = ttk.Label(self.result, textvariable=self.supportText, style="Card.TLabel")
        self.supportLabel.grid(row=3, column=0, sticky="w", pady=(2, 7))
        self.guidelineLabel = ttk.Label(self.result, textvariable=self.guidelineText, style="Card.TLabel", justify="left")
        self.guidelineLabel.grid(row=4, column=0, sticky="w", pady=(2, 7))
        self.detailsButton = ttk.Button(self.result, text="How was this estimated?", command=self.toggleDetails, style="Quiet.TButton")
        self.detailsButton.grid(row=5, column=0, sticky="w")
        self.detailLabel = ttk.Label(self.result, textvariable=self.detailText, justify="left", style="Note.TLabel")
        self.detailLabel.grid(row=6, column=0, sticky="w", pady=(7, 0))

    def refreshService(self, service):
        self.service = service
        self.directory = getattr(service, "directory", self.directory)
        self.labels = {countyLabel(county): county for county in service.counties}
        self.countyBox.configure(values=tuple(self.labels))
        self.dateText.set(f"Valuation date: {service.asOf.strftime('%b %d, %Y')}")
        if self.county.get() not in self.labels:
            self.county.set("")
        self.resetBenchmark()

    def resize(self, event):
        self.canvas.itemconfigure(self.innerWindow, width=event.width)
        width = max(150, event.width - 80)
        for name in ("priceLabel", "subjectLabel", "errorLabel", "supportLabel", "detailLabel", "guidelineLabel",
                     "benchmarkNoteLabel"):
            widget = getattr(self, name, None)
            if widget:
                widget.configure(wraplength=width)

    def scrollWheel(self, event):
        if event.widget == self.countyBox:
            return
        units = -int(event.delta / 120) if abs(event.delta) >= 120 else (-1 if event.delta > 0 else 1)
        if self.body.winfo_height() > self.canvas.winfo_height():
            self.canvas.yview_scroll(units, "units")

    def followFocus(self, event):
        widget = event.widget
        if isinstance(widget, tk.Misc) and widget.winfo_toplevel() == self.root and widget not in (self.root, self.canvas, self.bar):
            self.root.after_idle(self.reveal, widget)

    def reveal(self, widget):
        if not widget.winfo_exists() or not widget.winfo_ismapped():
            return
        self.root.update_idletasks()
        offset = widget.winfo_rooty() - self.body.winfo_rooty()
        visibleTop = self.canvas.canvasy(0)
        height = self.canvas.winfo_height()
        if offset < visibleTop:
            self.canvas.yview_moveto(max(0, offset - 6) / max(1, self.body.winfo_height()))
        elif offset + widget.winfo_height() > visibleTop + height:
            self.canvas.yview_moveto(max(0, offset + widget.winfo_height() - height + 6) / max(1, self.body.winfo_height()))

    def enter(self, event):
        if event.widget in (self.roomsEntry, self.sqftEntry, self.cityEntry, self.occupancyEntry, self.adrEntry, self.estimateButton):
            self.estimate()
            return "break"

    def inputChanged(self):
        self.lastResult = None
        self.detailsVisible = False
        self.rangeText.set("")
        self.supportText.set("")
        self.guidelineText.set("")
        self.errorText.set("")
        self.errorLabel.grid_remove()
        self.result.grid_remove()
        self.guidelineLabel.grid_remove()
        self.detailsButton.grid_remove()
        self.detailLabel.grid_remove()
        self.detailsButton.configure(text="How was this estimated?")

    def countyChanged(self):
        self.city.set("")

    def loadBenchmarks(self):
        from pricing.kentuckyPerformance import kentuckyBenchmarks

        county = self.labels.get(self.county.get(), self.county.get())
        if not county or self.directory is None:
            self.benchmarkNote.set("Choose a county and data folder to see available operating data.")
            return
        try:
            rows = kentuckyBenchmarks(self.directory, county, brand=self.brand.get().strip() or None,
                                      asOf=self.service.asOf)
        except DATA_ERRORS as exc:
            self.resetBenchmark()
            self.benchmarkNote.set(f"Could not read Kentucky operating data. {exc}")
            return
        if self.benchmark is not None and self.benchmark not in rows:
            self.resetBenchmark()
        self.benchmarks = rows
        self.benchmarkBox.configure(values=(MANUAL_OPERATING_DATA, *[f"{r['scope']} · {r['label']}" for r in rows]))
        if not self.benchmark:
            self.benchmarkNote.set("" if rows else "No documented occupancy and ADR pair is available for this selection.")

    def resetBenchmark(self):
        self.benchmarks = []
        self.benchmarkBox.configure(values=(MANUAL_OPERATING_DATA,))
        self.benchmarkBox.current(0)
        self.applyBenchmark()

    def applyBenchmark(self, event=None):
        selection = self.benchmarkBox.current()
        self.benchmark = self.benchmarks[selection - 1] if 0 < selection <= len(self.benchmarks) else None
        if self.benchmark is None:
            self.occupancyEntry.configure(textvariable=self.occupancy, state="normal")
            self.adrEntry.configure(textvariable=self.adr, state="normal")
            self.benchmarkNote.set("")
        else:
            self.benchmarkOccupancy.set(str(self.benchmark["occupancy"]))
            self.benchmarkAdr.set(str(self.benchmark["adr"]))
            self.occupancyEntry.configure(textvariable=self.benchmarkOccupancy, state="readonly")
            self.adrEntry.configure(textvariable=self.benchmarkAdr, state="readonly")
            self.benchmarkNote.set(benchmarkDescription(self.benchmark))
        self.inputChanged()

    def showError(self, message, widget):
        self.errorText.set(message)
        self.errorLabel.grid()
        widget.focus_set()
        self.reveal(widget)

    def estimate(self):
        self.inputChanged()
        county = self.labels.get(self.county.get(), self.county.get())
        if county not in self.service.counties:
            self.showError("Choose the county where you would build the hotel.", self.countyBox)
            return
        try:
            rooms = positiveWhole(self.rooms.get(), "the room count")
        except ValueError as exc:
            self.showError(str(exc), self.roomsEntry)
            return
        try:
            sqft = positiveWhole(self.sqft.get(), "the floor area")
        except ValueError as exc:
            self.showError(str(exc), self.sqftEntry)
            return
        guideline = revenueGuidelineText(rooms, self.occupancyEntry.get(), self.adrEntry.get())
        if guideline:
            if self.benchmark:
                guideline += f"\nOperating data · {self.benchmark['scope']} · {self.benchmark['label']}"
            self.guidelineText.set(guideline)
            self.guidelineLabel.grid()
        self.subjectText.set(f"Proposed hotel · {county} County")
        try:
            result = self.service.estimate(
                county, rooms=rooms, sqft=sqft, city=self.city.get().strip() or None,
                brand=self.brand.get().strip() or None
            )
        except DATA_ERRORS as exc:
            if guideline:
                self.rangeText.set("Sale tier unavailable")
                self.result.grid()
            self.showError(str(exc), self.estimateButton)
            return
        self.lastResult = result
        self.detailsButton.grid()
        band = result["band"]
        self.rangeText.set(band[:1].upper() + band[1:])
        local, total = result["localCount"], result["trainCount"]
        support = (f"Based on {total} Kentucky hotel sales, including {local} in {county} County." if local else
                   f"Based on {total} Kentucky hotel sales. The data includes no sales in {county} County.")
        if not result["hasPropertyFacts"]:
            support += " Only location or market information supports this estimate."
        self.supportText.set(support)
        self.result.grid()
        self.reveal(self.detailsButton)

    def toggleDetails(self):
        if not self.lastResult:
            return
        self.detailsVisible = not self.detailsVisible
        if not self.detailsVisible:
            self.detailLabel.grid_remove()
            self.detailsButton.configure(text="How was this estimated?")
            return
        r = self.lastResult
        lines = ["The model compares historical whole-hotel sale prices. Estimated chance by sale-price range:", ""]
        for tier, probability in r["probabilities"].items():
            lines.append(f"{probability:.0%}   {r['bands'][tier]}")
        lines.extend(["", "The estimate is the middle of the predicted price distribution.", "", "Information used"])
        lines.extend(f"{key}: {displayValue(value)}" for key, value in r["usedFeatures"].items())
        lines.extend(["",self.service.historicalScores()])
        self.detailText.set("\n".join(lines))
        self.detailLabel.grid()
        self.detailsButton.configure(text="Hide estimate details")

    def changeFolder(self):
        folder, service = chooseData(self.root, self.directory)
        if service is not None:
            self.directory = folder
            self.refreshService(service)


def chooseData(root, initial=None):
    while True:
        folder = filedialog.askdirectory(parent=root, title="Choose the Hotel_data folder",
                                         initialdir=str(initial or Path.home() / "Downloads"), mustexist=True)
        if not folder:
            return None, None
        folder = Path(folder)
        try:
            return folder, loadEstimator(folder, sync=True)
        except DATA_ERRORS as exc:
            messagebox.showerror("Couldn’t open hotel data", f"{exc}\n\nChoose the folder containing your Kentucky hotel files.", parent=root)
            initial = folder.parent


def openEstimator(dataDir=None, tab=None):
    from pricing.roiWindow import RoiWindow
    root = tk.Tk()
    root.withdraw()
    appDir = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1]
    defaults = ([Path(dataDir)] if dataDir is not None else
                [appDir / "Hotel_data", Path.home() / "Downloads" / "Hotel_data"])
    service = None
    directory = None
    for path in defaults:
        if path.is_dir():
            try:
                service, directory = loadEstimator(path, sync=True), path
                break
            except DATA_ERRORS as exc:
                messagebox.showerror("Couldn’t open hotel data", f"{exc}\n\nChoose the folder containing your Kentucky hotel files.", parent=root)
                break
    if service is None:
        directory, service = chooseData(root, defaults[0].parent)
    if service is None:
        root.destroy()
        return
    windows = WeakSet()

    def attachWindow(window, folder, model):
        def recordsChanged():
            updated = loadEstimator(folder)
            for view in tuple(windows):
                if view.root.winfo_exists() and Path(view.directory).resolve() == Path(folder).resolve():
                    view.refreshService(updated)

        def priceWindow():
            child = tk.Toplevel(window)
            estimator = EstimatorWindow(child, app.service)
            estimator.directory = folder
            windows.add(estimator)
            return estimator

        def openFolder():
            selected, estimator = chooseData(window, folder)
            if estimator is not None:
                child = tk.Toplevel(window)
                try:
                    attachWindow(child, selected, estimator)
                except DATA_ERRORS as exc:
                    child.destroy()
                    messagebox.showerror("Couldn’t open hotel data",str(exc),parent=window)

        app = RoiWindow(window, folder, model, priceWindow, recordsChanged)
        windows.add(app)
        menu = tk.Menu(window)
        files = tk.Menu(menu, tearoff=False)
        files.add_command(label="Hotel records…", command=app.openHotelRecords)
        files.add_command(label="Open data folder in a new window…", command=openFolder)
        files.add_command(label="Save comparison…", command=app.saveReviews)
        files.add_command(label="Open comparison…", command=app.loadReviews)
        menu.add_cascade(label="File", menu=files)
        window.configure(menu=menu)
        return app

    try:
        app = attachWindow(root, directory, service)
        if tab:
            app.selectTab(tab)
    except DATA_ERRORS as exc:
        messagebox.showerror("Couldn’t load the comparison", str(exc), parent=root)
        root.destroy()
        return
    root.deiconify()
    root.mainloop()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, help="Folder containing the Kentucky hotel CSVs")
    openEstimator(parser.parse_args().data_dir)
