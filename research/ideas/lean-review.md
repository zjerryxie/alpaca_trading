# Idea: QuantConnect LEAN — Feasibility Review

Status: **review / staging — not adopted, not implemented**
Created: 2026-12-28
Reviewed: github.com/quantconnect/lean + QuantConnect docs (Alpaca brokerage, Lean CLI)
Question: can we leverage LEAN for our trading?

> This is an assessment only. No code, dependency or runner change was made.
> Decision: keep the current Alpaca Python stack; optional isolated spike
> later if the factor workflow grows.

---

## What LEAN is

- **Open-source (Apache-2.0)** event-driven trading engine by QuantConnect —
  C#/.NET core with a **Python algorithm API** (via Python.NET); ~23.2k stars,
  actively maintained (2026).
- Covers the whole workflow: data feeds → indicators → alpha/portfolio/risk/
  execution framework (`Algorithm.Framework`) → backtest → optimization →
  **live trading** through `lean live` (Docker) or QuantConnect cloud.
- **Alpaca is a first-class supported brokerage** (cloud and local Lean CLI;
  paper + live environments; US equities, equity options, index options,
  crypto). Supported Alpaca order types: market, limit, stop-market,
  stop-limit, trailing stop, MOO/MOC, bracket, OCO, OTO; split handling; order
  updates. (OCO on Alpaca = take-profit + stop-loss pair — same limitation
  noted in `two-tier-trailing-stop.md`.)
- Provides what we would otherwise build: realistic fee/slippage/fill models,
  corporate actions, indicator library, universe selection, walk-forward /
  optimization tooling, HTML reports.

## Feasibility — technically yes

| Check | Result |
|---|---|
| Alpaca integration | Yes — official (`Lean.Brokerages.Alpaca`), paper + live |
| Local run | Yes — Docker 29.7.1 already installed on the Mac |
| Python strategies | Yes — runs inside C# engine via Python.NET |
| License | Yes — engine Apache-2.0 |
| **Lean CLI** | Caution — docs require a **paid QuantConnect organization tier** (`pip install lean`, `lean login`); local backtest/live commands gate on it. Raw engine can be run from source / Docker image manually without the CLI, but with more setup |
| Data | Caution — LEAN needs its own data format (zipped CSV / custom). Existing Alpaca IEX Parquet cache would need conversion, or buy QC/Polygon/Databento data. Free IEX history is already thin (XLK starts 2020-07-27) |

## Where it conflicts with this repository

1. **Safety invariants live in `AlpacaBroker`.** `AGENTS.md` hard rules — paper
   gate, limit-only (no market path), per-order/position dollar caps failing
   closed, `client_order_id` idempotency, JSONL journal + reconciliation — are
   enforced inside our adapter. LEAN's live path routes orders itself (Alpaca
   brokerage model) and its API defaults to market orders (`set_holdings`
   submits market orders). Using LEAN live would bypass our safety adapter
   unless wrapped or the invariants are re-implemented inside LEAN's
   `RiskManagementModel` / a custom brokerage plug-in.
2. **Strategy contract mismatch.** Our `BaseStrategy.generate_signals()` /
   `PortfolioStrategy.target_weights()` pandas interface is not LEAN's
   `QCAlgorithm` / `Slice` API. Every existing strategy and the three-stage
   workflow (`strategy1-research/validate/evidence`) would need porting or an
   adapter layer.
3. **Governance / evidence.** Our gates tie to our reports
   (`reports/backtest/`, `reports/paper_trading/`), decision records and the
   pipeline registry. LEAN emits its own result JSON/HTML; mapping into
   `governance/` and the planned MySQL schema is custom work.
4. **Two runtimes.** A C# engine plus Docker layer for a repo that is otherwise
   small and pure-Python; debugging Python inside Docker is slower; upgrades
   become a maintenance dependency.
5. **Data parity.** Our backtests run on Alpaca IEX bars; LEAN backtests on
   LEAN-format data (QC/Polygon). A backtest-vs-paper parity gap would be
   introduced unless the same feed is fed into LEAN.

## What LEAN is genuinely good for

- The **factor / IC workflow** documented in `quant-workflow.md`: universe
  selection with PIT data, Alpha model insights, portfolio construction + risk
  models, standard walk-forward/optimization — exactly what LEAN's framework is
  built around, and a lot of engineering we would otherwise hand-roll.
- **Backtest-vs-paper parity** — same algorithm code deployed to paper/live,
  aligned with the Gate 3 >90% parity requirement.
- Heavy simulation: intraday/multi-asset, options, futures concerns.

## Verdict

**Feasible, but not recommended to adopt as the core execution engine right
now.** For the current scale (personal, ~32-ETF daily-bar long-only, pure
Alpaca Python, strict adapter invariants and governance gates) LEAN adds a
heavy runtime, a paid CLI tier, a data-format migration and a direct conflict
with the limit-only/caps/journal rules — to replace an engine already built and
validated.

Recommended posture:

1. **Keep the current Alpaca stack as the system of record** — execution
   safety stays in `AlpacaBroker`; governance and the MySQL workflow stay ours.
2. **Optional isolated spike later:** run LEAN in a separate sandbox
   directory/container (not wired into `paper_trading/`) to use its
   Alpha/portfolio framework for the factor workflow, cross-checking IC and
   walk-forward results against our own `backtest/` engine. Prefer local
   Docker/source build; avoid the paid CLI dependency unless acceptable.
3. **Revisit full adoption** only if the workflow grows to multi-asset/intraday
   or many strategies — at that point porting the safety invariants into a
   LEAN plug-in becomes worth the cost.

## References (external)

- https://github.com/quantconnect/lean
- https://www.quantconnect.com/docs/v2/lean-cli/key-concepts/getting-started
- https://www.quantconnect.com/docs/v2/cloud-platform/live-trading/brokerages/alpaca
- https://www.quantconnect.com/docs/v2/lean-cli/live-trading/brokerages
- Lean Alpaca integration repo: https://github.com/QuantConnect/Lean.Brokerages.Alpaca

## Source files (current repo, for comparison)

- `AGENTS.md` — hard rules (paper first, no market orders, no IBKR code)
- `paper_trading/execution/broker.py`, `paper_trading/execution/journal.py`
- `core/contracts.py` — strategy contracts
- `governance/validation-gates.md`, `governance/pipelines/registry.json`
- `research/ideas/quant-workflow.md` — factor/IC workflow + MySQL schema
- `research/ideas/two-tier-trailing-stop.md` — stop-loss blueprint
