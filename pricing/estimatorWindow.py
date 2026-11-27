"""Windows desktop interface for estimating the price of a whole Kentucky hotel."""

import csv
import re
import sqlite3
import sys
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, font, messagebox, ttk

from pricing.estimatorService import loadEstimator


PAPER = "#f6f8f4"
WHITE = "#ffffff"
INK = "#16392f"
MUTED = "#53665b"
GREEN = "#155741"
LINE = "#c7d4c8"
ERROR = "#8e3527"
DATA_ERRORS = (OSError, ValueError, KeyError, sqlite3.Error, csv.Error)
CITY_ALIASES = {"Jefferson": "Louisville", "Fayette": "Lexington"}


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
    styles.configure("Mode.Toolbutton", padding=(8, 7), font=(body, 11), background="#e7eee7")
    styles.map("Mode.Toolbutton", background=[("selected", GREEN), ("active", "#d3e1d6")],
               foreground=[("selected", WHITE), ("!selected", INK)])
    styles.configure("Action.TButton", padding=(15, 8), background=GREEN, foreground=WHITE, font=(body, 11, "bold"))
    styles.map("Action.TButton", background=[("pressed", "#103f30"), ("active", "#104c38")], foreground=[("!disabled", WHITE)])
    styles.configure("Quiet.TButton", padding=(6, 4), font=(body, 10))


