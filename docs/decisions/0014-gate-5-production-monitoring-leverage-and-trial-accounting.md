# 0014 Gate 5 production monitoring, leverage stress and trial accounting

Status: accepted  
Date: 2027-01-01  
Source files: `governance/validation-gates.md`, `governance/pipelines.md`,
`governance/pipeline_registry.py`, `governance/pipelines/registry.json`,
`governance/README.md`, `governance/data-policy.md`, `governance/data/policy.json`

## Decision

Add four governance refinements to the repository's promotion policy without
changing broker, execution, data-ingestion or MySQL behavior:

1. **Stage 5 / Gate 5 — Live Production Monitoring.** Add a fifth pipeline
   stage `live_production` after `live` small-capital incubation. The strict
   stage order becomes
   `research → backtest → paper → live → live_production`. Gate 4 still decides
   scale or revert, but scaling enters monitored live production. Gate 5 is a
   continuing production-monitoring gate covering rolling live-vs-backtest/paper
   parity, slippage drift, MDD/VaR/exposure breaches, alpha-decay triggers,
   data/operations incidents, order rejects/partial fills and journal
   reconciliation.
2. **Leveraged/high-volatility instrument requirements.** Pipelines record an
   `instrument_risk_profile`. Leveraged/inverse products must pre-register and
   report at least the `2020_covid_crash` and `2022_bear` stress scenarios,
   overnight gap/stop-slippage assumptions, ex-distribution gap handling
   (including capital-gains distributions), and volatility-decay, expense-ratio
   and financing/margin costs. Gate 1 requires documented assumptions; Gate 2+
   requires an assessed profile and modeled decay/financing costs.
3. **Multiple-testing / trial accounting.** Pipelines record
   `research_design.trial_accounting` with pre-registered and actual trial
   counts, adjustment method, adjusted significance and notes. Gate 2 reports
   and decision records must disclose both counts and any multiple-testing
   adjustment (for example Deflated Sharpe, Bonferroni/Benjamini–Hochberg or an
   explicit trial-count sensitivity); `not_applicable` requires a recorded
   reason. Legacy records are labeled `not_disclosed_legacy`.
4. **Clarify Stage 3/4/5 purpose.** Paper trading and live small-capital
   incubation are primarily execution, safety and operational tests, not
   statistical proof of alpha. Statistical edge is a Gate 2 finding and is
   monitored continuously in Gate 5.

Gate 4/5 require a configured `live_monitoring` record: review cadence, parity
metric, slippage-drift threshold, drawdown/VaR breach limits, alpha-decay
trigger, data/operations incident trigger, demotion path
(`scale_down` → `gate4_incubation` → `gate3_paper`) and a kill switch
(`mode`, `owner`, `procedure`, `auto_rebalance: false`). Automated rebalancing
or liquidation is not permitted unless separately approved; no market orders
are allowed.

## Registry schema

`governance/pipelines/registry.json` moves from schema version 3 to **version
4**. `governance/pipeline_registry.py` validation now:

- requires five top-level stages (`research`, `backtest`, `paper`, `live`,
  `live_production`) and stage ordering through Gate 5;
- adds required top-level `instrument_risk_profile` and `live_monitoring`
  objects and `research_design.trial_accounting`;
- rejects leveraged profiles missing `2020_covid_crash`/`2022_bear`, leveraged
  gate passes without an assessed profile or modeled decay/financing costs;
- rejects Gate 2+ passes and formal OOS without trial-count disclosure and a
  multiple-testing adjustment method;
- rejects Gate 4/5 passes without configured live monitoring/kill switch and
  rejects any kill switch with `auto_rebalance: true`;
- requires `completed` lifecycle pipelines to be at `live_production` with a
  passed Gate 5;
- retains legacy exemptions for existing pre-schema decisions and risk
  assessments.

Existing pipeline records gain `live_production` (`not_started`, Gate 5 not
evaluated), a pending `instrument_risk_profile` (with `strategy_1` marked as
3x leveraged via TECL), legacy/not-set `trial_accounting`, and
`not_configured` `live_monitoring`. No pipeline has passed Gate 4 or Gate 5.

## Data assignment

Live production data (`live_production` assignment) now supports both Gate 4
small-capital incubation and Gate 5 continuing production monitoring. The
assignment still does not feed Gate 2 evidence and remains non-repeatable for
backtest/OOS promotion. Gate 5 uses forward live data only.

## Consequences

- Gate 4 no longer implies unmonitored production scale; scaling requires
  configured monitoring and a kill switch, and Gate 5 reviews can continue,
  scale down or demote.
- Leveraged ETF strategies such as TECL/TQQQ must include crash stress, gap/
  stop slippage, distribution gaps and decay/financing costs before new
  promotion.
- Best-of-many backtest results are not Gate 2 evidence without trial-count
  disclosure and an adjustment method.
- No broker, order, execution, data-download, MySQL or integration code changed
  behavior. Paper-first default, explicit live phrase, limit-orders-only,
  fail-closed caps, idempotency, journaling and reconciliation remain
  unchanged.

## Related

- [Validation gates](../../governance/validation-gates.md)
- [Pipeline registry policy](../../governance/pipelines.md)
- [Central pipeline registry](../../governance/pipelines/registry.json)
- [Data policy](../../governance/data-policy.md)
- [Data policy catalogue](../../governance/data/policy.json)
- [Decision 0012: data-usage assignments](0012-data-usage-assignments.md)
- [Decision 0013: quantitative researcher checklist](0013-quant-researcher-checklist.md)
