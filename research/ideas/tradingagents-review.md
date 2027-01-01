# Idea: TradingAgents — Feasibility Review

Status: **review / staging — not adopted, not implemented**
Created: 2026-12-28
Reviewed: github.com/TauricResearch/TradingAgents @ `d25ed95` (v1.0.4, 2026-12-23)
Question: is it useful for our trading, and can we leverage it?

> This is an assessment only. No code, dependency, configuration or runner change
> was made. Decision: **useful as an optional research copilot, not as a signal
> generator, backtester, or execution engine.** Keep it outside the operational
> paper/backtest path.

---

## What the repo is today

- **Apache-2.0**, maintained by Tauric Research. Current `main` is **v1.0.4**
  (released 2026-12-23), a **TypeScript / Node >= 22** CLI distributed as a
  single executable or npm package (`@tauric/tradingagents`). The cited 2024
  paper (arXiv:2412.20138) describes the earlier multi-agent LLM trading
  framework; v1 is a rewrite focused on **agentic finance research**, not a
  trading framework.
- Terminal-first research workbench (`tradingagents`) with:
  - a main planning/research agent that calls **data tools** and **compute
    tools** (arithmetic, statistics, technical indicators, risk, portfolio
    construction/optimization, valuation, screening);
  - four specialist sub-agents: **Equity Research**, **Macro Strategy**,
    **Quant Research**, **Risk Analysis**;
  - 16 built-in research **skills** (company snapshot/full analysis, earnings
    preview/review, filing review, DCF/relative valuation, scenario analysis,
    macro outlook, market brief, performance comparison, sector review,
    technical analysis, risk assessment, portfolio review, thesis review);
  - **numbered citations/sources** for figures, plan mode, resumable sessions,
    Markdown/PDF export, and headless one-shot use: `tradingagents -p "..."`
    with `--json` event streaming and `--limit` caps.
- **Models:** Tauric AI, OpenAI, Anthropic, Google, DeepSeek, OpenRouter,
  ChatGPT sign-in, or any OpenAI-compatible self-hosted server (vLLM, Ollama,
  LM Studio).
- **Data sources:** Tauric API first for most capabilities (statements, filings,
  news, profiles, ownership, corporate actions, technicals, macro series,
  instruments, cross-sections, markets); **Yahoo** fallback for quotes and daily
  price history; **Polymarket** for prediction-market odds. A Tauric API key is
  needed for most fundamentals/news/macro data.
- **Extensibility:** custom agents and skills are Markdown files (Agent Skills
  standard), read from `~/.tauric/tradingagents/` or `~/.agents/skills/`.
  Skills cannot run shell scripts; scripts under a skill are not executed.
  Config/credentials live in `~/.tauric/tradingagents/`; session sync to a
  Tauric account is off until explicitly enabled.
- **What is not in the repo:** no brokerage/order-execution adapter, no
  deterministic backtest engine, no Alpaca integration, no portfolio
  accounting/reconciliation. It is an LLM research analyst, not a trading
  system.

## Fit with our repository

| Check | Result |
|---|---|
| License | Yes — Apache-2.0 (code); data/API terms are separate |
| Runtime fit | Caution — Node >= 22/TypeScript CLI, not a Python library; new stack for a Python repo |
| Broker/execution | None — no order placement; good for safety, but cannot be the execution path |
| Backtest/evidence | None — no point-in-time backtest, no walk-forward, no OOS/venue parity; LLM answers are not Gate 1/2 evidence |
| Data parity | Caution — Yahoo/Tauric vs our Alpaca IEX Parquet cache; price basis, adjustment and coverage differ |
| Reproducibility | Caution — nondeterministic model answers; citations help review, but not a frozen deterministic strategy |
| Universe fit | Mixed — strong on single-company fundamentals/filings; our scope is ~32 US ETFs, many without company statements |
| Extensibility | Yes — Markdown skills/agents and headless JSON events fit research staging workflows |
| Secrets/privacy | Caution — prompts and fetched data go to the chosen model provider; session sync is optional off, but must stay off for sensitive data |

## Where it conflicts with our rules

1. **LLM output is not evidence.** Our governance gates require a reproducible
   design, IS-only calibration, untouched OOS, realistic costs and a paper
   record. A TradingAgents answer — even with citations — is an unstructured
   research opinion, not a backtest or a frozen rule. It must never choose
   parameters on OOS data or become an automatic order signal.
2. **No execution or risk controls.** It has no `AlpacaBroker`, paper gate,
   limit-only order path, dollar caps, `client_order_id` idempotency, journal or
   reconciliation. Wiring it into `paper_trading/` would either bypass those
   invariants or require rebuilding them around an LLM — both wrong for now.
3. **Data and parity gap.** Our backtests/paper runs use Alpaca IEX bars and
   our own caches; Yahoo/Tauric data would introduce a second price/ fundamentals
   basis. Mixing them in evaluation would break parity and comparability.
4. **Most built-in depth targets single stocks.** Equity/filing/DCF skills are
   only marginally relevant to broad ETFs; `risk-assessment` itself notes an
   ETF has no balance sheet. ETF work would lean on macro, technical,
   performance-comparison, portfolio-review and risk skills.
5. **External dependency and privacy.** Most capabilities need a Tauric API key
   and a paid/allowance-limited data account, plus an LLM provider. Account
   data, `.env` secrets, local journals and MySQL credentials must never be
   sent to it. Session sync should stay off unless deliberately accepted.

