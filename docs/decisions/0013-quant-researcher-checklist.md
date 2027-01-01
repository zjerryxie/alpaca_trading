# 0013 Quantitative researcher checklist

Status: accepted  
Date: 2026-12-29  
Source files: `governance/quant-researcher-checklist.md`,
`governance/validation-gates.md`, `governance/data-policy.md`,
`governance/strategy-universe.md`, `AGENTS.md`

## Decision

Add a canonical [Quantitative Researcher Checklist](../../governance/quant-researcher-checklist.md)
covering the quantitative researcher/strategist focus across five stages:

1. Factor identification and data hygiene — economic rationale, point-in-time
   alignment, outlier winsorization, standardization/neutralization and data
   provenance/splits.
2. Single-factor efficacy — mean rank IC, ICIR, IC win rate, Newey–West t-stat,
   IC decay and signal autocorrelation/turnover.
3. Factor selection and matrix construction — pairwise collinearity, PCA /
   Gram–Schmidt orthogonalization, quantile monotonicity, regime stability and
   composite alpha weighting.
4. Portfolio simulation and net factor performance — transaction costs/slippage,
   net Sharpe/IR/drawdown/Calmar/turnover, single-use frozen OOS test and
   risk-limit/paper-readiness checks.
5. Performance attribution — Brinson/factor return decomposition, marginal
   contribution to risk and implementation-shortfall audit.

The checklist is scoped **only to quantitative researcher/strategist work**. It
is not the macro/discretionary researcher checklist, and non-quantitative roles
are not required to apply factor-IC or cross-sectional quantile gates. All roles
still follow the strategy universe, data policy, data-usage assignments and
validation gates.

## Guardrails

- Checklist thresholds are starting references and evidence prompts, not
  automatic pass/fail gates. Each pipeline must pre-register its objective,
  thresholds and applicability in its research note before analysis, and must
  not choose thresholds after viewing validation or out-of-sample results.
- Formal promotion still requires the Gate 1–4 decisions in
  [Validation gates](../../governance/validation-gates.md).
- Items that do not apply (for example cross-sectional IC/decile/PCA tests on a
  thin or single-asset time-series design) must be recorded as
  `not_applicable` with a reason, not silently omitted or fabricated.
- Quantitative work follows data-usage assignments: `calibration_fit` for
  fitting, `validation_selection` for one pre-registered selection pass, and
  `out_of_sample_final` for one frozen Gate 2 evaluation. Validation and OOS
  cannot be tuned.
- Execution realism is the local Alpaca paper stack. Do not add IBKR Gateway
  connections, market orders, live credentials or client claims. Implementation
  shortfall compares backtest fills against Alpaca paper fills/journal/
  reconciliation and Gate 3 parity, not IBKR fills.
- Research remains staging only; `#4 relative_value_arbitrage` and
  `#5 statistical_arbitrage` stay `research_only` until a separate long/short,
  intraday or multi-leg execution design is approved.
- LLM/agent output remains research input only, never a factor oracle or signal.

## Consequences

- Quantitative researcher deliverables in research notes and pipeline
  `research_design` records include the checklist assessment, trial log,
  threshold pre-registration (`not_applicable` justified) and linked evidence.
- `governance/README.md`, `governance/validation-gates.md`,
  `governance/data-policy.md` references, `governance/strategy-universe.md`,
  `research/README.md`, `AGENTS.md`, `README.md` and the docs navigation link
  the checklist and state its quantitative-only scope.
- No broker, execution, data-download, database or integration code changed
  behavior. Safety, paper-first, limit-only, dollar caps, journal/reconciliation
  and stage gates remain unchanged.

## Related

- [Quantitative Researcher Checklist](../../governance/quant-researcher-checklist.md)
- [Validation gates](../../governance/validation-gates.md)
- [Data policy](../../governance/data-policy.md)
- [Strategy universe](../../governance/strategy-universe.md)
- [Decision 0012: data-usage assignments](0012-data-usage-assignments.md)
