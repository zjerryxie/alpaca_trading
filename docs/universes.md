# Shared Investment Universes

Status: canonical  
Last reviewed: 2026-12-25  
Source files: `core/universes/__init__.py`, `core/universes/ETF_universe.json`, `paper_trading/cli.py`, `backtest/cli.py`, `research/strategies/mtf_rsi_pullback/cli.py`

## Summary

`core/universes/` is the single source of truth for the symbol scope of all
three blocks. The paper-trading process, the backtest process and research
prototypes read the same JSON files through `core.universes`; there are no
block-local or duplicated universe lists.

`ETF_universe.json` is the default shared universe (32 US ETFs). It can list a
`name`, `description`, `count`, `symbols` and optional `constituents` metadata.

## Loader behavior

`core.universes` provides:

- `available_universes()` — discover all JSON universes in `core/universes/`.
- `load_universe(name="ETF_universe")` — return a validated `Universe`.
- `load_universe_symbols(name="ETF_universe")` — return the ordered symbol tuple.
- `resolve_symbols(universe=..., symbols=..., default=...)` — resolve a CLI
  scope from either a universe name or explicit symbols.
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
  (using both is rejected).
- `strategy_1` validates `--symbol` against `--universe` when supplied.
- Reports record the universe name when `--universe` is used.
- A full-universe paper run expands the order scope; review dollar caps and
  intended exposure before using it.

### Backtest (Block 2)

```bash
python -m backtest.cli --mode portfolio --universe ETF_universe
python -m backtest.cli --mode strategy1-validate --universe ETF_universe --symbol XLK --use-cache
```

- `sma`, `evidence` and `portfolio` modes resolve symbols from the shared
  universe or explicit `--symbols`.
- `strategy1` modes validate the single `--symbol` against the shared universe
  when `--universe` is supplied.
- Reports record the universe name when `--universe` is used.

### Research (Block 3, staging)

```bash
python -m research.strategies.mtf_rsi_pullback.cli --mode scan --universe ETF_universe
python -m research.strategies.adaptive_trading.cli --universe ETF_universe --symbol XLK
python -m research.strategies.hybrid_sma_rsi.cli --universe ETF_universe --symbol XLK
```

- The MTF prototype can use the shared universe directly as its scan scope.
- Single-symbol research CLIs validate their symbol against `--universe` when
  supplied.
- Research may propose new universe files or changes, but promoted universe
  definitions belong in `core/universes/` so all blocks share the same scope.

## Adding or changing a universe

1. Add or edit `core/universes/<Name>.json`.
2. Keep `count` equal to the number of unique symbols.
3. Run `python -m pytest` — `tests/test_universes.py` checks the shared loader
   and block integration.
4. Update this doc or the strategy doc if the scope change is material.

Do not copy a universe into `research/`, `paper_trading/` or `backtest/`.
