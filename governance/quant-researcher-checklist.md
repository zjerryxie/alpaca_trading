# Quantitative Researcher Checklist

Status: canonical  
Last reviewed: 2026-12-29  
Source files: `governance/validation-gates.md`, `governance/data-policy.md`,
`governance/strategy-universe.md`, `governance/strategies/strategy_universe.json`,
`governance/data/policy.json`  
Applies to: **quantitative researcher / strategist work only** — cross-sectional
(multi-asset panel) and time-series (single-ETF) quantitative signal and factor
research.

## Role scope and boundaries

This checklist is the Quantitative Researcher's (Strategist's) focus. It covers
the path from raw factor/signal engineering and IC testing through factor
selection, factor-matrix construction, net portfolio simulation and return
attribution.

- It applies to **quantitative research** on registered quantitative strategy
  families; the current catalogue registers `#1 two_tranche_adjustable_stop`,
  `#2 mean_reversion` and `#3 vwma_volume_breakdown`.
- It is **not** the macro/discretionary researcher checklist. Macro/event-driven
  and other non-quantitative research roles have their own research focus (for
  example point-in-time macro releases, revisions/vintages, policy
  interpretation and event narratives). They still follow governance, strategy
  universe, data policy and validation gates, but this checklist is not imposed
  on them as a quant-factor checklist.
- LLM/agent output is research input only — never a factor oracle, automatic
  signal, registered strategy family or Gate 2 evidence.
- Research is staging only: no orders, broker calls, live credentials or
  scheduled runners. Unregistered or `research_only` families remain research
  hypotheses until a long/short, intraday or multi-leg execution design is
  separately approved.
- All checklist metrics are **starting references and evidence prompts, not
  automatic pass/fail gates**. Each pipeline must pre-register its objective,
  thresholds and applicability in its research note/design before analysis.
  Never loosen or choose thresholds after viewing validation or out-of-sample
  results. Formal promotion thresholds remain in
  [Validation gates](validation-gates.md).
- Follow the [Data policy](data-policy.md) and its usage assignments:
  `calibration_fit` for fitting/IS diagnostics, `validation_selection` for one
  pre-registered selection pass per design, and `out_of_sample_final` for one
  frozen Gate 2 evaluation. Do not tune on validation or out-of-sample data.
- Document **not applicable** items with a reason. Cross-sectional IC, decile
  monotonicity, PCA/eigenfactor and sector/size neutralization require enough
  independent cross-sectional breadth. The current 32-ETF `ETF_universe` is
  thin and highly correlated; single-ETF/time-series research uses time-series
  predictive diagnostics instead of pretending a one-asset series is a broad
  cross-section. Do not fabricate or force metrics that the design cannot
  support.
- Use the current Alpaca paper stack for execution realism. Do not introduce
  IBKR execution, market orders, live credentials or client claims; the
  implementation-shortfall audit uses Alpaca paper fills/journal/reconciliation
  and backtest-vs-paper parity.

## Stage 1 — Factor identification and data hygiene

Before computing correlations or backtests, verify that the raw factor/signal
matrix is mathematically clean, reproducible and free of look-ahead bias:

- **Economic / structural rationale.** Document why the factor/signal should
  predict returns (risk premium, behavioral underreaction, supply-chain
  bottleneck, trend persistence, volatility/compounding mechanics, etc.). This
  guards against blind data mining.
- **Point-in-time (PIT) alignment.** Confirm every feature \(f_{i,t}\) uses only
  information publicly available strictly before the return window
  \(r_{i,t+1}\). Account for earnings/announcement lags, restatements, delisted
  tickers and bar availability. State honestly if the data source is not PIT or
  survivorship-free (free Alpaca IEX history is not).
- **Outlier winsorization.** Clip extreme values (for example 1st/99th
  percentiles or ±3σ) with a documented, pre-registered method so a single spike
  does not dominate linear correlations. For thin ETF panels check that the
  clip is not simply deleting the strategy's intended tail signal.
- **Standardization and neutralization.** For cross-sectional work, convert raw
  signals into cross-sectional Z-scores
  \(z_{i,t} = (f_{i,t} - \mu_t) / \sigma_t\); demean by sector/industry or market
  cap only when the data supports it and when pure stock-selection alpha (rather
  than intentional sector/thematic exposure) is the goal. For time-series
  single-ETF work, use rolling/documented scaling with no look-ahead. Record any
  neutralization choice; do not accidentally neutralize an intended thematic
  ETF exposure.
- **Data provenance and splits.** Record source manifest, cleaning/normalization
  logs, split manifest and assignment IDs (`calibration_fit`,
  `validation_selection`, `out_of_sample_final`) before analysis. Keep calibration,
  validation and OOS disjoint and respect embargo/purge rules.

## Stage 2 — Single-factor efficacy (IC, ICIR and decay)

