# 0015 Financial validation vs non-financial data and industry backtest gates

Status: accepted  
Date: 2027-01-01  
Source files: `governance/validation-gates.md`, `governance/data-policy.md`,
`governance/README.md`, `docs/backtest-evidence.md`, `docs/data.md`, `AGENTS.md`

## Decision

Document explicitly why this repository's validation gates differ from generic
offline ML validation and common industry backtest gates: financial market data
is not like non-financial datasets such as image data or social-media text data.

Non-financial datasets usually provide many exchangeable samples from a
relatively stable distribution. Random train/validation/test splits,
cross-validation and held-out accuracy/F1 metrics are reasonable defaults
because unseen random samples estimate generalization. Financial markets instead
provide one non-stationary, serially dependent, adaptive realized path with low
signal-to-noise, regime shifts, overlapping labels, point-in-time/survivorship
hazards, transaction costs, capacity constraints and execution feedback. This is
a difference in validation design, not a claim that non-financial evaluation is
easy.

The rationale and gate differences are now recorded in:

- `governance/validation-gates.md` — section "Why financial validation differs
  from non-financial data and industry backtest gates", including the comparison
  table and consequences;
- `governance/data-policy.md` — rationale for chronological, purge/embargo and
  non-reusable financial splits;
- `docs/backtest-evidence.md` — explanation of why a generic industry-style
  single backtest is not decision-grade here;
- `governance/README.md`, `README.md`, `AGENTS.md` and `docs/data.md` — concise
  policy summaries and navigation.

## Why the gates are different from generic industry backtest gates

A generic industry backtest gate often stops at a historical simulation with a
headline return/Sharpe, a train/test split that may be random or reused, and
limited attention to trial counts, capacity or live operations. That is not
sufficient for financial time series:

- **Chronological splits, never random shuffle.** Serial dependence and
  overlapping holding-period labels leak future information across boundaries;
  purge/embargo spans are required where horizons overlap.
- **Bounded validation and single-use OOS.** Validation is one pre-registered
  selection pass and never Gate 2 evidence. Repeated inspection of a test set
  turns it into a validation set; OOS is opened once after full design freeze,
  and any design change contaminates it and requires a fresh holdout.
- **Pre-registered trials and multiple-testing accounting.** With low
  signal-to-noise and many plausible strategies, a best-of-many result is easy
  to manufacture by chance. Gate 2 reports pre-registered/actual trial counts
  and a multiple-testing adjustment or justified `not_applicable` disclosure.
- **Costs, capacity and risk are part of the result.** Backtests use realistic
  next-bar fills, slippage/cost sweeps, allocation-matched benchmarks, VaR,
  drawdown and exposure limits. Leveraged/inverse/high-volatility designs also
  require 2020 COVID crash and 2022 bear stress windows, gap/stop slippage,
  ex-distribution handling and volatility-decay/financing costs.
- **Forward execution and live operations are separate tests.** Gate 2 cannot
  validate operational latency, rejects, partial fills, journal reconciliation
  or live behavior. Gate 3 paper uses new forward data and bracket parity;
  Gate 4 live small-capital incubation tests live fills and controls.
- **Passing is not a permanent certificate.** Markets are non-stationary and
  alpha decays, so Gate 5 requires continuing production monitoring of parity,
  slippage drift, drawdown/VaR/exposure, incidents and alpha-decay triggers,
  with a kill switch, demotion path and no automatic rebalancing/liquidation.

Safety invariants are unchanged: paper-first default, explicit live approval
phrase, limit orders only, fail-closed dollar caps, idempotency, journaling and
reconciliation. No broker, execution, data-download or MySQL behavior changed.

## Consequences

- The policy rationale is visible alongside the rules rather than only implied
  by the gate metrics.
- A generic industry-style backtest with a reused/random holdout or undisclosed
  search cannot be cited as Gate 2 evidence here.
- Future policy edits must preserve the financial-data reasoning for
  chronological splits, trial accounting, single-use OOS, execution stages and
  continuing production monitoring.

## Related

- [Validation gates](../../governance/validation-gates.md)
- [Data policy](../../governance/data-policy.md)
- [Backtest and evidence](../backtest-evidence.md)
- [Data guide](../data.md)
- [Decision 0011: data policy](0011-data-policy.md)
- [Decision 0012: data-usage assignments](0012-data-usage-assignments.md)
- [Decision 0014: Gate 5 production monitoring, leverage stress and trial accounting](0014-gate-5-production-monitoring-leverage-and-trial-accounting.md)