## What it is genuinely good for

- **Research copilot / second opinion** outside the trading path:
  - challenge a thesis (`thesis-review`, `scenario-analysis`);
  - portfolio risk/diversification review of current paper holdings
    (`portfolio-review`, `risk-assessment`) using our weights;
  - ETF/market context and comparison (`macro-outlook`, `market-brief`,
    `performance-comparison`, `technical-analysis`);
  - turn a research question into a structured, sourced Markdown note for
    `research/ideas/` or `docs/profiles/`.
- **Headless capture:** `tradingagents -p "..." --json` emits structured events
  and final sources; `-p` prints answer + Sources, which can be saved as a
  research artifact with model/version/date attribution.
- **Custom research skills:** we can add Markdown skills (e.g. “review this idea
  against our governance gates”, “critique this ETF allocation with our risk
  budget”) under `~/.agents/skills/` without adding code or broker access.
- **Local compute over fetched data:** its compute tools calculate risk,
  indicators and portfolio weights over cited data references, which is better
  than trusting free-form LLM arithmetic — though still separate from our
  deterministic `backtest/` engine.

## Can we leverage it?

**Yes — selectively, as a research assistant; no for automated trading.**

Recommended posture:

1. **Do not add it to project dependencies or operational runners.** Keep the
   Alpaca Python stack, `AlpacaBroker`, governance gates and MySQL/web mirror
   untouched. No TradingAgents calls from `paper_trading/`, `backtest/`, or
   `integrations/` controllers.
2. **Optional isolated pilot (manual/agent-side):** install the standalone CLI
   (or run with an isolated config home via `TRADINGAGENTS_HOME`), connect a
   model provider, and run a handful of non-sensitive ETF/research questions on
   our universe and paper holdings. Compare its sourced output against our own
   metrics; save useful Markdown outputs as research notes with clear
   “LLM-generated, exploratory” labels. Keep Tauric/data sync off by default.
3. **If the pilot is useful:** add a few custom research-only skills under
   `~/.agents/skills/` (or `~/.tauric/tradingagents/skills/`) tailored to:
   our ETF universe / risk-budget review, governance gate checklist and
   “challenge this backtest/paper result” prompts. Do not add shell execution
   or credentials; do not let it write `core/strategy_1_config.py`, registry
   decisions or orders.
4. **Never use its output as:** an automatic signal, a parameter-tuning oracle,
   Gate 2 evidence, or a substitute for order journal/reconciliation. Any idea
   it surfaces must enter the normal research → backtest → paper gate with our
   own data and reproducible implementation.
5. **Revisit deeper integration** only if a measured pilot shows recurring
   value (for example, recurring ETF macro/thesis review) — and even then keep
   it an external research tool, not part of execution.

## Local test checkout (2026-12-28)

Upstream was cloned for an isolated research test at `research/TradingAgents/`
(shallow clone of `d25ed95` / v1.0.4; ignored by this repo's `.gitignore` so the
third-party checkout is not vendored):

```bash
cd research/TradingAgents
npm ci --ignore-scripts
npm run build
node dist/cli/main.js --version   # 1.0.4
node dist/cli/main.js --help
node dist/cli/main.js             # interactive session (configure provider/model on first run)
node dist/cli/main.js -p "Review the risks in a 70/10/20 ETF portfolio" --json
```

This is a **standalone research probe only**: no project dependency, no
broker/MySQL integration and no operational wiring. The CLI stores its config
and keys outside the repo by default (`~/.tauric/tradingagents/`); use
`TRADINGAGENTS_HOME="$PWD/.tauric"` if you want an isolated config directory.
Never point it at this repo's `.env` or account data; session sync stays off
unless deliberately enabled. Rebuild after an upstream update with
`git pull && npm ci --ignore-scripts && npm run build`.

## Verdict

**Useful as a research analyst/copilot for idea generation, macro/ETF context,
portfolio-risk critique and thesis stress-testing. Not useful as our trading
engine, signal generator, backtester or execution layer, and not evidence under
our governance standard.** The safest leverage is an isolated, optional,
manually-run research workflow whose sourced notes are treated as exploratory
input — never orders, never OOS tuning, never a replacement for our Python
backtest/paper stack.

## References (external)

- https://github.com/TauricResearch/TradingAgents
- TradingAgents v1 docs: `docs/usage.md`, `docs/models.md`, `docs/configuration.md`, `docs/install.md`
- Paper cited by repo: https://arxiv.org/abs/2412.20138
- License: Apache-2.0 (`LICENSE`)
- Data/provider routing: `src/data/routes.ts` (Tauric, Yahoo, Polymarket)

## Source files (current repo, for comparison)

- `AGENTS.md` — paper-first, no market orders, caps, no broker/strategy mixing
- `governance/validation-gates.md`, `governance/pipelines/registry.json` — evidence standard and stages
- `core/contracts.py` — strategy contracts; `core/universes/ETF_universe.json` — 32-ETF scope
- `backtest/`, `paper_trading/` — deterministic backtest/paper engines our research must feed
- `docs/integrations.md`, `integrations/` — reporting mirror (must not become an order path)
- `research/ideas/lean-review.md` — comparable external-engine review
- `research/ideas/quant-workflow.md` — factor/IC and MySQL workflow context