Evaluate each candidate factor/signal individually on the **calibration** period
first; use validation only for the single pre-registered selection pass. The
values below are illustrative starting references to pre-register or justify,
not universal hard gates:

| Checklist item | Formula / method | Starting benchmark / pass reference | Notes before use |
|---|---|---|---|
| Mean Rank IC | \(\overline{\text{IC}} = \frac{1}{T}\sum_t \text{SpearmanCorr}(f_t, r_{t+1})\) | Cross-sectional: > 0.02–0.03; time-series: > 0.03–0.05 | Define return horizon, frequency and cross-section; IC is noisy in thin ETF panels |
| IC Information Ratio (ICIR) | \(\text{ICIR} = \overline{\text{IC}} / \sigma(\text{IC}_t)\) | > 0.50 per-period; annualized ICIR > 1.5–2.0 for daily signals | State whether ICIR is per-period or annualized and record the annualization convention |
| IC Win Rate | \(\text{Count}(\text{IC}_t > 0) / T\) | > 53%–55% of periods positive | Report alongside IC magnitude and confidence interval |
| Statistical significance (t-stat) | \(t = \overline{\text{IC}} / (\sigma(\text{IC}_t)/\sqrt{T})\), Newey–West adjusted | \|t\| > 2.0; ideally > 3.0 to clear multiple-testing concerns | Record lags, effective sample size, number of trials tested and pre-registered multiple-testing control |
| IC decay profile | Compute IC across lags t+1, t+5, t+10, t+20 (or horizon-appropriate lags) | Half-life matches intended holding/rebalance frequency | For single-ETF signals use time-series predictive correlation, not cross-sectional Spearman |
| Signal autocorrelation / turnover | \(\text{Corr}(f_t, f_{t-1})\) (and higher-lag/turnover checks) | High enough (> 0.7–0.9 for swing models) that costs do not consume alpha | Lower autocorrelation can be acceptable if net-of-cost edge survives; evaluate with Stage 4 costs |

Record every trial (parameters, data slice, code/config version, metrics, report
path) in the calibration log. Do not use validation or OOS data to guide
individual-factor tuning.

## Stage 3 — Factor selection, filtration and factor-matrix construction

Once individual factors pass their pre-registered Stage 2 review, combine
survivors into a clean factor matrix (assets × factors) for the relevant
framework:

- **Pairwise collinearity check.** Compute the correlation matrix across
  candidate factors. Pre-register the redundancy rule (for example drop/merge
  pairs with absolute correlation > 0.60–0.70). Record what was dropped/merged
  and why; do not double-count redundant signals.
- **Orthogonalization / PCA.** Where economically and statistically appropriate,
  apply Gram–Schmidt orthogonalization or PCA to isolate independent drivers and
  inspect how many eigenfactors explain 80%–90% of cross-sectional variance.
  Record whether PCA/orthogonalization preserves interpretability; it is not
  mandatory when the factor set is small or already economically distinct, and
  it requires sufficient panel breadth.
- **Monotonicity / quantile sort test.** On a genuine cross-section, sort into
  5 or 10 quantiles by factor score each period and verify realized returns
  progress monotonically from Q1 to Q10, not solely from one extreme tail. For
  single-ETF/time-series research, use an equivalent pre-registered
  state/quantile or signal-strength diagnostic and document why a cross-sectional
  quantile test is `not_applicable`.
- **Regime stability check.** Pre-register regime definitions and evaluate
  performance across bull, bear, high-volatility/VIX and rate-hike periods to
  detect catastrophic reversals (for example momentum crashes). Avoid
  cherry-picking windows after seeing results; label small-sample regime results
  as exploratory.
- **Composite alpha weighting.** Combine surviving factors using a pre-registered
  scheme — equal weights, ICIR weighting or regularized regression
  (Ridge/Lasso) on rolling windows. Fit only on calibration data; use validation
  for one selection pass, then freeze the composite design. Compare against a
  simple baseline to justify complexity and control overfitting.

## Stage 4 — Portfolio simulation, costs and net factor performance

Translate the composite factor matrix/signal into tradable weights and evaluate
real-world viability within this repository's limit-only, capped Alpaca paper
constraints:

- **Transaction cost and slippage modeling.** Deduct realistic bid-ask spreads
  (including wider spreads for leveraged/thematic ETFs and volatile regimes),
  commissions and market-impact assumptions where relevant. Report gross and net
  results and a slippage sensitivity sweep (`0/5/10/25 bps` as used by backtest
  evidence tooling where applicable).
- **Portfolio risk and return metrics.** Report Net Sharpe Ratio (starting
  reference > 1.0–1.5), Information Ratio, Maximum Drawdown, Calmar Ratio and
  Daily Turnover %. Formal Gate 2 thresholds remain in
  [Validation gates](validation-gates.md); do not confuse these starting
  references with the promotion gate. Include exposure, cash, warmup, beta and
  benchmark comparison so a mostly-cash or defensive result is not misread.
