# Data Policy

Status: canonical  
Last reviewed: 2027-01-01  
Source files: `governance/data/policy.json`, `governance/data_policy.py`, `core/data.py`, `backtest/evidence.py`, `integrations/`  
Applies to: `research/`, `backtest/`, `paper_trading/`, `integrations/` and any future data store

## Purpose

This policy defines the required lifecycle for every dataset used by research,
backtest, paper trading or reporting, plus the **data-usage assignment** that
binds each partition to its allowed stage, reuse rule and gate role:

```text
Data collection (data source)
  → Data cleaning
  → Data normalization
  → Data split
      ├── Calibration data
      ├── Validation data
      └── Out-of-sample data
  → Data-usage assignment (partition → stage / purpose / reuse / gate)
  → Data backup
  → Data storage (MySQL, local Parquet cache, ...)
```

The canonical machine-readable policy is `governance/data/policy.json`; validate
and inspect it with:

```bash
python -m governance.data_policy validate
python -m governance.data_policy list
python -m governance.data_policy assignments
python -m governance.data_policy show collection
python -m governance.data_policy show out_of_sample
python -m governance.data_policy show out_of_sample_final
```

Compliance is required for new formal research/backtest/paper work. This policy
is about data provenance and evidence integrity; it does not change broker
safety, limit-only orders, caps, risk budgets or stage gates.

## 1. Data collection (data source)

Record **what** was fetched, **from where**, **when**, and under **which
entitlement** before any transformation.

- Approved sources: **Alpaca IEX** is the default root feed
  (`core/data.py`: `DataFeed.IEX`, `Adjustment.SPLIT`, default `1Day`, 16-minute
  end holdback). **Alpaca SIP / delayed SIP** is used only where entitlement is
  confirmed (the isolated MTF profile). External macro/event sources and any
  other vendor require explicit approval and recorded release timestamps/vintage
  handling.
- Record provider, feed, adjustment, timeframe, symbols, requested start/end in
  UTC, `retrieved_at` UTC, row counts and source client/API version in a
  **dataset manifest**.
- Respect availability: never use a still-forming bar or information before its
  public release time. Bar timestamps are bar-start times; the 4H profile drops
  the forming bar.
- Record point-in-time/survivorship status honestly. Free IEX/Yahoo history is
  not PIT survivorship-free and must not be described as such.
- Keep raw fetched data as an **immutable snapshot**; transformations create
  new derived artifacts. Credentials and account identifiers never enter data or
  manifests.

## 2. Data cleaning

Make invalid records visible and deterministic; cleaning must be re-runnable
from the raw snapshot.

- Validate schema, timestamp ordering, duplicate timestamps, OHLCV ranges,
  volume sanity, missing bars and timezone consistency.
- Drop forming/incomplete bars explicitly. Do not silently forward-fill,
  backfill or interpolate prices without a recorded rule and justification.
- Use only the declared corporate-action adjustment method; do not mix adjusted
  and unadjusted series in one evaluation.
- Record row counts before/after and every rejected, deduplicated or repaired
  record in a **cleaning log**.
- Do not silently delete symbols or dates; document missingness and any
  liquidity/survivorship screen before splitting.

## 3. Data normalization

Produce one deterministic, documented representation shared by every block.

- UTC timestamps, ascending sorted order, uppercase symbols, de-duplicated
  indexes; never mix local timezones across blocks.
- Standardize column names, data types, units and bar-start timestamp semantics;
  keep feed, adjustment and timeframe metadata attached.
- Version the normalized schema and record it in the manifest.
- Use the shared security universe in `core/universes/` for symbol scope; no
  block-local symbol sets.
- Keep derived features separate from normalized raw bars and compute them only
  from information available at each decision timestamp.

## 4. Data split: calibration, validation, out-of-sample

Create the split **before** fitting or analysis, record a **split manifest**
(exact UTC start/end dates, row counts, ratios, hash/row-count, embargo/purge
rules), and reserve the out-of-sample set before looking at it.

| Partition | Aliases | Purpose | Allowed | Prohibited |
|---|---|---|---|---|
| **Calibration** | `training`, `in_sample`, `IS` | Fit model parameters and IS diagnostics | Pre-registered parameter trials/fitting; indicator warmup within protocol | Final OOS claims; tuning after seeing validation/OOS; presenting calibration metrics as Gate 2 evidence |
| **Validation** | `model_selection`, `walk_forward_validation` | Select among pre-registered candidates, early stopping, regime robustness | Candidate selection; predeclared walk-forward validation; stability checks before freeze | Final performance reporting/Gate 2 evidence; repeated reuse as OOS; tuning after seeing OOS |
| **Out-of-sample (OOS)** | `test`, `holdout`, `OOS` | Measure the fully frozen design once on unseen data | Single frozen evaluation; Gate 2 metrics, risk assessment and benchmark comparison | Any parameter/model/feature/universe/allocation tuning; model selection; repeated evaluation before a design change |

