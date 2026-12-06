# Problem 1 - High-Precision Bond Pricing Engine

**Candidate Name:** Aryan Puri

**Institution & Roll Identifier:** VIT Bhopal University | 23BCY10333

**GitHub Repository Link:** https://github.com/saimerit/high-precision-bond-pricing-engine

**Target Commit Hash:** Recorded in the release handoff after the verified implementation is committed.

## 1. Problem Definition

The system prices fixed-rate bonds with deterministic cash-flow valuation across market-data inputs, coupon schedules, day-count fractions, stubs, and settlement dates. Correct handling of accrued interest and term-sheet conventions is required; a learned price estimate would not provide the numerical invariants expected of a pricing engine.

## 2. Solution Approach with use case

The user supplies bond terms and chooses a flat yield or the latest locally stored Treasury curve. The engine validates dates, generates the schedule, computes future coupon and principal cash flows, discounts each flow, and returns clean price, dirty price, accrued interest, DV01, duration, and convexity. The trade-off is explicit convention coverage and auditability over unsupported issuer-specific features.

Public U.S. Treasury daily par yields are bootstrapped to discount factors; they are not treated as zero rates. Short tenors through six months use single-period simple discounting. One-year and longer par instruments use semiannual coupons with log-linear interpolation and joint terminal-node solving across intervening coupon dates. Valuation refuses cash flows outside the curve horizon.

## 3. User Interface Design

The browser page exposes bond terms, valuation mode, and the required yield input for flat-yield pricing. It displays clean/dirty prices, accrued interest, and rate-risk metrics alongside the market-data date and forecast diagnostics. The auxiliary forecast is labeled as research output and is not used to price the bond.

## 4. System Architecture & Technical Approach

The modular Python service separates immutable domain records, coupon schedule generation, day-count rules, par-curve calibration, present-value math, data ingestion, forecast training, HTTP endpoints, and browser presentation. `Decimal` is used for coupon amounts, discount factors, and present values at 34-digit working precision; output rounding occurs only at the reporting boundary. Supported conventions include ACT/ACT ISDA and ICMA, ACT/360, ACT/365F, 30/360 US, and 30E/360. The next-observation ridge model uses lagged Treasury yields and a chronological 80/20 validation split; it is a diagnostic, never the valuation authority.

## 5. Invariants, Concurrency & Edge Conditions

The 75 tests cover clean = dirty - accrued, zero coupon-date accrual, single maturity redemption, positive discount factors, nonfinite-input rejection, schedule contiguity, front stubs, February rolls, rising-yield price decline, convexity, negative yields, curve bounds, par-pillar repricing, and deterministic predictions. Pricing and curve operations isolate Decimal precision and rounding, including concurrent pricing. Domain objects are immutable; market data is a stable local snapshot. Business-day calendars, ex-coupon rules, callable features, issuer spreads, and default risk are outside this version.

Yield-price sensitivity is not price/quantity demand elasticity. Treasury data contain yields only. A separate endpoint fits a descriptive log(quantity)-on-log(price) slope to user-supplied paired observations; causal interpretation requires a suitable demand design.

## 6. Empirical Benchmarks & Performance Metrics

The frozen sample contains 4,232 observations from 2010-01-04 through 2026-12-03. The chronological holdout contains 847 observations (9,317 tenor predictions). On the last 20%, forecast MAE/RMSE were 0.035147/0.048571 percentage points versus persistence at 0.034241/0.048243; this model did not beat the baseline, so it remains diagnostic only. In the pinned Python 3.13.7 Debian 12 container (WSL2, 12 logical CPUs reported), 150 serial 5-year valuations measured p50/p95 latency of 9.4112/12.2808 ms and 102.7 valuations/second. The run used Decimal precision 34, a 13-node Treasury curve, a $1,000,000 semiannual sample bond, and one valuation per bond. Local build-to-health took 30.84 seconds with cached base images. These are local results, not service-level guarantees. Do not interpret forecast error as price error.

## 7. Trade-Off Analysis & Scalability Limits

The current engine favors auditable cash-flow loops and high-precision Decimal math over vectorized bulk pricing. For larger portfolios, the bottleneck is per-bond schedule construction and repeated transcendental discounting. Remediation is to cache immutable schedules, precompute curve discount factors at shared payment dates, batch bonds by convention, and profile before considering a compiled numeric kernel. A future market snapshot refresh requires a controlled rebuild/retrain; a live feed should add versioned snapshots and stale-data monitoring.

## 8. AI Assistance Audit Log (Mandatory)

GPT-6 assisted implementation planning, code generation, and review. One generated defect reused `0.01` (a hundredth of a basis point in the curve-shift API) for curve DV01 while normalizing duration as a one-basis-point shock. A duration/DV01 invariant exposed an implausibly small duration; curve mode now shifts by 1 bp. Release tests also check par-curve repricing and February coupon rolls. The forecast comparison above is reported even though it underperforms persistence.
