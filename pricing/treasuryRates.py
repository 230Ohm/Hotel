"""Dated nominal 10-year U.S. Treasury yields for hotel loan assumptions."""

import csv
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import lru_cache
from io import StringIO
from math import isfinite
from pathlib import Path
import os
import sqlite3
import subprocess
from urllib.request import Request, urlopen


TREASURY_RATES = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates"
SNAPSHOT = Path(__file__).resolve().parents[1] / "treasury10Year.csv"
CACHE_NAME = "US_treasury_10_year.sqlite3"


def cutoffDate(asOf):
    requested = date.fromisoformat(asOf) if isinstance(asOf, str) else asOf
    return min(requested or date.today(), date.today())


@dataclass(frozen=True)
class TreasuryQuote:
    date: date
    rate: float

    @property
    def source(self):
        if self.date.year <= 2024:
            return "https://home.treasury.gov/interest-rates-data-csv-archive/"
        return (
            f"{TREASURY_RATES}/TextView?type=daily_treasury_yield_curve"
            f"&field_tdr_date_value_month={self.date:%Y%m}"
        )

    def note(self, asOf=None):
        age = (cutoffDate(asOf) - self.date).days
        text = f"U.S. Treasury 10-year yield {self.rate:.2f}% on {self.date:%b %d, %Y}."
        if age > 7:
            text += f" This observation is {age} days old for the selected date."
        return text


@lru_cache(maxsize=1)
def readSnapshot(path):
    try:
        with path.open(encoding="utf-8-sig", newline="") as file:
            return tuple(
                TreasuryQuote(date.fromisoformat(row["date"]), float(row["yield_pct"]))
                for row in csv.DictReader(file)
            )
    except FileNotFoundError:
        return ()


def getTreasuryRate(dataDir=None, asOf=None):
    """Read the most recent published observation available on or before the cutoff, offline."""
    cutoff = cutoffDate(asOf)
    quote = next((row for row in reversed(readSnapshot(SNAPSHOT)) if row.date <= cutoff), None)
    if dataDir is None:
        return quote
    cache = Path(dataDir) / CACHE_NAME
    if not cache.is_file():
        return quote
    try:
        with closing(sqlite3.connect(f"{cache.resolve().as_uri()}?mode=ro", uri=True)) as db:
            row = db.execute(
                "SELECT date, yield_pct FROM yields WHERE date <= ? ORDER BY date DESC LIMIT 1",
                (cutoff.isoformat(),),
            ).fetchone()
        if row and (quote is None or row[0] >= quote.date.isoformat()):
            quote = TreasuryQuote(date.fromisoformat(row[0]), row[1])
    except sqlite3.Error:
        # The bundled observations remain available when a cache cannot be opened.
        pass
    return quote


def downloadRates(url):
    """Use the Windows system HTTPS client on desktop and urllib on other platforms."""
    if os.name == "nt":
        client = Path(os.environ["SystemRoot"]) / "System32" / "curl.exe"
        if client.is_file():
            result = subprocess.run(
                [
                    str(client),
                    "--disable",
                    "--fail",
                    "--silent",
                    "--show-error",
                    "--location",
                    "--proto",
                    "=https",
                    "--proto-redir",
                    "=https",
                    "--max-time",
                    "25",
                    url,
                ],
                capture_output=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            if result.returncode:
                raise ValueError(
                    result.stderr.decode(errors="replace").strip() or "Treasury download failed."
                )
            return result.stdout
    request = Request(url, headers={"Accept": "text/csv", "User-Agent": "KentuckyHotelEstimator/1.0"})
    with urlopen(request, timeout=25) as response:
        return response.read()


def fetchMonth(month):
    url = (
        f"{TREASURY_RATES}/daily-treasury-rates.csv/all/{month:%Y%m}?_format=csv"
        f"&field_tdr_date_value_month={month:%Y%m}&page=&type=daily_treasury_yield_curve"
    )
    values = {}
    with StringIO(downloadRates(url).decode("utf-8-sig"), newline="") as stream:
        reader = csv.DictReader(stream)
        if not {"Date", "10 Yr"}.issubset(reader.fieldnames or []):
            raise ValueError("Treasury returned an unrecognized rate table.")
        for row in reader:
            if row["10 Yr"] in ("", "N/A", None):
                continue
            observed = datetime.strptime(row["Date"], "%m/%d/%Y").date()
            rate = float(row["10 Yr"])
            if observed.year == month.year and observed.month == month.month and isfinite(rate) and rate >= 0:
                values[observed] = rate
    return values


def refreshTreasuryRate(dataDir, asOf=None):
    """Fetch the selected month's official readings on demand and cache them in one transaction."""
    cutoff = cutoffDate(asOf)
    try:
        readings = {day: rate for day, rate in fetchMonth(cutoff).items() if day <= cutoff}
        if not readings:
            # The first days of a month sometimes fall on a weekend or federal holiday.
            previous = cutoff.replace(day=1) - timedelta(days=1)
            readings = fetchMonth(previous)
        if not readings:
            raise ValueError("Treasury has no 10-year observation for the requested period.")
        with closing(sqlite3.connect(Path(dataDir) / CACHE_NAME)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS yields (date TEXT PRIMARY KEY, yield_pct REAL NOT NULL)")
            db.executemany(
                "INSERT OR REPLACE INTO yields VALUES (?, ?)",
                ((day.isoformat(), rate) for day, rate in readings.items()),
            )
    except (OSError, sqlite3.Error, csv.Error, ValueError) as exc:
        raise ValueError(f"Could not update the Treasury yield. {exc}") from exc
    # Account for a previously stored, more recent eligible observation.
    return getTreasuryRate(dataDir, cutoff)
