# Strategies

Status: canonical  
Last reviewed: 2026-12-22  
Source files: `core/contracts.py`, `core/strategies/ma_crossover.py`, `core/strategies/portfolio.py`, `research/strategies/mtf_rsi_pullback/strategy.py`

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

## Research rule

Do not tune parameters on the same data used to report performance. Freeze the
parameter set first, then use an out-of-sample window, realistic costs, a
benchmark and a paper record.

See [Backtest and evidence](backtest-evidence.md).

## Related

- [Architecture](architecture.md)
- [Backtest and evidence](backtest-evidence.md)
- [Decision: portable strategy contract](decisions/0003-portable-strategy-contract.md)
