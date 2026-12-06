"""Small, reproducible ridge autoregressor for auxiliary next-observation yields."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Sequence

from .curve import TENOR_MONTHS
from .market_data import MarketObservation

LAGS = (1, 2, 5)
FEATURES = 1 + len(LAGS)
# The official feed introduced 2M and 4M quotes later than other tenors. Exclude
# those incomplete early histories to retain the full 2010-2026 span.
MODEL_TENORS = tuple(tenor for tenor in TENOR_MONTHS if tenor not in (2, 4))


@dataclass(frozen=True, slots=True)
class ForecastMetrics:
    model_mae_percentage_points: float
    model_rmse_percentage_points: float
    persistence_mae_percentage_points: float
    persistence_rmse_percentage_points: float
    test_predictions: int


@dataclass(frozen=True, slots=True)
class TrainedForecaster:
    coefficients: dict[int, tuple[float, ...]]
    metrics: ForecastMetrics
    training_observations: int
    test_observations: int
    trained_through: date
    tenor_months: tuple[int, ...] = MODEL_TENORS

    def predict(self, history: Sequence[MarketObservation]) -> dict[int, float]:
        rows = _complete_rows(history, self.tenor_months)
        if len(rows) < max(LAGS) + 1:
            raise ValueError("at least six complete observations are needed to forecast")
        predictions: dict[int, float] = {}
        for tenor in self.tenor_months:
            series = [float(row.rates[tenor]) for row in rows]
            features = _features(series, len(series) - 1)
            predictions[tenor] = _dot(self.coefficients[tenor], features)
        return predictions

    def save(self, path: str | Path) -> None:
        payload = {
            "model": "per-tenor ridge autoregression",
            "lags": list(LAGS),
            "tenor_months": list(self.tenor_months),
            "coefficients": {str(k): list(v) for k, v in self.coefficients.items()},
            "training_observations": self.training_observations,
            "test_observations": self.test_observations,
            "trained_through": self.trained_through.isoformat(),
            "validation_metrics": self.metrics.__dict__ if hasattr(self.metrics, "__dict__") else {
                field: getattr(self.metrics, field)
                for field in ForecastMetrics.__dataclass_fields__
            },
        }
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def train_forecaster(
    history: Sequence[MarketObservation], *, holdout_fraction: float = 0.2, ridge: float = 1e-6
) -> TrainedForecaster:
    rows = _complete_rows(history, MODEL_TENORS)
    minimum = max(LAGS) + 20
    if len(rows) < minimum:
        raise ValueError(f"at least {minimum} complete Treasury observations are required")
    if not 0.1 <= holdout_fraction <= 0.4:
        raise ValueError("holdout_fraction must be between 0.1 and 0.4")
    split = int(len(rows) * (1.0 - holdout_fraction))
    split = min(max(split, max(LAGS) + 2), len(rows) - 2)

    validation_coefficients: dict[int, tuple[float, ...]] = {}
    for tenor in MODEL_TENORS:
        series = [float(row.rates[tenor]) for row in rows]
        samples = [(_features(series, i), series[i + 1]) for i in range(max(LAGS), split - 1)]
        validation_coefficients[tenor] = tuple(_ridge_fit(samples, ridge))

    errors: list[float] = []
    baseline_errors: list[float] = []
    for tenor in MODEL_TENORS:
        series = [float(row.rates[tenor]) for row in rows]
        coeffs = validation_coefficients[tenor]
        for i in range(split - 1, len(rows) - 1):
            actual = series[i + 1]
            errors.append(_dot(coeffs, _features(series, i)) - actual)
            baseline_errors.append(series[i] - actual)

    final_coefficients: dict[int, tuple[float, ...]] = {}
    for tenor in MODEL_TENORS:
        series = [float(row.rates[tenor]) for row in rows]
        samples = [(_features(series, i), series[i + 1]) for i in range(max(LAGS), len(series) - 1)]
        final_coefficients[tenor] = tuple(_ridge_fit(samples, ridge))

    metrics = ForecastMetrics(
        model_mae_percentage_points=_mae(errors),
        model_rmse_percentage_points=_rmse(errors),
        persistence_mae_percentage_points=_mae(baseline_errors),
        persistence_rmse_percentage_points=_rmse(baseline_errors),
        test_predictions=len(errors),
    )
    return TrainedForecaster(
        coefficients=final_coefficients,
        metrics=metrics,
        training_observations=split,
        test_observations=len(rows) - split,
        trained_through=rows[-1].observation_date,
    )


def load_forecaster(path: str | Path) -> TrainedForecaster:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    metrics = ForecastMetrics(**payload["validation_metrics"])
    return TrainedForecaster(
        coefficients={int(k): tuple(float(x) for x in v) for k, v in payload["coefficients"].items()},
        metrics=metrics,
        training_observations=int(payload["training_observations"]),
        test_observations=int(payload["test_observations"]),
        trained_through=date.fromisoformat(payload["trained_through"]),
        tenor_months=tuple(int(x) for x in payload["tenor_months"]),
    )


def _complete_rows(
    history: Sequence[MarketObservation], tenors: Sequence[int]
) -> list[MarketObservation]:
    rows = [row for row in history if all(tenor in row.rates for tenor in tenors)]
    rows.sort(key=lambda row: row.observation_date)
    return rows


def _features(series: Sequence[float], index: int) -> list[float]:
    return [1.0, *(series[index - lag + 1] for lag in LAGS)]


def _ridge_fit(samples: Sequence[tuple[Sequence[float], float]], ridge: float) -> list[float]:
    if not samples:
        raise ValueError("cannot fit model without training samples")
    matrix = [[0.0] * FEATURES for _ in range(FEATURES)]
    vector = [0.0] * FEATURES
    for features, target in samples:
        for row in range(FEATURES):
            vector[row] += features[row] * target
            for column in range(FEATURES):
                matrix[row][column] += features[row] * features[column]
    for i in range(1, FEATURES):
        matrix[i][i] += ridge * len(samples)
    return _gaussian_elimination(matrix, vector)


def _gaussian_elimination(matrix: list[list[float]], vector: list[float]) -> list[float]:
    size = len(vector)
    augmented = [row[:] + [vector[i]] for i, row in enumerate(matrix)]
    for pivot in range(size):
        best = max(range(pivot, size), key=lambda r: abs(augmented[r][pivot]))
        if abs(augmented[best][pivot]) < 1e-14:
            raise ValueError("training matrix is singular; increase the ridge penalty")
        augmented[pivot], augmented[best] = augmented[best], augmented[pivot]
        divisor = augmented[pivot][pivot]
        augmented[pivot] = [value / divisor for value in augmented[pivot]]
        for row in range(size):
            if row == pivot:
                continue
            factor = augmented[row][pivot]
            augmented[row] = [
                augmented[row][col] - factor * augmented[pivot][col]
                for col in range(size + 1)
            ]
    return [augmented[i][-1] for i in range(size)]


def _dot(left: Sequence[float], right: Sequence[float]) -> float:
    return sum(a * b for a, b in zip(left, right))


def _mae(errors: Sequence[float]) -> float:
    return sum(abs(value) for value in errors) / len(errors) if errors else 0.0


def _rmse(errors: Sequence[float]) -> float:
    return math.sqrt(sum(value * value for value in errors) / len(errors)) if errors else 0.0