### Why financial data needs chronological, non-reusable splits

Financial validation data is not interchangeable with non-financial data such as
image data or social-media text data. Image/text datasets usually have many
exchangeable samples from a relatively stable distribution, so random
train/validation/test splits and cross-validation are sensible ways to estimate
performance on unseen samples. Financial markets instead give one non-stationary,
serially dependent realized path with regime changes, adaptive participants, low
signal-to-noise and overlapping holding-period labels. A random split leaks
future information backwards; even a chronological test set becomes a validation
set if it is inspected repeatedly during model selection. That is why this
policy uses chronological splits, purge/embargo gaps, a single pre-registered
validation pass and a single-use frozen OOS partition, and why our promotion
gates are stricter than generic industry backtest gates. See
[Validation gates](validation-gates.md#why-financial-validation-differs-from-non-financial-data-and-industry-backtest-gates)
and [Decision 0015](../docs/decisions/0015-financial-validation-vs-nonfinancial-and-industry-backtests.md).

Split rules:

- Chronological/time-ordered split (or by date for panels); never randomly
  shuffle time-series observations across boundaries.
- Calibration, validation and OOS rows/dates must be disjoint; add
  purge/embargo spans where labels or holding horizons overlap a boundary.
- Walk-forward folds are pre-registered: train on earlier calibration data,
  select with the predeclared validation scheme, evaluate on the later untouched
  test segment.
- If a design cannot use a separate validation partition, record
  `validation: not_used` with justification while keeping calibration and OOS
  disjoint.
- After inspecting OOS, any change to parameters, model, features, universe,
  allocation or costs contaminates that holdout; discard it and reserve a fresh
  untouched one.
- **Legacy compatibility:** the current `backtest/evidence.py::split_oos` helper
  is two-way (`in_sample` / `out_of_sample`). Existing two-way runs remain
  labeled legacy evidence and are not silently relabelled as three-way or new
  OOS evidence. New formal designs must add the validation partition or a
  documented nested walk-forward equivalent.

## Data-usage assignment (partition → stage / gate)

A **split** defines time partitions. An **assignment** is the binding contract
that says which stage may use each partition, for what purpose, how often, and
what gate/evidence role it can support. The `assignments` array in
`governance/data/policy.json` is canonical; inspect it with
`python -m governance.data_policy assignments`. Validation requires every
historical split and operational partition to have an assignment, rejects
duplicate/unknown assignments, blocks calibration/validation from Gate 2
evidence, and requires the out-of-sample Gate 2 assignment to be single-use with
a frozen design.

| Assignment ID | Partition | Assigned stage(s) | Role and reuse | Gate evidence role |
|---|---|---|---|---|
| `calibration_fit` | `calibration` | Research + Backtest 2A (`backtest.calibration`) | Fit/tune parameters and run pre-registered IS diagnostics. Repeatable within the pre-registered trial protocol. | Pre-Gate 2 calibration record only; **not** Gate 2 evidence |
| `validation_selection` | `validation` | Backtest candidate selection (`backtest.calibration`) | Select among pre-registered candidates, early stopping and predeclared walk-forward validation. **One pre-registered selection pass per design**, never for parameter fitting; freeze the full design after use. | Pre-Gate 2 selection record only; **not** Gate 2 evidence |
| `out_of_sample_final` | `out_of_sample` | Backtest 2B (`backtest.oos_validation`) | Measure the frozen design once for performance, risk and benchmark evidence. **Single use after full design freeze**; log consumption timestamp and report paths. | **Gate 2 only** |
| `forward_paper` | `forward_paper` | Paper stage | New forward data for execution, parity, operational safety and risk-limit monitoring. Any rule/parameter change restarts the paper clock from zero. | **Gate 3** |
| `live_production` | `live_production` | Live stage + live production stage | Gate 4 small-capital live incubation and Gate 5 continuing production monitoring; scaling/reverting continues under explicit decisions, configured monitoring and kill switch. | **Gate 4; Gate 5 production monitoring** |

### Assignment flow and rules

```text
Calibration data  → research + Backtest 2A: fit/tune parameters (repeatable trials)
      ↓
Validation data   → Backtest: ONE pre-registered selection/validation pass
      ↓
Freeze full design: parameters, universe, model, costs, allocation
      ↓
Out-of-sample data → Backtest 2B: ONE frozen performance/risk evaluation → Gate 2
      ↓
Forward paper data → Paper: forward execution/parity/risk monitoring → Gate 3
      ↓
Live production data → Live small-capital incubation → Gate 4
      ↓
Ongoing live production data → Scaled production monitoring → Gate 5
```

- **Calibration and validation never feed Gate 2 performance evidence.** Only
  `out_of_sample` may set `may_feed_gate2_evidence: true`.
- **Validation is used once per design.** After validation inspection, any
  parameter/model/feature/universe/allocation change means the validation
  partition is contaminated for selection; record the fact and create a fresh
  validation partition before re-selecting. Validation is not a substitute for
  out-of-sample evidence.
- **Out-of-sample is opened exactly once after the full design is frozen.**
  Record the split manifest hash, freeze decision, OOS consumption timestamp,
  report paths, metrics and risk events. No tuning or model selection is allowed
  after viewing it; if the design changes, discard that holdout and reserve a
  fresh untouched out-of-sample partition.
- **Out-of-sample success supports Gate 2 only.** Product/live deployment is not
  approved by an OOS backtest. The chain continues through forward paper
  trading with **new forward data** (Gate 3), explicit live approval (Gate 4
  small-capital incubation) and Gate 5 continuing production monitoring under
  the configured `live_monitoring` thresholds, kill switch and demotion path.
- **Paper does not replay historical OOS or validation data.** Paper uses new
  forward data after Gate 2; any design change resets the paper clock.
- **Record the assignment in the manifest.** For each dataset/run record the
  assignment ID, partition, stage, reuse/consumption timestamp, split manifest
  hash and linked decision/report paths.
- **Review control now.** Assignment validation and manifests are governance
  controls, not a technical access-control layer. If mechanical one-time OOS
  access must be guaranteed, add an OOS seal/access-log mechanism before relying
  on it as an enforced control.

## 5. Data backup

Back up before overwriting working cache or loading into storage.

- Raw snapshots, cleaning/normalization manifests and split manifests are
  versioned/immutable backups outside the only working copy.
- Record backup location, UTC timestamp, row counts, checksum and **restore
  verification** in the manifest. Periodically (and before formal OOS runs)
  verify restore; failed backup/restore blocks formal evidence.
- Backups never contain credentials, API keys, database URIs, SSH passwords,
  account identifiers, client data or secrets; backup data files stay
  gitignored.
- For MySQL reporting/storage state, take a documented export/backup before
  destructive schema changes or data migrations.

## 6. Data storage (MySQL, local cache, ...)

Document the storage target and role in the dataset manifest.

| Target | Role | Status |
|---|---|---|
| Local Parquet cache (`data/`, isolated profile/research paths) | Derived working cache; gitignored; not the only durable copy | Implemented |
| MySQL `zxie24$redwood` `alpaca_*` tables | Reporting mirror (`alpaca_report`, `alpaca_order`, `alpaca_pipeline`, `alpaca_snapshot`) via `integrations/` | Implemented |
| MySQL market-data/factor tables (quant-workflow blueprint) | Proposed durable market-data/factor/run store | **Future — not implemented** |

Rules:

- `integrations/` writes only approved `alpaca_*` tables through its runtime
  credential/tunnel helpers; never modify existing `console_*` tables or the
  legacy `zxie24$Trading` database.
- Future MySQL market-data tables require an approved schema, idempotent
  migrations, least-privilege access, backup/restore plan and policy update
  before use.
- Writes are idempotent/upsert-safe with dataset id, schema version, row count
  and checksum recorded.
- No secrets, account identifiers, client identities or raw credentials in
  MySQL, Parquet or backups.

## Required dataset manifest fields

At minimum record: `dataset_id`, source/provider/feed, adjustment, timeframe,
symbols/universe, requested window (UTC), `retrieved_at` UTC, raw snapshot
location/checksum, cleaning log path, normalization schema version, split
manifest (partition dates/counts/hashes), data-usage assignment ID/partition/
stage/consumption timestamp, backup location/restore status, storage target/
table/path and retention/owner metadata. For out-of-sample runs also record the
frozen-design decision reference, OOS split manifest hash and one-time
consumption log; for validation runs record the single selection pass and
freeze decision.

## Change procedure

1. Update `governance/data/policy.json` and this document together.
2. Keep stage order and split names stable; a new stage/split or storage target
   requires owner approval and a decision record.
3. Update `tests/test_data_policy.py` and run:

```bash
python -m pytest -q
python -m governance.data_policy validate
```

## Related

- [Data policy catalogue](data/policy.json)
- [Governance overview](README.md)
- [Validation gates](validation-gates.md)
- [Pipeline registry policy](pipelines.md)
- [Data guide](../docs/data.md)
- [Shared investment universes](../docs/universes.md)
- [MySQL and web publishing integration](../docs/integrations.md)
- [Decision 0011: data policy](../docs/decisions/0011-data-policy.md)
- [Decision 0012: data-usage assignments](../docs/decisions/0012-data-usage-assignments.md)
- [Strategy universe policy](strategy-universe.md)
- [AGENTS.md](../AGENTS.md)
