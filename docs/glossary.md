# Glossary

Status: canonical  
Last reviewed: 2026-12-26

## Account and safety

**Paper** — Alpaca paper account. Default mode. No real money.

**Live** — Alpaca real-money account. Locked by default; requires both
`ALPACA_PAPER=false` and `ALPACA_ALLOW_LIVE=I_UNDERSTAND_LIVE_TRADING`.

**Live phrase** — `I_UNDERSTAND_LIVE_TRADING`. Exact value required to unlock
live mode.

**Fail closed** — On uncertainty or guard breach, refuse the action rather than
guess or silently reduce it.

**Dollar cap** — Mandatory per-order or per-position notional limit checked
before submission.

**Adapter gate** — `AlpacaBroker._assert_paper_gate()` check inside the broker
adapter, independent of CLI/config.

## Orders

**Limit order** — Order with a specified maximum buy price or minimum sell
price. The only order type used here.

**Marketable limit** — Limit price slightly through the last trade so it is
likely to fill immediately, without using a market order.

**bps** — Basis points; `1 bps = 0.01%`. `LIMIT_OFFSET_BPS=5` means `0.05%`.

**client_order_id** — Caller-supplied idempotency key. Reusing it replays an
existing Alpaca order instead of double-submitting.

**Idempotent replay** — Returning an existing order for a reused client ID.

**Journal** — Append-only JSONL record of order intents and updates.

**Reconciliation** — Refreshing journal rows against Alpaca's current order
state.

**Partial fill** — `0 < filled_qty < qty`.

**Bracket order** — Entry order with linked stop-loss and take-profit legs.

**GTC / DAY** — Time-in-force values: good-til-canceled / good for the day.

## Strategy and portfolio

**Signal** — `1` buy, `-1` sell, `0` hold on a bar.

**TargetWeights** — Portable `{symbol: weight}` portfolio intent.

**Long-only** — No short positions; weights are non-negative.

**Cash buffer** — Fraction of NAV deliberately left uninvested.

**BIL** — Cash-equivalent ETF used by the execution-layer rebalancer to park
residual weight when enabled.

**Rebalance** — Move from current positions toward target weights.

**NAV** — Net asset value; cash plus position market value.

**OrderIntent** — Broker-agnostic whole-share delta produced by the rebalancer.

## Backtest and evidence

**Next-bar-open fill** — A signal from bar T is executed at bar T+1's open to
avoid lookahead bias.

**Lookahead bias** — Using information that would not have been available at
decision time.

**Slippage** — Modeled cost between expected and actual fill price.

**OOS** — Out-of-sample; data withheld from parameter selection.

**IS** — In-sample; data used for research/fitting.

**Benchmark** — Reference symbol, usually SPY, used for excess return/beta/alpha.

**Excess return** — Strategy return minus benchmark return.

**Beta** — Sensitivity of strategy returns to benchmark returns.

**Alpha** — Benchmark-adjusted return; annualized in the single-symbol engine.

**Sharpe** — Mean return divided by standard deviation, annualized with
`sqrt(252)`.

**Max drawdown** — Largest peak-to-trough equity decline.

**Profit factor** — Gross wins divided by gross losses in the MTF engine.

**Frozen parameters** — Fixed parameter set chosen before OOS evaluation.

## Governance, allocation and risk

**Allocation policy** — Central record in `governance/allocations/policies.json`
defining strategic target weights and optional tactical ranges. A pipeline
selects one policy at registration; policy weights are not a research tuning
choice.

**Registration defaults** — Registry-level values used only when a pipeline
omits the field: `balanced_70_10_20` (70% stock/equity, 10% bond/fixed income,
20% cash), a ±5pp allocation tolerance band and the `ETF_universe` investment
universe. Explicit pipeline values override them; the default band keeps
`pending_approval` status and grants no gate approval.

**Default investment universe** — `ETF_universe` from `core/universes/`. Used by
paper/backtest CLI scope when neither `--universe` nor explicit `--symbols` is
given, and by pipeline registration when `scope.universe` is omitted.

**Tactical range** — Asset-class weight range declared by the allocation policy
for signal-driven strategies (for example, a single-ETF model that may move to
cash). A weight inside the declared range is a model target, not allocation
drift.

**Tolerance band** — Per-asset-class absolute allowance registered at pipeline
registration, in percentage points (5 = ±5pp, not ±5% relative). Together with
any declared tactical range it defines the allowed weight; an out-of-band weight
creates an allocation-drift event for manual review.

**Allocation-drift event** — Timestamped `allocation_events` record with target,
actual weight, deviation, allowed band, alert message, alert delivery outcome and
manual-review state. It does not trigger an automatic rebalance.

**Risk budget / risk limits** — Owner-approved per-pipeline configuration:
capital budget (and optional per-symbol sleeves), daily tail-risk limit,
drawdown limit(s) and exposure limits. Missing approval blocks new gates and
formal OOS/paper evaluation.

**Daily VaR limit** — Maximum one-trading-day loss at a documented confidence
(default 95%, historical, 252-trading-day lookback), expressed as a percentage
of the approved capital budget.

**Expected shortfall (CVaR / conditional VaR) limit** — Average one-trading-day
loss in the tail beyond the confidence threshold (for example 99% over a
504-trading-day lookback), stored in the registry's `daily_var` block with
`measure: expected_shortfall`; may be fixed at Gate 1.

**Fixed max drawdown limit** — Optional fixed peak-to-trough loss cap as a
percentage of allocated capital and/or USD per sleeve, with scope and basis.

**Rolling drawdown limit** — Maximum peak-to-trough loss over a rolling
21-trading-day window, expressed as a percentage of the approved capital budget;
since-inception/max evaluation drawdown is also reported.

**Risk event** — Timestamped record of a reached/breached risk threshold with
metric, threshold, observed value, alert delivery status and manual-review
state. Required in formal OOS and paper records; an empty list is not proof of
no breach without an `assessed` status.

**Sortino ratio** — Downside-risk performance metric (excess return divided by
downside deviation). Reported with Sharpe when data supports it; in registry
schema v2 it is not a loss limit or automatic stop/alert threshold.

**Scheduled rebalance review** — A recurring calendar review of portfolio
weights. Future scope, not implemented; current out-of-band events are reviewed
manually as they occur.

## Data

**IEX** — Alpaca free/retail feed used by the root downloader.

**SIP** — Consolidated US equity feed used by the MTF profile by default.

**Adjustment** — Corporate-action handling: `all`, `split`, `dividend`, `raw`.

**Parquet cache** — Local columnar files of OHLCV bars.

**Forming bar** — A bar whose time window has not closed yet.

**Bar start timestamp** — Alpaca timestamp convention; a 4H bar stamped 13:00Z
covers `[13:00Z, 17:00Z)`.

## Project boundaries

**myInvestment** — Separate client-facing IBKR platform. Not this repo.

**Personal account** — This project's scope: one Alpaca account, no client data.

**Exploratory** — A result with incomplete evidence; not a track record or
client claim.
