# Glossary

Status: canonical  
Last reviewed: 2026-12-20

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