- **Out-of-sample freeze test.** After calibration and the single validation
  selection pass, freeze the full design (parameters, universe, model, costs,
  allocation) and run **one** evaluation on the untouched OOS partition
  (`out_of_sample_final`). As a diagnostic starting reference, OOS IC and IR
  should not collapse relative to validation (for example retaining ~70%–80%+);
  degradation is reported honestly, not hidden by re-tuning. OOS supports Gate 2
  only; any design change after viewing it contaminates OOS and requires a fresh
  untouched partition.
- **Risk-limit and paper-readiness checks.** Record the registered daily
  tail-risk measure (VaR or expected shortfall), drawdown metric(s), exposure
  and every breach/risk event per the pipeline registry. Paper execution comes
  only after Gate 2, uses new forward data and the same frozen rules, and must
  meet Gate 3 parity/reconciliation and risk review.

## Stage 5 — Performance attribution and factor contribution

Decompose simulated (and, only after approval, paper/live) returns so the source
of profits and losses is explicit:

- **Brinson / factor return decomposition.** Regress portfolio excess returns
  against documented benchmarks and style factors:
  \(R_p - R_f = \alpha + \sum_k \beta_k F_k + \epsilon\). Separate:
  - **market beta contribution** — return explained by SPY/QQQ or the
    allocation-matched benchmark direction;
  - **style and sector factor contribution** — return driven by size, value,
    momentum, volatility, sector/commodity/semiconductor exposure and similar
    documented factors;
  - **idiosyncratic alpha (\(\alpha\))** — remaining excess return from the
    proprietary signal. Report estimation window, factor definitions,
    standard errors and multicollinearity caveats; do not present regression
    residual as guaranteed skill.
- **Marginal contribution to risk (MCTR).** Verify that no single factor or
  holding — especially a 3× leveraged ETF such as TQQQ/TECL or a concentrated
  thematic ETF — accounts for an unintended majority of total portfolio
  variance/risk. Record concentration/exposure limits and any breach event.
- **Implementation shortfall audit.** Compare theoretical backtest fills with
  actual **Alpaca paper** fills/order journal/reconciliation and reports to
  measure slippage drag, missed/partial fills and decision-to-fill differences.
  This repository does not use IBKR execution or IBKR Gateway code; do not add
  IBKR connections or claim IBKR fills. Gate 3 requires execution parity > 90%
  against the parallel backtest over the same dates.
- **Live attribution.** Only after explicit live approval (Gate 4) and continuing Gate 5 monitoring, repeat the
  attribution and shortfall review with live fills and a small-capital
  incubation record; never describe results as a fund track record.

## Quant researcher deliverables and registry record

The quantitative researcher should produce or link the following in the
research note and pipeline `research_design` (without weakening existing gate
requirements):

1. **Hypothesis and economic rationale** for the factor/signal, plus the
   strategy-universe family mapping (`#number` and stable ID).
2. **Data-policy record:** source manifest, cleaning/normalization logs, split
   manifest and data-usage assignment IDs/stages. Confirm calibration,
   validation and out-of-sample separation and state PIT/survivorship
   limitations.
3. **Feature/signal definitions and PIT audit:** transformations, winsorization,
   standardization/neutralization, lag/timestamp rules and code/config version.
4. **Stage 2 metrics table:** mean IC, ICIR, win rate, t-stat, decay,
   autocorrelation/turnover and trial log. Mark `not_applicable` items with
   reasons rather than omitting silently.
5. **Stage 3 factor-selection record:** collinearity policy, orthogonalization/PCA
   decision, monotonicity/quantile test or time-series alternative, regime
   stability and composite weighting freeze.
6. **Stage 4 net simulation and risk record:** cost/slippage assumptions, net
   metrics, turnover, exposure, risk-limit events, validation selection record,
   full-design freeze record and single-use OOS consumption record.
7. **Stage 5 attribution:** factor/Brinson decomposition, MCTR/concentration
   check and Alpaca paper/backtest implementation-shortfall audit (or a planned
   audit before Gate 3).
8. **Pre-registered thresholds and decision:** objective, constraints,
   applicability, pass/fail/not_assessed outcomes and the explicit
   gate/decision reference. Checklist pass is not promotion; Gate 1/2/3/4 and
   the pipeline registry still control advancement.

## Related

- [Validation gates and metrics](validation-gates.md)
- [Data policy](data-policy.md)
- [Data policy catalogue](data/policy.json)
- [Strategy universe policy](strategy-universe.md)
- [Strategy universe catalogue](strategies/strategy_universe.json)
- [Pipeline registry policy](pipelines.md)
- [Research block README](../research/README.md)
- [Backtest and evidence](../docs/backtest-evidence.md)
- [Strategies](../docs/strategies.md)
- [AGENTS.md](../AGENTS.md)
