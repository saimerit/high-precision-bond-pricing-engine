"""Fetch and normalize the U.S. Treasury's public daily par-yield curve feed."""

from __future__ import annotations

import csv
import json
import os
import tempfile
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .curve import TENOR_MONTHS
from .domain import ParQuote

SOURCE_URL = (
    "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
    "pages/xml?data=daily_treasury_yield_curve&field_tdr_date_value={year}"
)
TENOR_FIELDS = {
    1: "BC_1MONTH",
    2: "BC_2MONTH",
    3: "BC_3MONTH",
    4: "BC_4MONTH",
    6: "BC_6MONTH",
    12: "BC_1YEAR",
    24: "BC_2YEAR",
    36: "BC_3YEAR",
    60: "BC_5YEAR",
    84: "BC_7YEAR",
    120: "BC_10YEAR",
    240: "BC_20YEAR",
    360: "BC_30YEAR",
}
TENOR_LABELS = {months: _label for months, _label in zip(
    TENOR_MONTHS,
    ("1M", "2M", "3M", "4M", "6M", "1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "20Y", "30Y"),
)}


@dataclass(frozen=True, slots=True)
class MarketObservation:
    observation_date: date
    rates: dict[int, Decimal]

    def quotes(self) -> tuple[ParQuote, ...]:
        return tuple(
            ParQuote(tenor, self.rates[tenor])
            for tenor in TENOR_MONTHS
            if tenor in self.rates
        )


def fetch_year(year: int, *, timeout_seconds: int = 30) -> tuple[list[MarketObservation], str | None]:
    request = urllib.request.Request(
        SOURCE_URL.format(year=year),
        headers={"User-Agent": "YubiBondPricingEngine/0.1 (educational evaluation)"},
    )
    with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
        payload = response.read()
    root = ET.fromstring(payload)
    updated = next(
        (element.text for element in root if _local_name(element.tag) == "updated" and element.text),
        None,
    )
    rows: list[MarketObservation] = []
    for entry in root.iter():
        if _local_name(entry.tag) != "entry":
            continue
        values = {
            _local_name(child.tag): (child.text or "").strip()
            for child in entry.iter()
            if child is not entry
        }
        raw_date = values.get("NEW_DATE")
        if not raw_date:
            continue
        observation_date = date.fromisoformat(raw_date[:10])
        rates: dict[int, Decimal] = {}
        for tenor, field in TENOR_FIELDS.items():
            raw_rate = values.get(field)
            if raw_rate in (None, "", "-", "N/A"):
                continue
            try:
                rate = Decimal(raw_rate)
            except InvalidOperation:
                continue
            if rate.is_finite():
                rates[tenor] = rate
        if rates:
            rows.append(MarketObservation(observation_date, rates))
    return rows, updated


def fetch_range(start_year: int, end_year: int) -> tuple[list[MarketObservation], dict[str, str | None]]:
    if start_year > end_year:
        raise ValueError("start_year must not exceed end_year")
    years = list(range(start_year, end_year + 1))
    metadata: dict[str, str | None] = {}
    observations: list[MarketObservation] = []
    with ThreadPoolExecutor(max_workers=min(4, len(years))) as executor:
        futures = {year: executor.submit(fetch_year, year) for year in years}
        for year in years:
            rows, updated = futures[year].result()
            observations.extend(rows)
            metadata[str(year)] = updated
    deduplicated = {row.observation_date: row for row in observations}
    return sorted(deduplicated.values(), key=lambda row: row.observation_date), metadata


def load_market_data(path: str | Path) -> list[MarketObservation]:
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"market data file not found: {file_path}")
    rows: list[MarketObservation] = []
    with file_path.open("r", newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        required = {"date", *TENOR_LABELS.values()}
        missing = required - set(reader.fieldnames or ())
        if missing:
            raise ValueError(f"market CSV is missing columns: {sorted(missing)}")
        for raw in reader:
            rates = {
                tenor: Decimal(raw[label])
                for tenor, label in TENOR_LABELS.items()
                if raw.get(label, "").strip() not in ("", "-")
            }
            if rates:
                rows.append(MarketObservation(date.fromisoformat(raw["date"]), rates))
    rows.sort(key=lambda row: row.observation_date)
    if not rows:
        raise ValueError("market CSV has no valid Treasury observations")
    if len({row.observation_date for row in rows}) != len(rows):
        raise ValueError("market CSV contains duplicate dates")
    return rows


def write_market_data(
    observations: list[MarketObservation],
    output_path: str | Path,
    *,
    years: dict[str, str | None] | None = None,
    source_url: str | None = None,
) -> None:
    if not observations:
        raise ValueError("refusing to write an empty market dataset")
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    headers = ["date", *(TENOR_LABELS[t] for t in TENOR_MONTHS)]
    with tempfile.NamedTemporaryFile("w", newline="", encoding="utf-8", dir=path.parent, delete=False) as handle:
        temp_name = handle.name
        writer = csv.DictWriter(handle, fieldnames=headers, lineterminator="\n")
        writer.writeheader()
        for observation in sorted(observations, key=lambda row: row.observation_date):
            record = {"date": observation.observation_date.isoformat()}
            record.update(
                {
                    TENOR_LABELS[tenor]: format(observation.rates[tenor], "f")
                    for tenor in TENOR_MONTHS
                    if tenor in observation.rates
                }
            )
            writer.writerow(record)
    os.replace(temp_name, path)
    metadata_path = path.with_name("source.json")
    metadata_path.write_text(
        json.dumps(
            {
                "source": "U.S. Department of the Treasury, Daily Treasury Par Yield Curve Rates",
                "source_url": source_url or SOURCE_URL,
                "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
                "observation_start": min(row.observation_date for row in observations).isoformat(),
                "observation_end": max(row.observation_date for row in observations).isoformat(),
                "row_count": len(observations),
                "feed_updated_by_year": years or {},
                "quote_semantics": "par yields in percent; these are not zero rates",
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]
