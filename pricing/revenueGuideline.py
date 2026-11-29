"""The owner's four-times-room-revenue purchase guideline, on a standard 365-day year."""

from math import isfinite
import re

from pricing.hotelRoi import readAmount


def benchmarkDescription(record):
    lines = [f"{record['scope']} · {record['label']}", f"Source · {record['source']}"]
    if record.get("note"):
        lines.append(record["note"])
    return "\n".join(lines)


def roomRevenueGuideline(rooms, occupancy, adr):
    """Return projected gross room revenue and its price multiple when assumptions are supplied."""
    if isinstance(occupancy, str):
        occupancy = occupancy.strip().removesuffix("%").strip() if occupancy.strip() else None
    if isinstance(adr, str):
        adr = adr.strip().removeprefix("$").strip() if adr.strip() else None
        if adr and "," in adr:
            if not re.fullmatch(r"[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?", adr):
                raise ValueError("Enter a dollar amount for the average daily rate.")
            adr = adr.replace(",", "")
    if occupancy is None and adr is None:
        return None
    if rooms in (None, "") or occupancy in (None, "") or adr in (None, ""):
        raise ValueError("Enter rooms, occupancy and average daily rate for the 4× price guideline.")
    values = {"rooms": rooms, "occupancy": occupancy, "averageDailyRate": adr}
    rooms = readAmount(values, "rooms", integer=True)
    if rooms < 1:
        raise ValueError("Enter at least one room for the 4× price guideline.")
    occupancy = readAmount(values, "occupancy", maximum=100)
    adr = readAmount(values, "averageDailyRate")
    revenue = rooms * (occupancy / 100) * 365 * adr
    maximum = 4 * revenue
    if not isfinite(maximum):
        raise ValueError("The revenue is too large. Check the room count and average daily rate.")
    return dict(rooms=rooms, occupancy=occupancy, adr=adr, annualRoomRevenue=revenue, maximumPrice=maximum)


def revenueGuidelineText(rooms, occupancy, adr):
    """Show this rule independently of the historical price classifier."""
    try:
        result = roomRevenueGuideline(rooms, occupancy, adr)
    except ValueError as exc:
        return f"4× room revenue guideline. {exc}"
    if result is None:
        return ""
    return (f"Projected gross annual room revenue  ${result['annualRoomRevenue']:,.0f}\n"
            f"{result['rooms']:,} rooms × 365 days × {result['occupancy']:.4g}% occupied × "
            f"${result['adr']:,.2f} average daily rate\n"
            f"Maximum price at 4× room revenue  ${result['maximumPrice']:,.0f} (purchase guideline)")


def projectGuidelineText(rooms, months):
    """Weight the worksheet's first-year occupancy by capacity and ADR by occupied room nights."""
    available = sum(row["availableNights"] for row in months)
    sold = sum(row["soldNights"] for row in months)
    occupancy = 100 * sold / available
    if sold:
        adr = sum(row["roomRevenue"] for row in months) / sold
    else:
        # No realized ADR exists with zero sales. Use the projected rate across available nights.
        adr = sum(row["adr"] * row["availableNights"] for row in months) / available
    return revenueGuidelineText(rooms, occupancy, adr)
