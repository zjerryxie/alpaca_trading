# Research Block (Block 3 — Staging, Not Running)

This directory is the staging area for **ideas**, not an operational process.
Nothing here is scheduled, wired into the paper-trading runner, or part of the
backtest evidence path until it is promoted through the gates below.

## What belongs here

- `ideas/` — strategy hypotheses, data-source proposals, execution architecture
  notes and feasibility studies, including the 2026-12-25 streaming/VectorBT
  proposal, the QuantConnect LEAN review, the TradingAgents LLM-research review
  (`ideas/tradingagents-review.md` — research-only, not adopted) and the
  tranched / delta-hedged trailing-stop and volatility-premium proposal
  (`ideas/tranched-trailing-stop-call-option.md`); its Delta-stop MOC prototype
  lives in `strategies/delta_stop_moc.py` with the binary/Delta diagnostic
  comparison in `strategies/compare_delta_stops.py` (exploratory, not
  paper/live).
  The single-asset SPY mean-reversion pilot is
  [`ideas/mean-reversion-single-asset.md`](ideas/mean-reversion-single-asset.md);
  the `mean_reversion` family and `spy_mean_reversion` pipeline are registered
  at research stage, with Gate 1 not evaluated and no backtest evidence yet.
  The TECL/TQQQ Session VWAP + VWMA/EXPMA/KDJ breakdown exit-alert monitor is
  [`ideas/vwma-volume-breakdown.md`](ideas/vwma-volume-breakdown.md); the
  `vwma_volume_breakdown` family #3 and pipeline are registered at research
  stage, read-only, with Gate 1 not evaluated. It uses Session VWAP,
  EXPMA(5/10) and KDJ(9,3,3) for early warnings and oversold suppression, then
  VWMA(5/10/20), downward gap and time-of-day-normalized volume conviction to
  confirm a Tier 2 alert; no entry rule is defined and no orders are placed.
- `strategies/` — experimental strategy prototypes kept for review
  (`adaptive_trading`, `hybrid_sma_rsi`, `mtf_rsi_pullback`). Their CLIs are
  exploratory only and must not be treated as production runners. The
  standalone TECL/TQQQ two-tranche adjustable-stop prototype is
  `strategies/two_tranche_adjustable_stop.py` (see
  [`docs/profiles/two-tranche-adjustable-stop-2026-12-31.md`](../docs/profiles/two-tranche-adjustable-stop-2026-12-31.md)).
  The read-only TECL/TQQQ Session VWAP + VWMA/EXPMA/KDJ overlay is
  `strategies/vwma_volume_breakdown.py` with CLI `vwma_monitor.py` (see
  [`docs/profiles/vwma-volume-breakdown-2027-01-01.md`](../docs/profiles/vwma-volume-breakdown-2027-01-01.md)).
  Strategy #1 remains unchanged; the overlay never places orders.
- `TradingAgents/` — local upstream checkout (v1.0.4, gitignored) for the
  isolated LLM research probe reviewed in `ideas/tradingagents-review.md`.
  Research-only; not a dependency, runner, broker or execution path. See the
  review's “Local test checkout” section for build/run commands.
- New data and scope proposals that are not yet justified or tested belong in
  `ideas/` until promoted.

Shared investment universes (including `ETF_universe.json`) live in
`core/universes/` and are used by all three blocks. Research proposes changes
there, not in a research-local copy.

## Researcher role focus

All research follows the [strategy universe](../governance/strategy-universe.md),
[data policy](../governance/data-policy.md) and
[validation gates](../governance/validation-gates.md).

**Quantitative researcher / strategist** work additionally follows the
[Quantitative Researcher Checklist](../governance/quant-researcher-checklist.md):
factor/signal identification and data hygiene, single-factor IC/ICIR/decay,
factor selection and matrix construction, portfolio simulation/costs/OOS, and
performance attribution/MCTR/implementation shortfall. That checklist applies
only to quantitative research — **not macro/discretionary or other
researchers** — and its starting references do not replace formal promotion
thresholds. Macro/event-driven research has its own focus but still follows the
shared strategy universe, data policy, assignments and stage gates.

## Promotion path

Stage gates and metrics are defined in `governance/validation-gates.md`.

1. **Idea / research** — define the question, security-selection rule, model,
   data/cost assumptions, data-policy assignment record and IS-only diagnostics.
   Quantitative researcher work also records the
   [Quantitative Researcher Checklist](../governance/quant-researcher-checklist.md)
   assessment with pre-registered thresholds. No scheduled process/order path.
   The registered allocation policy/tolerance band and approved risk budget are
   inherited (defaults unless overridden: 70% stock / 10% bond / 20% cash, ±5pp
   band, `ETF_universe` scope); Gate 1 requires a documented design/calibration
   protocol and reserved, untouched OOS window (not final calibrated parameters).
2. **Backtest block** — after Gate 1, calibrate parameters on IS only and log
   every trial; freeze the full design, then measure on untouched OOS without a
   tuning loop. Gate 2 requires OOS metrics, benchmark/slippage and risk-limit
   assessment, breach/alert records, and a report.
3. **Paper block** — only after the evidence gate passes, wire the strategy
   into `paper_trading/` with limit-only orders, dollar caps, idempotency,
   journaling, reconciliation and report output. Gate 3 requires the paper
   duration/sample, metrics, >90% parity vs backtest and reconciliation before
   any live request.

## Non-negotiable boundaries

- Research never bypasses `paper_trading/execution/` to talk to Alpaca.
- Research never uses market orders or live credentials.
- Research results are exploratory, not a track record.
- Do not tune parameters on out-of-sample data.
- Keep client data, account identifiers and secrets out of this repository.
