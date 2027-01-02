# Strategies

Status: canonical  
Last reviewed: 2027-01-01  
Source files: `core/contracts.py`, `core/strategies/ma_crossover.py`, `core/strategies/portfolio.py`, `research/strategies/mtf_rsi_pullback/strategy.py`, `governance/strategies/strategy_universe.json`

## Summary

Strategies emit signals or target weights. They never construct broker orders or
call Alpaca. This keeps research portable between the personal Alpaca sandbox
and `myInvestment`.

## Contracts

### `BaseStrategy`

```python
generate_signals(df) -> DataFrame with a "signal" column
```

Signal meaning:

- `1` — buy / enter long
- `-1` — sell / exit long
- `0` — hold / no action

### `PortfolioStrategy`

```python
target_weights(data: dict[str, DataFrame]) -> dict[str, float]
```

`TargetWeights` is `{symbol: weight}`:

- long-only,
- non-negative,
- sum at most `1.0`,
- remainder is cash or a cash-equivalent such as BIL.

`validate_weights()` raises on negative weights or gross exposure above `1.0`.

### `OrderIntent`

`PortfolioRebalancer.compute_orders()` converts target weights into whole-share
`OrderIntent` objects. An intent is a desired delta, not a broker order. It can
be split into chunks that respect `max_order_dollars`.

## Built-in root strategies

### `MovingAverageCrossover`

- Fast/simple moving average and slow/simple moving average on `close`.
- `target_pos = 1` when fast SMA > slow SMA.
- `signal` is the change in `target_pos`, so it triggers only on crossover bars.
- Requires at least `slow_window + 1` bars.
- Defaults in `backtest/cli.py` / `paper_trading/cli.py`: fast `20`, slow `50`.

### `EqualWeightStrategy`

- Every available symbol gets `(1 - cash_buffer_weight) / n`.
- Default cash buffer `0.05`.

### `MomentumPortfolioStrategy`

- Computes trailing return over `lookback` bars.
- Ranks descending, filters by `min_return`, selects top `top_n`.
- Equal-weights selected names after the cash buffer.
- Defaults in `backtest/cli.py`: lookback `126`, top_n `3`.

## Experimental profile strategy

`MTFRSIPullbackStrategy` emits `TradeSignal` objects from Daily and 4-hour bars:

- Daily trend: close > SMA200 and EMA50 > SMA200.
- Entry: daily trend OK and 4H RSI crosses up through `rsi_entry_threshold`
  (default `35`).
- Exit: 4H RSI crosses up through `rsi_exit_threshold` (default `68`).
- ATR-based stop-loss and optional take-profit levels are included in the
  signal for the executor/backtest.

The profile is isolated under `research/strategies/mtf_rsi_pullback/` and is currently an
experimental, untracked area. See
[MTF RSI Pullback profile](profiles/mtf-rsi-pullback.md).

A second named workflow, `strategy_1`, uses the same SMA crossover contract on a
single ETF (TECL) with fast `10` daily bars and slow `63` daily bars for a fixed
2018-01-01 to 2026-12-18 window. It supports walk-forward OOS and a paper-only
execution stage. See
[Strategy 1](profiles/strategy-1.md).

`research/strategies/adaptive_trading/` is a research profile that adds a regime dispatcher:
trending markets use SMA+RSI; range markets use a mean/STD band with a
base/tilt stock-cash allocation. It is weight-based and backtest/evidence only.
A 2026-12-22 paper-data review found the trend sleeve nearly inactive and the
extended-window OOS below XLK buy-and-hold; the corrected results and v2
enhancement roadmap are in the
[run record](profiles/adaptive-trading-run-2026-12-22.md) and
[profile doc](profiles/adaptive-trading.md).

## Strategy universe

Before a strategy can become a pipeline it must map to one or more registered
strategy families in the focused
[strategy universe](../governance/strategy-universe.md)
(`governance/strategies/strategy_universe.json`). That catalogue is the
strategy-side counterpart of the shared security universe: only families listed
there may be referenced by `strategy_families` in
`governance/pipelines/registry.json`.

Registered families by strategy number:

| No. | Family ID |
|---|---|
| #1 | `two_tranche_adjustable_stop` |
| #2 | `mean_reversion` |
| #3 | `vwma_volume_breakdown` |

High-frequency trading (`high_frequency`) and market making (`market_making`)
are explicitly excluded for the current Alpaca paper stack. Pipeline
registration must select from this numbered universe. The catalogue's `fit`
flags guide feasibility but do not approve or promote a strategy; the normal
stage gates still apply.

Registered research-stage pipelines:

| Pipeline | Family | Stage / status |
|---|---|---|
| `two_tranche_adjustable_stop` | #1 `two_tranche_adjustable_stop` | research / active; Gate 1 not evaluated |
| `spy_mean_reversion` | #2 `mean_reversion` | research / active; Gate 1 not evaluated |
| `vwma_volume_breakdown` | #3 `vwma_volume_breakdown` | research / active; Gate 1 not evaluated |

The `vwma_volume_breakdown` family is a read-only intraday exit-alert overlay
for existing TECL/TQQQ long positions, not a broker or paper-trading runner. It
uses Session VWAP and EXPMA(5/10) for an early warning, KDJ(9,3,3) for
overbought trim, deep-oversold suppression and death-cross confirmation, then
VWMA(5/10/20), downward gap and time-of-day-normalized volume conviction to
confirm a Tier 2 breakdown alert; closing-auction bars are excluded and no entry
rule is defined. See its
[exploratory profile](profiles/vwma-volume-breakdown-2027-01-01.md) and
[decisions 0020](decisions/0020-update-vwma-monitor-with-session-vwap-and-expma.md)
and [0021](decisions/0021-add-kdj-filter-to-vwma-monitor.md).

```bash
python -m governance.strategy_universe list
python -m governance.strategy_universe show '#1'
python -m governance.pipeline_registry validate
```

## Quantitative researcher focus

Quantitative researcher/strategist work follows the
[Quantitative Researcher Checklist](../governance/quant-researcher-checklist.md):
data hygiene and PIT alignment, single-factor IC/ICIR/decay, collinearity/PCA and
quantile/regime checks, net-of-cost portfolio simulation and single-use OOS
freeze, then attribution/MCTR/implementation-shortfall review. The checklist
applies only to quantitative research, **not macro/discretionary or other
researchers**, and its starting references are not automatic promotion gates.
All roles still follow the strategy universe, data policy, assignments and
[validation gates](../governance/validation-gates.md).

## Research rule

Do not tune parameters on the same data used to report performance. Freeze the
parameter set first, then use an out-of-sample window, realistic costs, a
benchmark and a paper record.

See [Backtest and evidence](backtest-evidence.md).

## Related

- [Architecture](architecture.md)
- [Backtest and evidence](backtest-evidence.md)
- [Strategy universe policy](../governance/strategy-universe.md)
- [Quantitative Researcher Checklist](../governance/quant-researcher-checklist.md)
- [Decision: portable strategy contract](decisions/0003-portable-strategy-contract.md)
