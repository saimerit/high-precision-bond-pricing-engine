from datetime import date, timedelta
from decimal import Decimal

from bond_engine.curve import TENOR_MONTHS
from bond_engine.forecaster import MODEL_TENORS, load_forecaster, train_forecaster
from bond_engine.market_data import MarketObservation


def _history(count=80):
    rows = []
    for index in range(count):
        rates = {
            tenor: Decimal("1.25") + Decimal(tenor) / Decimal(1000)
            + Decimal((index * (tenor % 17 + 3)) % 37) / Decimal(100)
            for tenor in TENOR_MONTHS
        }
        rows.append(MarketObservation(date(2024, 1, 1) + timedelta(days=index), rates))
    return rows


def test_forecaster_uses_chronological_holdout_and_is_deterministic(tmp_path):
    observations = _history()
    first = train_forecaster(observations)
    second = train_forecaster(observations)
    assert first.training_observations == 64
    assert first.test_observations == 16
    assert first.metrics.test_predictions == 16 * len(MODEL_TENORS)
    assert set(first.tenor_months) == set(MODEL_TENORS)
    assert first.coefficients == second.coefficients
    assert first.metrics == second.metrics
    assert first.trained_through == observations[-1].observation_date
    assert first.predict(observations) == second.predict(observations)

    artifact = tmp_path / "model.json"
    first.save(artifact)
    restored = load_forecaster(artifact)
    assert restored.predict(observations) == first.predict(observations)