class EstimatorWindow:
    def __init__(self, root, service):
        self.root = root
        self.service = service
        self.directory = None
        self.selectedSite = None
        self.matches = []
        self.lastResult = None
        self.updating = False
        self.detailsVisible = False
        self.mode = tk.StringVar(root, "existing")
        self.search, self.county, self.city = [tk.StringVar(root) for _ in range(3)]
        self.rooms, self.sqft = tk.StringVar(root), tk.StringVar(root)
        self.rangeText, self.supportText, self.statusText, self.errorText = [tk.StringVar(root) for _ in range(4)]
        self.detailText, self.subjectText, self.sizeHelp = [tk.StringVar(root) for _ in range(3)]
        root.title("Kentucky hotel estimator")
        iconPath = Path(__file__).with_name("hotel.ico")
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
        ttk.Label(self.body, text="Kentucky hotel estimator", style="Title.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(self.body, text="Find a sale-price range for a whole hotel.", style="Subtle.TLabel").grid(row=1, column=0, sticky="w", pady=(0, 12))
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
        self.mode.trace_add("write", lambda *_: self.changeMode())
        self.search.trace_add("write", lambda *_: self.searchChanged())
        self.county.trace_add("write", lambda *_: self.countyChanged())
        for var in (self.city, self.rooms, self.sqft):
            var.trace_add("write", lambda *_: self.inputChanged())
        self.refreshService(service)
        self.searchEntry.focus_set()

    def card(self, row):
        frame = ttk.Frame(self.body, padding=(15, 12), style="Card.TFrame", borderwidth=1, relief="solid")
        frame.grid(row=row, column=0, sticky="ew", pady=(0, 6))
        frame.columnconfigure(0, weight=1)
        return frame

    def buildForm(self):
        form = self.form
        ttk.Label(form, text="Which hotel are you estimating?", style="Field.TLabel").grid(row=0, column=0, sticky="w")
        modes = ttk.Frame(form, style="Card.TFrame")
        modes.grid(row=1, column=0, sticky="ew", pady=(3, 10))
        modes.columnconfigure((0, 1), weight=1, uniform="mode")
        self.existingButton = ttk.Radiobutton(modes, text="Existing hotel", value="existing", variable=self.mode, style="Mode.Toolbutton")
        self.proposedButton = ttk.Radiobutton(modes, text="Proposed hotel", value="proposed", variable=self.mode, style="Mode.Toolbutton")
        self.existingButton.grid(row=0, column=0, sticky="ew")
        self.proposedButton.grid(row=0, column=1, sticky="ew", padx=(3, 0))
        self.existing = ttk.Frame(form, style="Card.TFrame")
        self.existing.grid(row=2, column=0, sticky="ew")
        self.existing.columnconfigure(0, weight=1)
        ttk.Label(self.existing, text="Find your hotel", style="Field.TLabel").grid(row=0, column=0, sticky="w")
        self.searchEntry = ttk.Entry(self.existing, textvariable=self.search)
        self.searchEntry.grid(row=1, column=0, sticky="ew", pady=(3, 1))
        self.resultsList = tk.Listbox(self.existing, height=3, activestyle="dotbox", bg=WHITE, fg=INK, selectbackground=GREEN,
                                      selectforeground=WHITE, exportselection=False, highlightcolor=GREEN)
        self.resultsList.grid(row=2, column=0, sticky="ew")
        self.resultsList.bind("<ButtonRelease-1>", self.clickMatch)
        self.resultsList.bind("<Return>", self.enterMatch)
        self.searchEntry.bind("<Down>", self.focusMatches)
        self.searchEntry.bind("<Return>", self.searchEnter)
        self.searchEntry.bind("<Escape>", self.closeMatches)
        self.resultsList.bind("<Escape>", self.closeMatches)
        self.searchStatus = ttk.Label(self.existing, textvariable=self.statusText, style="Note.TLabel", wraplength=580)
        self.searchStatus.grid(row=3, column=0, sticky="w", pady=(2, 0))
        self.proposed = ttk.Frame(form, style="Card.TFrame")
        self.proposed.grid(row=2, column=0, sticky="ew")
        self.proposed.columnconfigure((0, 1), weight=1, uniform="proposed")
        ttk.Label(self.proposed, text="Kentucky county", style="Field.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(self.proposed, text="City (optional)", style="Field.TLabel").grid(row=0, column=1, sticky="w", padx=(8, 0))
        self.countyBox = ttk.Combobox(self.proposed, textvariable=self.county, state="readonly", width=16)
        self.countyBox.grid(row=1, column=0, sticky="ew", pady=(3, 0))
        self.cityEntry = ttk.Entry(self.proposed, textvariable=self.city, width=12)
        self.cityEntry.grid(row=1, column=1, sticky="ew", padx=(8, 0), pady=(3, 0))
        sizes = ttk.Frame(form, style="Card.TFrame")
        sizes.grid(row=3, column=0, sticky="ew", pady=(9, 0))
        sizes.columnconfigure((0, 1), weight=1, uniform="size")
        ttk.Label(sizes, text="Number of rooms", style="Field.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(sizes, text="Floor area (sq ft)", style="Field.TLabel").grid(row=0, column=1, sticky="w", padx=(8, 0))
        self.roomsEntry = ttk.Entry(sizes, textvariable=self.rooms, width=12)
        self.sqftEntry = ttk.Entry(sizes, textvariable=self.sqft, width=12)
        self.roomsEntry.grid(row=1, column=0, sticky="ew", pady=(3, 0))
        self.sqftEntry.grid(row=1, column=1, sticky="ew", padx=(8, 0), pady=(3, 0))
        self.helpLabel = ttk.Label(form, textvariable=self.sizeHelp, style="Note.TLabel")
        self.helpLabel.grid(row=4, column=0, sticky="w", pady=(3, 0))
        self.errorLabel = ttk.Label(form, textvariable=self.errorText, style="Error.TLabel")
        self.errorLabel.grid(row=5, column=0, sticky="w", pady=(4, 0))
        self.estimateButton = ttk.Button(form, text="Estimate sale price", command=self.estimate, style="Action.TButton")
        self.estimateButton.grid(row=6, column=0, sticky="w", pady=(9, 0))

    def buildResult(self):
        self.subjectLabel = ttk.Label(self.result, textvariable=self.subjectText, style="Note.TLabel")
        self.subjectLabel.grid(row=0, column=0, sticky="w")
        ttk.Label(self.result, text="Estimated hotel sale price", style="Field.TLabel").grid(row=1, column=0, sticky="w", pady=(4, 0))
        self.priceLabel = ttk.Label(self.result, textvariable=self.rangeText, style="Range.TLabel")
        self.priceLabel.grid(row=2, column=0, sticky="w")
        self.supportLabel = ttk.Label(self.result, textvariable=self.supportText, style="Card.TLabel")
        self.supportLabel.grid(row=3, column=0, sticky="w", pady=(2, 7))
        self.detailsButton = ttk.Button(self.result, text="How was this estimated?", command=self.toggleDetails, style="Quiet.TButton")
        self.detailsButton.grid(row=4, column=0, sticky="w")
        self.detailLabel = ttk.Label(self.result, textvariable=self.detailText, justify="left", style="Note.TLabel")
        self.detailLabel.grid(row=5, column=0, sticky="w", pady=(7, 0))

    def refreshService(self, service):
        self.service = service
        self.labels = {countyLabel(county): county for county in service.counties}
        self.countyBox.configure(values=tuple(self.labels))
        self.dateText.set(f"Valuation date: {service.asOf.strftime('%b %d, %Y')}")
        self.changeMode()

    def resize(self, event):
        self.canvas.itemconfigure(self.innerWindow, width=event.width)
        width = max(150, event.width - 80)
        for name in ("priceLabel", "subjectLabel", "searchStatus", "helpLabel", "errorLabel", "supportLabel", "detailLabel"):
            widget = getattr(self, name, None)
            if widget:
                widget.configure(wraplength=width)

    def scrollWheel(self, event):
        if event.widget in (self.resultsList, self.countyBox):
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
        if event.widget in (self.roomsEntry, self.sqftEntry, self.cityEntry, self.estimateButton):
            self.estimate()
            return "break"

    def inputChanged(self):
        if self.updating:
            return
        self.lastResult = None
        self.detailsVisible = False
        self.rangeText.set("")
        self.supportText.set("")
        self.errorText.set("")
        self.errorLabel.grid_remove()
        self.result.grid_remove()
        self.detailLabel.grid_remove()
        self.detailsButton.configure(text="How was this estimated?")

    def changeMode(self):
        self.updating = True
        for var in (self.search, self.county, self.city, self.rooms, self.sqft):
            var.set("")
        self.selectedSite = None
        self.matches = []
        self.resultsList.grid_remove()
        self.sizeHelp.set("Both figures are optional. Leave them blank if you don’t know them.")
        self.statusText.set("Search by hotel name, city, county or street.")
        if self.mode.get() == "proposed":
            self.existing.grid_remove()
            self.proposed.grid()
        else:
            self.proposed.grid_remove()
            self.existing.grid()
        self.updating = False
        self.inputChanged()

    def countyChanged(self):
        if not self.updating:
            self.city.set("")
            self.inputChanged()

    def searchChanged(self):
        if self.updating:
            return
        self.inputChanged()
        if self.selectedSite:
            self.selectedSite = None
            self.rooms.set("")
            self.sqft.set("")
            self.sizeHelp.set("Both figures are optional. Leave them blank if you don’t know them.")
        self.resultsList.delete(0, "end")
        term = self.search.get().strip()
        self.matches = self.service.findHotels(None, term) if term else []
        if not self.matches:
            self.resultsList.grid_remove()
            self.statusText.set("No hotels matched. Try a city or street." if term else "Search by hotel name, city, county or street.")
            return
        for row in self.matches[:30]:
            self.resultsList.insert("end", "  ·  ".join(str(row.get(k) or "") for k in ("name", "street", "city") if row.get(k)) + f"  ·  {row['county']} Co.")
        self.resultsList.configure(height=min(4, len(self.matches)))
        self.resultsList.grid()
        count = len(self.matches)
        self.statusText.set("One match. Click it or press Enter." if count == 1 else
                            f"Showing 30 of {count} matches. Add a street or county to narrow the list." if count > 30 else
                            f"{count} matches. Select your hotel.")

    def closeMatches(self, event=None):
        self.resultsList.grid_remove()
        self.searchEntry.focus_set()
        return "break"

    def focusMatches(self, event=None):
        if self.matches and self.selectedSite is None:
            self.resultsList.grid()
            self.resultsList.focus_set()
            self.resultsList.selection_set(0)
            self.resultsList.activate(0)
        return "break"

    def searchEnter(self, event=None):
        if self.selectedSite:
            self.estimate()
        elif len(self.matches) == 1:
            self.selectMatch(0)
        else:
            self.focusMatches()
        return "break"

    def clickMatch(self, event):
        index = self.resultsList.nearest(event.y)
        bounds = self.resultsList.bbox(index) if index >= 0 else None
        if bounds and bounds[1] <= event.y < bounds[1] + bounds[3]:
            self.selectMatch(index)
        return "break"

    def enterMatch(self, event=None):
        selected = self.resultsList.curselection()
        if selected:
            self.selectMatch(selected[0])
        return "break"

    def selectMatch(self, index):
        if not 0 <= index < min(30, len(self.matches)):
            return
        self.inputChanged()
        site = self.matches[index]
        self.updating = True
        self.selectedSite = site
        self.search.set(site["name"])
        facts = self.service.knownFacts(site["county"], siteId=site["id"])
        self.rooms.set(displayValue(facts["rooms"]) if "rooms" in facts else "")
        self.sqft.set(displayValue(facts["sqft"]) if "sqft" in facts else "")
        self.updating = False
        self.resultsList.grid_remove()
        self.statusText.set(" · ".join(part for part in (site["street"], site["city"], site["county"] + " County") if part))
        if self.rooms.get() or self.sqft.get():
            self.sizeHelp.set("Known figures are filled in. You can change them for this estimate.")
        self.roomsEntry.focus_set()

    def showError(self, message, widget):
        self.errorText.set(message)
        self.errorLabel.grid()
        widget.focus_set()
        self.reveal(widget)

    def estimate(self):
        self.inputChanged()
        existing = self.mode.get() == "existing"
        if existing and not self.selectedSite:
            self.showError("Select a hotel from the search results.", self.searchEntry)
            return
        county = self.selectedSite["county"] if existing else self.labels.get(self.county.get(), self.county.get())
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
        try:
            result = self.service.estimate(county, self.selectedSite["id"] if existing else None, rooms=rooms,
                                           sqft=sqft, city=None if existing else self.city.get().strip() or None)
        except DATA_ERRORS as exc:
            self.showError(str(exc), self.estimateButton)
            return
        self.lastResult = result
        subject = self.selectedSite["name"] if existing else "Proposed hotel"
        self.subjectText.set(f"{subject} · {county} County")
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
            return folder, loadEstimator(folder)
        except DATA_ERRORS as exc:
            messagebox.showerror("Couldn’t open hotel data", f"{exc}\n\nChoose the folder containing your Kentucky hotel files.", parent=root)
            initial = folder.parent


def openEstimator(dataDir=None):
    root = tk.Tk()
    root.withdraw()
    appDir = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
    defaults = ([Path(dataDir)] if dataDir is not None else
                [appDir / "Hotel_data", Path.home() / "Downloads" / "Hotel_data"])
    service = None
    directory = None
    for path in defaults:
        if path.is_dir():
            try:
                service, directory = loadEstimator(path), path
                break
            except DATA_ERRORS as exc:
                messagebox.showerror("Couldn’t open hotel data", f"{exc}\n\nChoose the folder containing your Kentucky hotel files.", parent=root)
                break
    if service is None:
        directory, service = chooseData(root, defaults[0].parent)
    if service is None:
        root.destroy()
        return
    app = EstimatorWindow(root, service)
    app.directory = directory
    root.deiconify()
    root.mainloop()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, help="Folder containing the Kentucky hotel CSVs")
    openEstimator(parser.parse_args().data_dir)
