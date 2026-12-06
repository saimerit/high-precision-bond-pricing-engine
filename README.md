# High-Precision Bond Pricing Engine

A deterministic fixed-income pricing service for fixed-rate bonds. It supports flat-yield and bootstrapped U.S. Treasury curve valuation, explicit coupon schedules and day-count conventions, clean/dirty price reporting, and finite-difference rate-risk metrics. A small ridge autoregressor forecasts the next Treasury curve observation for research only; it never supplies prices to the valuation engine.

## Run the application

With Docker Desktop running, the single build-and-run command is:

```powershell
docker compose up --build
```

Open [http://localhost:8000](http://localhost:8000). The container binds the app to the local machine, runs the sample evaluation, and then serves the UI. Stop it with `Ctrl+C`; run `docker compose down` to remove the container.

The repository includes a frozen Treasury data snapshot so the build and sample valuation do not require a network call. Refresh it explicitly when desired:

```powershell
uv sync --frozen --extra dev
uv run bond-engine fetch-data --start-year 2010 --end-year 2026
uv run bond-engine train-model
uv run bond-engine demo
uv run pytest
uv run bond-engine serve
```

The fetch command replaces the snapshot with official daily observations for the requested years and writes retrieval metadata. Update the end year when running after 2026. A refresh requires network access; pricing and tests use the local snapshot.

## What the engine does

- Generates monthly, quarterly, semiannual, or annual coupon schedules with month-end preservation and short- or long-first stubs.
- Supports ACT/ACT ISDA, ACT/ACT ICMA, ACT/360, ACT/365F, 30/360 US, and 30E/360.
- Prices future coupon and principal cash flows using `Decimal` arithmetic at 34-digit working precision. Intermediate calculations are not rounded; reported monetary outputs are rounded to eight decimal places.
- Calculates accrued interest, clean and dirty prices, DV01, modified duration, and convexity. Rate-risk metrics use a parallel one-basis-point shift (a flat-yield shift or a continuously compounded zero-curve shift, depending on mode).
- Fetches the U.S. Treasury Daily Treasury Par Yield Curve feed without an API key and bootstraps its par quotes to discount factors. Tenors up to six months use simple single-period discounting; one-year and longer maturities use semiannual par bonds. Each new terminal discount factor is solved jointly with intervening log-linear coupon discount factors, so every calibration instrument reprices to par.
- Trains a per-tenor ridge autoregressor on lagged yields with a chronological 80/20 holdout. It is a next-observation forecast diagnostic, not an input to the deterministic price calculation.

Public Treasury observations are U.S. government benchmark quotes, not corporate credit curves, bond transaction prices, or trading volumes. The engine therefore does not estimate issuer spreads or infer price/quantity demand elasticity from Treasury yields. A separate endpoint accepts paired price/quantity data for a descriptive estimate. DV01 and duration measure price sensitivity to yield; they are not demand elasticity.

## API

- `GET /api/health` - service and latest market-data date.
- `GET /api/market/latest` - latest par quotes, bootstrap assumptions, and forecast validation metrics.
- `POST /api/price` - price a bond in `flat_yield` or `treasury_curve` mode.
- `POST /api/elasticity` - estimate a descriptive log-log price/quantity slope from caller-supplied paired observations; this is not a causal estimate.

The API accepts ISO dates, coupon rate in percent, face value, coupon frequency, day-count convention, end-of-month policy, and front-stub rule. Flat-yield mode also requires `yield_percent`; curve mode uses the latest local Treasury snapshot. Unsupported settlements, invalid terms, and curve-horizon violations return a validation error.

Example request:

```json
{
  "issue_date": "2024-01-02",
  "settlement_date": "2025-01-02",
  "maturity_date": "2029-01-02",
  "coupon_rate_percent": "4.25",
  "face_value": "100",
  "frequency": 2,
  "day_count": "ACT/ACT ICMA",
  "mode": "flat_yield",
  "yield_percent": "4.50"
}
```

## Repository map

```text
README.md                 Architecture, setup, and execution
ROADMAP.md                Build phases, verified scope, and future extensions
IMPLEMENTATION_TRACKER.md  Release checklist and deferred review items
SUBMISSION.md             Assignment write-up (800-word maximum)
Dockerfile / compose.yaml Pinned container and one-command run
src/bond_engine/          Domain, conventions, schedule, curve, pricing, API, and training code
tests/                    Unit, edge-case, invariant, and API tests
data/market/              Frozen public Treasury quote snapshot and provenance
data/models/              Trained auxiliary forecast coefficients and holdout metrics
web/                      Browser pricing interface
```

## Design boundaries

The pricing function accepts immutable bond terms and an explicit discount curve or yield, with no dependency on the network or HTTP framework. Market-data parsing, yield-curve calibration, schedule generation, risk calculations, forecasting, and presentation remain separate modules. Domain records are immutable; source data is reproducibly snapshotted; all model validation is chronological. No learned estimate can override cash-flow pricing, and curve interpolation refuses to extrapolate beyond the final market node during valuation.

The public repository is [saimerit/high-precision-bond-pricing-engine](https://github.com/saimerit/high-precision-bond-pricing-engine). `SUBMISSION.md` records the measured benchmark, tested runtime, and frozen implementation commit. GitHub Actions installs the frozen dependencies, runs all 75 tests, and executes the sample evaluation on pushes and pull requests to `main`.
