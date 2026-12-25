# Idea: Adaptive Strategy v2 Enhancements

Status: **staging**, not implemented and not a runtime process  
Related: `docs/profiles/adaptive-trading.md` and decision `0007`

The adaptive v1 review found that the trend sleeve is effectively dormant,
exposure is mostly cash, the strategy trails XLK buy-and-hold over the extended
window, and daily exact-weight rebalancing creates cost drag.

Candidate v2 hypotheses to evaluate only with a frozen design and a fresh
holdout:

- **Repair the trend layer** — state-based participation rather than an exact
  RSI cross coincidence; do not reset trend state solely on a regime flip.
- **Direction-aware, sticky dispatcher** — signed slope plus hysteresis and
  minimum dwell time.
- **Turnover control** — no-trade band/drift threshold and reporting of signal
  trades separately from maintenance rebalances.
- **Honest benchmarks** — always report same-ETF buy-and-hold, SPY, cash,
  average exposure and beta.
- **Stronger evidence** — walk-forward folds, multiple ETFs/sectors, realistic
  commissions/spreads and a frozen parameter set.
- **Explicit warmup** — disclose or start measurement after warmup; do not count
  warmup cash as performance without disclosure.
- **Execution last** — add paper execution only after v2 passes the evidence
  gate, through `paper_trading/execution/` with limit orders, caps, journal and
  reconciliation.

This idea file is a staging list; it does not change `adaptive_trading` code or
authorize tuning on the already-used OOS window.
