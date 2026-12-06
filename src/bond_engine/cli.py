"""Command-line entry points for data refresh, model training, evaluation, and serving."""

from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path
from time import perf_counter_ns

from .curve import bootstrap_par_curve
from .domain import BondTerms, DayCountConvention, StubRule
from .forecaster import train_forecaster
from .market_data import SOURCE_URL, fetch_range, load_market_data, write_market_data
from .pricing import price_bond
from .schedule import add_months

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA = PROJECT_ROOT / "data" / "market" / "daily_treasury_par_yields.csv"
DEFAULT_MODEL = PROJECT_ROOT / "data" / "models" / "curve_forecaster.json"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bond-engine")
    subparsers = parser.add_subparsers(dest="command", required=True)

    fetch = subparsers.add_parser("fetch-data", help="download official Treasury par-yield history")
    fetch.add_argument("--start-year", type=int, default=2010)
    fetch.add_argument("--end-year", type=int, default=date.today().year)
    fetch.add_argument("--output", type=Path, default=DEFAULT_DATA)

    train = subparsers.add_parser("train-model", help="train and chronologically validate the auxiliary forecaster")
    train.add_argument("--data", type=Path, default=DEFAULT_DATA)
    train.add_argument("--output", type=Path, default=DEFAULT_MODEL)

    demo = subparsers.add_parser("demo", help="train, validate, price a sample bond, and benchmark")
    demo.add_argument("--data", type=Path, default=DEFAULT_DATA)
    demo.add_argument("--model", type=Path, default=DEFAULT_MODEL)

    serve = subparsers.add_parser("serve", help="run sample evaluation, then start the browser application")
    serve.add_argument("--data", type=Path, default=DEFAULT_DATA)
    serve.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)

    args = parser.parse_args(argv)
    try:
        if args.command == "fetch-data":
            rows, feed_updates = fetch_range(args.start_year, args.end_year)
            write_market_data(
                rows,
                args.output,
                years=feed_updates,
                source_url=SOURCE_URL,
            )
            print(json.dumps({"rows": len(rows), "start": rows[0].observation_date.isoformat(),
                              "end": rows[-1].observation_date.isoformat(), "output": str(args.output)}, indent=2))
            return 0
        if args.command == "train-model":
            history = load_market_data(args.data)
            model = train_forecaster(history)
            model.save(args.output)
            print(json.dumps(_model_summary(model, history), indent=2))
            return 0
        if args.command == "demo":
            print(json.dumps(run_evaluation(args.data, args.model), indent=2))
            return 0
        if args.command == "serve":
            evaluation = run_evaluation(args.data, args.model)
            print(json.dumps(evaluation, indent=2), flush=True)
            import uvicorn

            uvicorn.run("bond_engine.api:app", host=args.host, port=args.port, log_level="info")
            return 0
    except (OSError, ValueError, ArithmeticError) as error:
        print(f"bond-engine: {error}", file=sys.stderr)
        return 2
    return 1


def run_evaluation(data_path: str | Path, model_path: str | Path) -> dict[str, object]:
    history = load_market_data(data_path)
    model = train_forecaster(history)
    model.save(model_path)
    latest = history[-1]
    curve = bootstrap_par_curve(latest.observation_date, latest.quotes())
    five_year_coupon = latest.rates.get(60, latest.rates[120])
    terms = BondTerms(
        issue_date=add_months(latest.observation_date, -12, preserve_end_of_month=True),
        maturity_date=add_months(latest.observation_date, 60, preserve_end_of_month=True),
        settlement_date=latest.observation_date,
        coupon_rate_percent=five_year_coupon,
        face_value=Decimal("1000000"),
        frequency=2,
        day_count=DayCountConvention.ACT_ACT_ICMA,
        end_of_month=True,
        stub_rule=StubRule.SHORT_FIRST,
    )
    result = price_bond(terms, curve=curve)
    timings: list[float] = []
    for _ in range(150):
        started = perf_counter_ns()
        price_bond(terms, curve=curve)
        timings.append((perf_counter_ns() - started) / 1_000_000)
    ordered = sorted(timings)
    total_seconds = sum(timings) / 1000
    forecast = model.predict(history)
    metrics = model.metrics
    return {
        "data_as_of": latest.observation_date.isoformat(),
        "observation_count": len(history),
        "trained_through": model.trained_through.isoformat(),
        "training_observations": model.training_observations,
        "test_observations": model.test_observations,
        "forecast_next_observation_percent": {
            str(tenor): round(value, 6) for tenor, value in forecast.items()
        },
        "forecast_validation": {
            "model_mae_percentage_points": round(metrics.model_mae_percentage_points, 6),
            "model_rmse_percentage_points": round(metrics.model_rmse_percentage_points, 6),
            "persistence_mae_percentage_points": round(metrics.persistence_mae_percentage_points, 6),
            "persistence_rmse_percentage_points": round(metrics.persistence_rmse_percentage_points, 6),
            "test_predictions": metrics.test_predictions,
        },
        "sample_valuation": {
            "instrument": "5Y semiannual fixed coupon; face 1,000,000; Treasury curve mode",
            "clean_price": _decimal_string(result.clean_price),
            "dirty_price": _decimal_string(result.dirty_price),
            "accrued_interest": _decimal_string(result.accrued_interest),
            "dv01": _decimal_string(result.dv01),
            "modified_duration": _decimal_string(result.modified_duration),
            "convexity": _decimal_string(result.convexity),
            "cashflow_count": len(result.cashflows),
        },
        "benchmark": {
            "iterations": len(timings),
            "p50_latency_ms": round(statistics.median(timings), 4),
            "p95_latency_ms": round(ordered[int(0.95 * (len(ordered) - 1))], 4),
            "throughput_per_second": round(len(timings) / total_seconds, 1),
            "python_version": sys.version.split()[0],
            "platform": platform.platform(),
            "processor": platform.processor() or "not reported by runtime",
            "logical_cpu_count": os.cpu_count(),
        },
        "pricing_authority": "deterministic Decimal cashflow engine; forecaster is not used for valuation",
    }


def _model_summary(model, history) -> dict[str, object]:
    summary = {
        "observations": len(history),
        "trained_through": model.trained_through.isoformat(),
        "training_observations": model.training_observations,
        "test_observations": model.test_observations,
        "validation_metrics": {
            field: round(getattr(model.metrics, field), 6)
            for field in model.metrics.__dataclass_fields__
            if field != "test_predictions"
        },
        "test_predictions": model.metrics.test_predictions,
    }
    return summary


def _decimal_string(value: Decimal) -> str:
    return format(value.quantize(Decimal("0.00000001")), "f")


if __name__ == "__main__":
    raise SystemExit(main())
