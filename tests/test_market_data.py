from datetime import date
from decimal import Decimal

from bond_engine.market_data import (
    MarketObservation,
    fetch_year,
    load_market_data,
    write_market_data,
)


def test_market_data_round_trips_and_writes_source_metadata(tmp_path):
    rows = [
        MarketObservation(date(2025, 1, 2), {1: Decimal("4.45"), 12: Decimal("4.17")}),
        MarketObservation(date(2025, 1, 3), {1: Decimal("4.40"), 12: Decimal("4.10")}),
    ]
    target = tmp_path / "daily_treasury_par_yields.csv"
    write_market_data(rows, target, years={"2025": "2026-11-24T08:56:22Z"})
    loaded = load_market_data(target)
    assert [row.observation_date for row in loaded] == [row.observation_date for row in rows]
    assert loaded[0].rates == rows[0].rates
    assert target.with_name("source.json").exists()


def test_treasury_atom_feed_parser_extracts_quote_percentages(monkeypatch):
    xml = b'''<?xml version="1.0"?>
    <feed xmlns="http://www.w3.org/2005/Atom"
      xmlns:d="http://schemas.microsoft.com/ado/2007/08/dataservices">
      <updated>2026-11-24T08:56:22Z</updated><entry><content><m:properties
        xmlns:m="http://schemas.microsoft.com/ado/2007/08/dataservices/metadata">
        <d:NEW_DATE>2025-01-02T00:00:00</d:NEW_DATE>
        <d:BC_1MONTH>4.45</d:BC_1MONTH><d:BC_1YEAR>4.17</d:BC_1YEAR>
        <d:BC_30YEAR>4.79</d:BC_30YEAR>
      </m:properties></content></entry></feed>'''

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self):
            return xml

    monkeypatch.setattr("bond_engine.market_data.urllib.request.urlopen", lambda *_a, **_kw: Response())
    rows, updated = fetch_year(2025)
    assert updated == "2026-11-24T08:56:22Z"
    assert len(rows) == 1
    assert rows[0].observation_date == date(2025, 1, 2)
    assert rows[0].rates == {1: Decimal("4.45"), 12: Decimal("4.17"), 360: Decimal("4.79")}
