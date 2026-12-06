"""Application service that coordinates market snapshots and the pricing domain."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from .curve import DiscountCurve, bootstrap_par_curve
from .forecaster import TrainedForecaster, load_forecaster
from .market_data import MarketObservation, load_market_data


@dataclass(frozen=True, slots=True)
class MarketSnapshot:
    latest: MarketObservation
    row_count: int
    curve: DiscountCurve
    forecast: dict[int, float] | None
    forecaster: TrainedForecaster | None


class BondPricingService:
    """Keep I/O and application orchestration outside the financial domain."""

    def __init__(self, data_path: str | Path, model_path: str | Path | None = None) -> None:
        self._observations = load_market_data(data_path)
        latest = self._observations[-1]
        self._snapshot = MarketSnapshot(
            latest=latest,
            row_count=len(self._observations),
            curve=bootstrap_par_curve(latest.observation_date, latest.quotes()),
            forecast=None,
            forecaster=None,
        )
        if model_path is not None and Path(model_path).exists():
            forecaster = load_forecaster(model_path)
            forecast = forecaster.predict(self._observations)
            self._snapshot = MarketSnapshot(
                latest=latest,
                row_count=len(self._observations),
                curve=self._snapshot.curve,
                forecast=forecast,
                forecaster=forecaster,
            )

    @property
    def snapshot(self) -> MarketSnapshot:
        return self._snapshot

    @property
    def observations(self) -> tuple[MarketObservation, ...]:
        return tuple(self._observations)


def default_paths() -> tuple[Path, Path]:
    working_root = Path.cwd()
    source_root = Path(__file__).resolve().parents[2]
    repository_root = (
        working_root
        if (working_root / "data" / "market" / "daily_treasury_par_yields.csv").exists()
        else source_root
    )
    return (
        repository_root / "data" / "market" / "daily_treasury_par_yields.csv",
        repository_root / "data" / "models" / "curve_forecaster.json",
    )


def decimal_text(value: Decimal, places: int = 8) -> str:
    """Format only at the API boundary; calculations retain Decimal precision."""
    return f"{value:.{places}f}"
