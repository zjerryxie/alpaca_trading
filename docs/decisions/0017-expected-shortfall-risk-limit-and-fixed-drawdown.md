# 0017 Expected-shortfall risk limit and fixed drawdown cap

Status: accepted  
Date: 2027-01-01  
Source files: `governance/pipeline_registry.py`, `governance/pipelines.md`,
`governance/validation-gates.md`, `governance/pipelines/registry.json`,
`docs/profiles/two-tranche-adjustable-stop-2026-12-31.md`

## Decision

For the registered `two_tranche_adjustable_stop` pipeline (TECL/TQQQ):

- Use **99% one-day historical expected shortfall (CVaR / conditional VaR)** as
  the daily tail-risk limit instead of a 99% VaR quantile. Expected shortfall is
  the average loss in the worst 1% tail, not the 99% quantile itself.
- Compute it from the **504 trading days (two years)** immediately preceding the
  first day of the relevant test partition, ending on the prior trading day to
  avoid lookahead, and **fixed at Gate 1**; do not recalculate it during the
  test.
- Use two completely separated security sleeves: TECL $50,000 and TQQQ
  $50,000, total $100,000, with 100% gross and 50% single-security exposure
  caps.
- Fix the drawdown limit at **20% of allocated sleeve capital ($10,000 per
  symbol)** as a peak-to-trough cap.
- Keep the registry's `daily_var` block key for schema compatibility and add
  `measure` with values `var` (default) or `expected_shortfall`. Add optional
  `capital_sleeves` and `max_drawdown` fields. A fixed `max_drawdown` cap can
  satisfy the approved drawdown-limit requirement alongside the existing
  `rolling_drawdown` metric.

Risk-limit status remains `pending_approval` until the numeric expected-shortfall
limit is computed from the required data history and the allocation tolerance is
approved. No gate is passed by this decision; Gate 1 remains `not_evaluated`.

## Why

Expected shortfall measures the average severity of losses beyond the VaR
threshold and is better aligned with tail-risk monitoring than a single
quantile, especially when 99% is used. Two years of daily observations provide
more tail observations than one year. Fixing the resulting limit at Gate 1
avoids adaptive/rolling limit changes and lookahead.

## Consequences

- Registry policy/validator/docs support `expected_shortfall` in `daily_var`
  and fixed `max_drawdown` caps while preserving legacy `var` and
  `rolling_drawdown` records.
- The two-year lookback history, split dates and untouched OOS window still need
  to be recorded through the data policy; the current 2025–2026 exploratory
  cache is insufficient and contaminated for formal Gate 2 OOS.
- Expected shortfall remains subject to stress testing; the pre-registered 2020
  COVID crash and 2022 bear scenarios, gap/stop slippage, ex-distribution
  handling and volatility-decay/financing assumptions are still required before
  Gate 1/2.
- No broker, order, execution, data-download or MySQL behavior changed; paper
  remains the default, limit orders only, and no live path was added.
