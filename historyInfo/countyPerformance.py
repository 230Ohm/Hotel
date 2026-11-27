"""Annual hotel performance observed within a single Kentucky county."""

import csv
from math import isfinite
from pathlib import Path

from pricing.developmentCosts import to2024Dollars


FIRST_YEAR, LAST_YEAR = 2016, 2025
SCOPE_PRIORITY = {"countywide": 0, "in_county_sample": 1, "property": 2}
REPORT_LABELS = {"star": "STR STAR", "str": "STR data (report unspecified)", "appraisal": "Appraisal",
                 "owner": "Owner disclosure", "local": "Local publication"}
REQUIRED_COLUMNS = {"year", "county", "county_fips", "geography_fips", "geography_evidence", "source",
                    "source_basis", "scope", "evidence_type", "market_id", "market_name", "segment", "report_type",
                    "room_rate_usd", "rate_method", "occupancy_pct", "occupancy_method", "period_start", "period_end"}


def operatingObservation(market):
    if market is None:
        return None
    if "modelObservation" in market:
        return market["modelObservation"]
    if market.get("occupancy") is not None and market.get("rate2024") is not None:
        return market
    return None


def countyMarkets(annual):
    """Keep each reported market and hotel segment on a separate time series."""
    histories, names, broad = {}, {}, set()
    for year, summary in annual.items():
        for row in summary["observations"]:
            if row["report_type"] not in {"star", "str"} or row["evidence_type"] == "property":
                continue
            key = row["market_id"]
            title = f"{row['market_name']} ({row['segment']})"
            if key in names and names[key] != title:
                raise ValueError(f"Market or segment changed under the same market ID: {key}")
            if year in histories.setdefault(key, {}):
                raise ValueError(f"Repeated benchmark for market {key} in {year}")
            names[key] = title
            histories[key][year] = row
            if row["evidence_type"] == "countywide":
                broad.add(key)
    choices = broad if broad else names
    default = next(iter(choices)) if len(choices) == 1 else None
    return {"markets": names, "marketHistory": histories, "defaultMarket": default}


def performanceRows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        missing = REQUIRED_COLUMNS.difference(reader.fieldnames or ())
        if missing:
            raise ValueError(f"{path.name} needs columns: {', '.join(sorted(missing))}")
        for row in reader:
            if any(row[key] is None for key in REQUIRED_COLUMNS):
                raise ValueError(f"Incomplete row {reader.line_num} in {path.name}")
            yield row


def readAnnualHistory(directory, counties):
    """Keep observations intact. Display the widest scope; model with a complete pair."""
    directory = Path(directory)
    series = {name: {} for name in counties}
    paths = [directory / name for name in ("Kentucky_county_hotel_performance.csv", "Kentucky_STAR_annual.csv")
             if (directory / name).exists()]
    if not paths:
        return series

    # Validate the identity even if the caller requested just a subset of the map.
    with (directory / "Kentucky_120_county_comparison.csv").open(encoding="utf-8-sig", newline="") as stream:
        countyFips = {row["county"]: row["county_fips"] for row in csv.DictReader(stream)}
    for name in counties:
        if name not in countyFips or (isinstance(counties, dict) and counties[name].get("fips", countyFips[name]) != countyFips[name]):
            raise ValueError(f"Unknown county or mismatched county FIPS: {name}")

    for path in paths:
        for row in performanceRows(path):
            name, year = row["county"], int(row["year"])
            if name not in countyFips or countyFips[name] != row["county_fips"]:
                raise ValueError(f"County and FIPS do not match: {name}, {row['county_fips']}")
            if name not in series or not FIRST_YEAR <= year <= LAST_YEAR:
                continue
            if (row["period_start"], row["period_end"]) != (f"{year}-01-01", f"{year}-12-31"):
                raise ValueError(f"Expected a complete calendar year for {name}, {year}, {row['market_name']}.")
            kind = row["evidence_type"]
            scope, source = row["scope"].strip(), row["source"].strip()
            if row["geography_fips"].strip() != countyFips[name] or not row["geography_evidence"].strip():
                raise ValueError(f"Geography is unverified or crosses the county boundary: {name}, {year}, {scope}")
            if (row["report_type"] not in REPORT_LABELS or
                any(not row[key].strip() for key in ("market_id", "market_name", "segment"))):
                raise ValueError(f"Missing source or market identity for {name}, {year}, {scope}")
            if row["report_type"] in {"star", "str"} and not row.get("source_basis", "").strip():
                raise ValueError(f"Missing attribution to a STAR report or STR data: {name}, {scope}")
            if kind not in SCOPE_PRIORITY or not scope or not source:
                raise ValueError(f"Expected a documented in-county hotel observation for {name}, {year}.")
            rate = float(row["room_rate_usd"]) if row["room_rate_usd"].strip() else None
            occupancy = float(row["occupancy_pct"]) if row["occupancy_pct"].strip() else None
            revpar = float(row["reported_revpar_usd"]) if (row.get("reported_revpar_usd") or "").strip() else None
            if (rate is None and occupancy is None and revpar is None or
                revpar is not None and (not isfinite(revpar) or revpar < 0) or
                rate is not None and (not isfinite(rate) or rate <= 0 or not row["rate_method"].strip()) or
                occupancy is not None and (not 0 <= occupancy <= 100 or not row["occupancy_method"].strip())):
                raise ValueError(f"Invalid hotel metric or missing method for {name}, {year}, {scope}.")
            record = dict(row, scope=scope, rateNominal=rate, rate2024=to2024Dollars(rate, year), reportedRevpar=revpar,
                          occupancy=occupancy, rate_basis=kind if rate is not None else "",
                          occupancy_basis=kind if occupancy is not None else "",
                          rate_source=source if rate is not None else "", occupancy_source=source if occupancy is not None else "")
            records = series[name].setdefault(year, [])
            if any(previous["market_id"] == row["market_id"] for previous in records):
                raise ValueError(f"Duplicate hotel scope for {name}, {year}: {scope}")
            records.append(record)

    for years in series.values():
        for year, records in years.items():
            records.sort(key=lambda r: (SCOPE_PRIORITY[r["evidence_type"]], operatingObservation(r) is None, r["scope"]))
            years[year] = dict(records[0], observations=records)
        catalog = countyMarkets(years)
        defaultSeries = catalog["marketHistory"].get(catalog["defaultMarket"], {})
        for year, summary in years.items():
            summary["modelObservation"] = operatingObservation(defaultSeries.get(year))
    return series
