# 0011 Repository-wide data policy

Status: accepted  
Date: 2026-12-28  
Source files: `governance/data/policy.json`, `governance/data_policy.py`,
`governance/data-policy.md`, `core/data.py`, `backtest/evidence.py`,
`integrations/`

## Decision

Add a canonical data policy covering the lifecycle:

```text
collection (source) → cleaning → normalization → split
  → calibration / validation / out-of-sample → backup → storage (MySQL, ...)
```

- Machine-readable catalogue: `governance/data/policy.json` (schema v1).
- Validator/CLI: `python -m governance.data_policy validate|list|show`.
- Canonical documentation: `governance/data-policy.md`.

The split policy defines three time-ordered disjoint partitions:
**calibration** for fitting/IS diagnostics, **validation** for pre-registered
model selection/early stopping/walk-forward validation, and **out-of-sample**
for a single final frozen evaluation. Out-of-sample inspection followed by any
design change contaminates that holdout and requires a fresh one.

Storage policy records current reality: local Parquet cache is a derived working
cache; MySQL `zxie24$redwood` `alpaca_*` tables are the implemented reporting
mirror via `integrations/`; future MySQL market-data/factor tables are not
implemented and require schema/migration/backup/access approval. Backups of raw
snapshots and split manifests are required before storage/overwrites, with
checksums and restore verification. Secrets, account identifiers and client
data never enter datasets, backups or MySQL rows.

The current two-way `split_oos` helper remains legacy-compatible; existing
two-way runs are not relabelled as three-way evidence, and new formal designs
must include validation or a documented nested walk-forward equivalent.
Data-usage assignments binding each partition to its stage, reuse rule and gate
are added in [Decision 0012](0012-data-usage-assignments.md).

## Why

Research and backtests previously documented data sources and the OOS holdout,
but there was no single policy covering source provenance, cleaning,
normalization, three-way splitting, backup and storage/MySQL boundaries. This
policy makes the lifecycle explicit and auditable without changing trading
execution or broker invariants.

## Consequences

- New formal research/backtest/paper work must document data source, cleaning,
  normalization, split manifest (calibration/validation/OOS), backup and storage
  target.
- No code in `core/data.py`, `backtest/`, `paper_trading/` or `integrations/`
  changed behavior in this decision; enforcement is by governance review,
  registry `research_design.data_cost_model`, and validator/tests.
- MySQL scope remains `alpaca_*` reporting tables only; market-data tables are
  future scope with explicit approval.
- Broker safety, paper-first, limit-only, dollar caps, journal/reconciliation
  and stage gates remain unchanged.

## Related

- [Data policy](../../governance/data-policy.md)
- [Data policy catalogue](../../governance/data/policy.json)
- [Data guide](../data.md)
- [Validation gates](../../governance/validation-gates.md)
- [Pipeline registry policy](../../governance/pipelines.md)
- [Decision 0010: strategy universe](0010-strategy-universe.md)
- [Decision 0012: data-usage assignments](0012-data-usage-assignments.md)
