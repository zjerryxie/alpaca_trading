# Shared Investment Universes

Status: canonical  
Last reviewed: 2027-01-01  
Source files: `core/universes/__init__.py`, `core/universes/ETF_universe.json`, `core/universes/Stock_universe.json`, `paper_trading/cli.py`, `backtest/cli.py`, `research/strategies/mtf_rsi_pullback/cli.py`, `governance/strategies/strategy_universe.json`

## Summary

`core/universes/` is the single source of truth for the symbol scope of all
three blocks. The paper-trading process, the backtest process and research
prototypes read the same JSON files through `core.universes`; operational scope
has no block-local copies. A research prototype may retain a clearly labelled
legacy research scope as an explicit override.

`ETF_universe.json` is the default shared universe (32 US ETFs). It is the
default investment universe for paper/backtest symbol scope and for pipeline
registration when `scope.universe` is omitted. `Stock_universe.json` is a
shared single-stock research universe (currently `MU` — Micron Technology) used
by the exploratory `buy_with_stop_loss` pipeline. A universe can list a `name`,
`description`, `count`, `symbols` and optional `constituents` metadata.

## Security universe vs strategy universe

There are two complementary scope layers:

- **Security universe** (`core/universes/*.json`) — which symbols may be used by
  research, backtest and paper processes. `ETF_universe` is the default.
- **Strategy universe** (`governance/strategies/strategy_universe.json`) — which
  numbered strategy families (currently `#1`, `#2` and `#3`) a registered pipeline may select via
  `strategy_families`. It is a governance taxonomy/focus control, not a symbol
  list. Only registered families are accepted by
  `python -m governance.pipeline_registry validate`; see
  [Strategy universe policy](../governance/strategy-universe.md).

Both are single sources of truth: do not copy symbol lists or family IDs into
block-local files. Validation rejects unregistered strategy families and missing
or malformed security universe definitions.

## Loader behavior

`core.universes` provides:

- `available_universes()` — discover all JSON universes in `core/universes/`.
- `load_universe(name="ETF_universe")` — return a validated `Universe`.
- `load_universe_symbols(name="ETF_universe")` — return the ordered symbol tuple.
- `resolve_symbols(universe=..., symbols=..., default=...)` — resolve a CLI
  scope from either a universe name or explicit symbols. With none of the three
  supplied, it uses `ETF_universe`.
- `ensure_symbol_in_universe(symbol, name)` — validate a single-symbol workflow.

Validation fails closed on path traversal/invalid universe names, missing files,
empty or malformed symbol lists, duplicate symbols (de-duplicated in order) and
a declared `count` that does not match the unique symbol count. Symbols are
normalized to uppercase.

## How the three blocks use it

### Paper trading (Block 1)

```bash
python -m paper_trading.cli --strategy sma --universe ETF_universe --dollars 1000
python -m paper_trading.cli --strategy strategy_1 --universe ETF_universe --symbol XLK --dollars 1000
```

- Multi-symbol modes load their scope from `--universe` or explicit `--symbols`
  (using both is rejected). If neither is supplied, the default `ETF_universe`
  is used.
- `strategy_1` validates `--symbol` against `--universe` or the default
  `ETF_universe`; selecting a different shared universe is the override.
- Reports record the effective universe when a universe (explicit or default) is
  used. Explicit `--symbols` is an override and is not relabelled as a universe.
- A full-universe paper run expands the order scope; review dollar caps and
  intended exposure before using it.

### Backtest (Block 2)

```bash
python -m backtest.cli --mode portfolio --universe ETF_universe
python -m backtest.cli --mode strategy1-validate --universe ETF_universe --symbol XLK --use-cache
```

- `sma`, `evidence` and `portfolio` modes resolve symbols from the shared
  universe or explicit `--symbols`; no scope uses the default `ETF_universe`.
- `strategy1` modes validate the single `--symbol` against `--universe` or the
  default `ETF_universe`.
- `buy-with-stop-loss` validates the single `--symbol` against `Stock_universe`
  (default) and fetches the `SPY` benchmark separately; see
  [Buy-with-stop-loss profile](profiles/buy-with-stop-loss.md).
- Reports record the effective universe when a universe (explicit or default) is
  used.

### Research (Block 3, staging)

```bash
python -m research.strategies.mtf_rsi_pullback.cli --mode scan --universe ETF_universe
python -m research.strategies.adaptive_trading.cli --universe ETF_universe --symbol XLK
python -m research.strategies.hybrid_sma_rsi.cli --universe ETF_universe --symbol XLK
```

- The MTF prototype defaults to the shared `ETF_universe`; its legacy 50-symbol
  research scope is available explicitly via `--universe legacy` and its starter
  scope via `--universe starter`. Explicit `--symbols` overrides either.
- Single-symbol research CLIs validate their symbol against `--universe` or the
  default `ETF_universe`.
- Research may propose new universe files or changes, but promoted universe
  definitions belong in `core/universes/` so all blocks share the same scope.
- Pipeline registration defaults the missing `scope.universe` to `ETF_universe`;
  see [Pipeline registry policy](../governance/pipelines.md).

## Adding or changing a universe

1. Add or edit `core/universes/<Name>.json`.
2. Keep `count` equal to the number of unique symbols.
3. Run `python -m pytest` — `tests/test_universes.py` checks the shared loader
   and block integration.
4. Update this doc or the strategy doc if the scope change is material.

Do not copy a universe into `research/`, `paper_trading/` or `backtest/`. For
strategy family changes, use the separate procedure in
[Strategy universe policy](../governance/strategy-universe.md).
