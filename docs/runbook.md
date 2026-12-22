# Runbook

Status: canonical  
Last reviewed: 2026-12-22  
Source files: `main.py`, `profiles/mtf_rsi_pullback/cli.py`, `requirements.txt`

## Prerequisites

```bash
python -m venv .venv
source .venv/bin/activate       # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Create a local `.env` with your paper keys. No tracked `.env.example` exists in
the current tree, and no credentials belong in the repo.

Root `main.py` validates config at startup, so keys are needed even for cached
backtests.

## Verify the repo

```bash
pytest
```

See [Testing](testing.md).

## Root CLI

### Backtest

```bash
python main.py --mode backtest --symbols AAPL MSFT SPY
python main.py --mode backtest --symbols AAPL --fast 20 --slow 50 --benchmark SPY
```

Outputs return, final equity, Sharpe, max drawdown, trades, benchmark return,
excess, beta and annualized alpha.

### Evidence

```bash
python main.py --mode evidence --symbols AAPL MSFT --oos-ratio 0.3 --benchmark SPY
```

Outputs in-sample and OOS returns plus an OOS slippage sweep at `0/5/10/25 bps`.

### Portfolio backtest

```bash
python main.py --mode portfolio --symbols AAPL MSFT NVDA --lookback 126 --top-n 2 --rebalance-every 5
```

Optional `--use-bil` is reported as execution-layer behavior; the backtest itself
holds residual weight as cash.

### Paper execution check

```bash
python main.py --mode paper --symbols AAPL MSFT SPY --dollars 1000
```

This refreshes bars, derives the latest SMA signal, submits capped limit orders,
then reconciles the journal.

Before paper:

- confirm `ALPACA_PAPER=true`,
- confirm dollar caps,
- confirm `logs/orders.jsonl` is writable and gitignored,
- confirm you understand the strategy is a simple checker, not a full executor.

### Alpaca vs IBKR fill comparison

```bash
python main.py --mode paper --compare-ibkr ibkr_fills.csv
```

CSV columns: `symbol`, `side`, `qty`, `price`; optional `time`. This is import
and diff only. Do not add IBKR Gateway code.

## Profile CLI

### strategy_1: TECL crossover backtest

This workflow is backtest-only. The default window is 2018-01-01 to 2026-12-18
so walk-forward OOS covers multiple market regimes.

```bash
python -m profiles.strategy_1.cli --mode research --symbol XLK
python -m profiles.strategy_1.cli --mode validate --symbol XLK --folds 5
python -m profiles.strategy_1.cli --mode evidence --symbol XLK
python -m profiles.strategy_1.cli --mode paper --symbol XLK --dollars 1000
python -m profiles.strategy_1.cli --mode check-data
python -m profiles.strategy_1.cli --use-cache
```

The three-stage order is research → freeze params → validate → paper. Research
never writes config and validation never changes parameters.

See [Strategy 1](profiles/strategy-1.md).

### Adaptive trading (regime + mean-reversion/trend)

Research/backtest only (no execution adapter yet).

```bash
python -m profiles.adaptive_trading.cli --mode check-data --symbol XLK --use-cache
python -m profiles.adaptive_trading.cli --mode backtest --symbol XLK --use-cache
python -m profiles.adaptive_trading.cli --mode evidence --symbol XLK --use-cache
```

The 2026-12-22 paper-data review, corrected 2026 results, extended-history
results and the v2 enhancement roadmap are in the
[run record](profiles/adaptive-trading-run-2026-12-22.md) and
[decision 0007](decisions/0007-adaptive-v1-freeze-and-v2-enhancements.md).

See [Adaptive trading profile](profiles/adaptive-trading.md).

### MTF RSI Pullback profile

The MTF profile is experimental and untracked. Run it only after reading
[MTF RSI Pullback profile](profiles/mtf-rsi-pullback.md).

```bash
python -m profiles.mtf_rsi_pullback.cli --mode check-alignment --symbols SPY QQQ
python -m profiles.mtf_rsi_pullback.cli --mode scan --universe starter
python -m profiles.mtf_rsi_pullback.cli --mode backtest --use-cache
python -m profiles.mtf_rsi_pullback.cli --mode evidence --use-cache
python -m profiles.mtf_rsi_pullback.cli --mode paper --dollars 1000
```

Use `check-alignment` before trusting a 4H scan. Paper mode always refreshes
fresh closed bars.

## Safe operating sequence

1. Run `pytest`.
2. Run `research` only on IS data if parameters need selection.
3. Freeze the parameter set in config/code.
4. Run `validate`/`evidence`, not just `backtest`.
5. Inspect OOS and slippage sensitivity; do not tune on OOS.
6. Run `paper` with small dollar size.
7. Reconcile the journal.
8. Compare fills if another paper venue record exists.
9. Record the paper result before discussing evidence.

## Safety checklist

- [ ] `ALPACA_PAPER=true`
- [ ] No live phrase set accidentally
- [ ] `MAX_ORDER_DOLLAR_VALUE` and `MAX_POSITION_DOLLAR_VALUE` reviewed
- [ ] No secrets staged or committed
- [ ] Tests pass
- [ ] Parameters frozen before OOS reporting
- [ ] Journal path gitignored
- [ ] No client data or client claims

## Cache and logs

- Root bars: `data/*.parquet` (gitignored)
- Profile bars: `profiles/mtf_rsi_pullback/data/*.parquet` (gitignored)
- Root journal: `logs/orders.jsonl` (gitignored)
- Profile journal: `profiles/mtf_rsi_pullback/logs/orders.jsonl` (gitignored)

Delete stale cache only when you intend to refetch. Paper mode refreshes market
data regardless of cache.

## Related

- [Config](config.md)
- [Execution safety](execution-safety.md)
- [Troubleshooting](troubleshooting.md)
