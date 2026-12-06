"""HTTP API and static browser UI for bond price requests."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from .demand import PriceQuantityObservation, estimate_price_elasticity
from .domain import BondTerms, DayCountConvention, StubRule, ValuationMode
from .market_data import TENOR_LABELS
from .pricing import price_bond
from .service import BondPricingService, decimal_text, default_paths


class PriceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    issue_date: date
    maturity_date: date
    settlement_date: date
    coupon_rate_percent: Decimal = Field(ge=0, le=100)
    face_value: Decimal = Field(default=Decimal("100"), gt=0)
    frequency: Literal[1, 2, 4, 12] = 2
    day_count: DayCountConvention = DayCountConvention.ACT_ACT_ICMA
    end_of_month: bool = True
    stub_rule: StubRule = StubRule.SHORT_FIRST
    mode: ValuationMode = ValuationMode.FLAT_YIELD
    yield_percent: Decimal | None = None


class PriceQuantityPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    price: Decimal = Field(gt=0, allow_inf_nan=False)
    quantity: Decimal = Field(gt=0, allow_inf_nan=False)


class ElasticityRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    observations: list[PriceQuantityPoint] = Field(min_length=3, max_length=5000)

DATA_PATH, MODEL_PATH = default_paths()
service = BondPricingService(DATA_PATH, MODEL_PATH)
app = FastAPI(
    title="High-Precision Bond Pricing Engine",
    version="0.1.0",
    description=(
        "Deterministic fixed-cash-flow valuation with explicit conventions and a separately "
        "trained Treasury curve forecast."
    ),
)
_working_web = Path.cwd() / "web" / "index.html"
WEB_PATH = (
    _working_web
    if _working_web.exists()
    else Path(__file__).resolve().parents[2] / "web" / "index.html"
)


@app.get("/", include_in_schema=False)
def home() -> FileResponse:
    return FileResponse(WEB_PATH, media_type="text/html; charset=utf-8")


@app.get("/api/health")
def health() -> dict[str, str | int]:
    snapshot = service.snapshot
    return {
        "status": "ok",
        "market_data_as_of": snapshot.latest.observation_date.isoformat(),
        "observations": snapshot.row_count,
    }


@app.get("/api/market/latest")
def latest_market() -> dict[str, object]:
    snapshot = service.snapshot
    result: dict[str, object] = {
        "source": "U.S. Treasury Daily Treasury Par Yield Curve Rates",
        "quote_semantics": "par yields (percent), bootstrapped before discounting",
        "as_of_date": snapshot.latest.observation_date.isoformat(),
        "observation_count": snapshot.row_count,
        "par_yields_percent": {
            TENOR_LABELS[tenor]: format(rate, "f")
            for tenor, rate in snapshot.latest.rates.items()
        },
    }
    if snapshot.forecaster is not None:
        result["forecast"] = {
            "trained_through": snapshot.forecaster.trained_through.isoformat(),
            "next_observation_yields_percent": {
                TENOR_LABELS[tenor]: f"{value:.6f}"
                for tenor, value in (snapshot.forecast or {}).items()
            },
            "validation": {
                "model_mae_percentage_points": snapshot.forecaster.metrics.model_mae_percentage_points,
                "model_rmse_percentage_points": snapshot.forecaster.metrics.model_rmse_percentage_points,
                "persistence_mae_percentage_points": snapshot.forecaster.metrics.persistence_mae_percentage_points,
                "persistence_rmse_percentage_points": snapshot.forecaster.metrics.persistence_rmse_percentage_points,
                "test_predictions": snapshot.forecaster.metrics.test_predictions,
                "training_observations": snapshot.forecaster.training_observations,
                "test_observations": snapshot.forecaster.test_observations,
            },
            "used_for_pricing": False,
        }
    else:
        result["forecast"] = None
    return result


@app.post("/api/price")
def price(request: PriceRequest) -> dict[str, object]:
    if request.mode == ValuationMode.FLAT_YIELD and request.yield_percent is None:
        raise HTTPException(status_code=422, detail="yield_percent is required for flat_yield mode")
    if request.mode == ValuationMode.TREASURY_CURVE and request.yield_percent is not None:
        raise HTTPException(
            status_code=422,
            detail="yield_percent must be omitted when pricing from the Treasury curve",
        )
    try:
        terms = BondTerms(
            issue_date=request.issue_date,
            maturity_date=request.maturity_date,
            settlement_date=request.settlement_date,
            coupon_rate_percent=request.coupon_rate_percent,
            face_value=request.face_value,
            frequency=request.frequency,
            day_count=request.day_count,
            end_of_month=request.end_of_month,
            stub_rule=request.stub_rule,
        )
        pricing = price_bond(
            terms,
            yield_percent=request.yield_percent
            if request.mode == ValuationMode.FLAT_YIELD
            else None,
            curve=service.snapshot.curve
            if request.mode == ValuationMode.TREASURY_CURVE
            else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    snapshot = service.snapshot
    return {
        "mode": pricing.mode.value,
        "market_data_as_of": (
            snapshot.latest.observation_date.isoformat()
            if request.mode == ValuationMode.TREASURY_CURVE
            else None
        ),
        "clean_price": decimal_text(pricing.clean_price),
        "dirty_price": decimal_text(pricing.dirty_price),
        "accrued_interest": decimal_text(pricing.accrued_interest),
        "dv01_per_bond": decimal_text(pricing.dv01),
        "modified_duration_years": decimal_text(pricing.modified_duration, 10),
        "convexity_years_squared": decimal_text(pricing.convexity, 10),
        "risk_measure_basis": (
            "central 1 bp finite difference; parallel continuous zero-rate curve shift"
            if request.mode == ValuationMode.TREASURY_CURVE
            else "central 1 bp finite difference in nominal yield"
        ),
        "rounding": "internal Decimal precision 34; API amounts shown to 8 decimal places",
        "cashflows": [
            {
                "payment_date": flow.payment_date.isoformat(),
                "coupon": decimal_text(flow.coupon),
                "principal": decimal_text(flow.principal),
                "total": decimal_text(flow.amount),
            }
            for flow in pricing.cashflows
        ],
    }


@app.post("/api/elasticity")
def elasticity(request: ElasticityRequest) -> dict[str, object]:
    try:
        estimate = estimate_price_elasticity(
            tuple(
                PriceQuantityObservation(point.price, point.quantity)
                for point in request.observations
            )
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "method": "OLS of log(quantity) on log(price)",
        "price_elasticity": decimal_text(estimate.price_elasticity, 10),
        "r_squared": decimal_text(estimate.r_squared, 10),
        "observations": estimate.observations,
        "price_range": [decimal_text(estimate.minimum_price), decimal_text(estimate.maximum_price)],
        "quantity_range": [
            decimal_text(estimate.minimum_quantity),
            decimal_text(estimate.maximum_quantity),
        ],
        "interpretation": "descriptive association only; not causal without a suitable demand design",
        "source": "caller-supplied paired price/quantity data; Treasury yield snapshot contains no quantity field",
    }
