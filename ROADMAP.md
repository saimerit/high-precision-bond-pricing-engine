# Build roadmap and release status

## 1. Establish reproducible valuation boundaries

Define immutable bond terms, explicit settlement rules, coupon frequency, fixed-rate
cash flows, supported day counts, and front-stub policies. Keep pricing independent
of network access and auxiliary machine learning. Reject unsupported inputs rather
than guessing term-sheet conventions.

Status: implemented. Fixed-rate, non-callable instruments only. Business-day
adjustments, ex-coupon rules, floating coupons, credit spreads, and optionality are
explicit future extensions.

## 2. Implement and verify deterministic financial math

Generate schedules from the maturity roll. Compute contractual cash flows, accrued
interest, clean/dirty prices, DV01, duration, and convexity using a fixed Decimal
context. Calibrate a discount curve from par yields and verify every calibration
instrument reprices to par under the same interpolation used for valuation.

Status: implemented; release regression checks include curve-pillar repricing,
February rolls, short/long front stubs, precision isolation, and deterministic results.

## 3. Fetch public market data with provenance

Download the official U.S. Treasury par-yield XML feed, normalize dates and tenor
columns, retain missing observations, and save retrieval metadata. Bundle a frozen
snapshot for offline evaluation; refresh only through an explicit command.

Status: implemented. The snapshot contains 4,232 daily observations from
2010-01-04 through 2026-12-03. Yields are percentages and are not spot rates.

## 4. Train and evaluate an auxiliary model

Train a per-tenor ridge autoregression using lagged yields. Hold out the final 20%
chronologically, compare with persistence, then refit for next-observation forecasts.
Report validation errors even when the trained model underperforms the baseline.

Status: implemented. The forecast is not used for pricing. The 2M and 4M tenors are
excluded from forecasting because their shorter histories would truncate training.
The bundled validation uses 847 held-out dates and 9,317 tenor predictions.

## 5. Deliver the application

Expose health, market-data, bond-pricing, and optional descriptive price/quantity
elasticity endpoints. Provide a browser form with cash-flow and risk results.
Separate input validation, domain calculations, persistence, and presentation.

Status: implemented. Elasticity requires caller-supplied paired observations;
Treasury yield history provides no demand quantity data.

## 6. Validate and publish

Run the frozen dependency installation, unit/invariant/API tests, sample evaluation,
and container build. Record measured benchmarks and the required concise submission
report. Add CI on pushes and pull requests. Publish the verified `main` branch and
record the exact immutable target commit in the submission handoff.

Status: verified and published on the public `main` branch. All 75 tests pass on
Windows, the pinned Linux container, and GitHub Actions; the sample evaluation and
API smoke checks pass. SUBMISSION.md records the frozen implementation SHA and
container benchmark. Personal email configuration and the coordinator email are
intentionally excluded; release commits use GitHub's privacy no-reply address.

## 7. Future scaling work

Profile portfolio workloads before optimizing. Cache immutable schedules, group
shared payment dates, and cache discount factors per market snapshot. Use processes
or a compiled kernel when measured Decimal CPU work dominates. Add versioned live
snapshots, stale-feed monitoring, holiday calendars, and independent numerical
library parity before extending instrument coverage.
