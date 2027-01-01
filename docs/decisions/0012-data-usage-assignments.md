# 0012 Data-usage assignments

Status: accepted  
Date: 2026-12-28  
Source files: `governance/data/policy.json`, `governance/data_policy.py`,
`governance/data-policy.md`, `governance/validation-gates.md`

## Decision

Add an explicit **data-usage assignment** contract to the repository data
policy. The data split defines time partitions; assignments bind each partition
to its allowed stage, purpose, reuse rule, freeze precondition and gate evidence
role.

Data policy schema version moves from 1 to 2. `governance/data/policy.json` now
contains `assignment_rules` and `assignments`, and
`python -m governance.data_policy validate` fails unless:

- every split (`calibration`, `validation`, `out_of_sample`) and operational
  partition (`forward_paper`, `live_production`) has at least one assignment;
- assignment IDs are unique and partitions are known;
- required fields are present with valid types;
- only `out_of_sample` may set `may_feed_gate2_evidence: true`;
- the Gate 2 out-of-sample assignment requires a frozen design and is single-use;
- at least one out-of-sample assignment supports Gate 2 evidence.

| Assignment ID | Partition | Assigned stage(s) | Purpose / reuse | Gate evidence |
|---|---|---|---|---|
| `calibration_fit` | `calibration` | Research + Backtest 2A | Fit/tune parameters and IS diagnostics; repeatable within pre-registered trials | Pre-Gate 2 calibration record only |
| `validation_selection` | `validation` | Backtest selection | One pre-registered selection/validation pass per design; never parameter fitting; freeze design after use | Pre-Gate 2 selection record only |
| `out_of_sample_final` | `out_of_sample` | Backtest 2B | One frozen performance/risk/benchmark evaluation after full design freeze | **Gate 2 only** |
| `forward_paper` | `forward_paper` | Paper | New forward data for execution, parity and risk monitoring; design change restarts paper clock | Gate 3 |
| `live_production` | `live_production` | Live | Small-capital live incubation/product monitoring | Gate 4 |

`python -m governance.data_policy assignments` prints the matrix; `show` resolves
assignment IDs such as `out_of_sample_final`.

## Why

The split contract described which data partitions exist, but did not bind them
to stages and gates. Without an assignment, validation could be quietly reused
for tuning or mistaken for final out-of-sample evidence, and out-of-sample
success could be mistaken for approval to deploy to product.

The assignment contract makes the flow explicit:

```text
calibration → fit/tune
validation → one frozen selection pass → freeze full design
out_of_sample → one frozen backtest → Gate 2
forward_paper → new forward paper data → Gate 3
live_production → live incubation → Gate 4
```

It also records that out-of-sample success supports Gate 2 only; product/live
deployment requires the forward paper stage and explicit live approval.

## Consequences

- Formal research/backtest work records the assignment ID, partition, stage,
  reuse/consumption timestamp, split manifest hash and decision/report paths.
- Calibration and validation are rejected as Gate 2 evidence by policy.
- Validation is a single pre-registered selection pass per design; if the design
  is tuned after validation inspection, that validation use is contaminated and a
  fresh validation partition is required.
- Out-of-sample is single-use after full design freeze; any design change after
  OOS inspection requires a fresh untouched OOS partition.
- Paper uses new forward data after Gate 2, never replaying historical OOS or
  validation data.
- Validation and manifests remain governance/review controls. Mechanical
  one-time OOS enforcement would require a separate OOS seal/access-log
  mechanism; this decision does not implement one.
- No broker, execution, data-download or MySQL code changed behavior. Safety,
  paper-first, limit-only, dollar caps, journal/reconciliation and stage gates
  remain unchanged.

## Related

- [Data policy](../../governance/data-policy.md)
- [Data policy catalogue](../../governance/data/policy.json)
- [Validation gates](../../governance/validation-gates.md)
- [Decision 0011: data policy](0011-data-policy.md)
- [Data guide](../data.md)
