# Idea: Volatility-Scaled Trailing Stop-Limit (Risk Management Tool — Stop Loss)

Status: **research staging — exploratory backtest implemented; no paper/live wiring**
Created: 2026-12-29
Updated: 2026-12-29 — added `daily_reset` toggle, volatility-estimator options,
MU exploratory backtest summary and the give-back-cap enhancement note; added
exploratory backtest module `backtest/buy_with_stop_loss.py` (CLI mode
`buy-with-stop-loss`) and registered pipeline `buy_with_stop_loss` at the
research stage
Target area (if promoted): `execution → risk management → stop loss`
Related: [Two-tier trailing stop blueprint](two-tier-trailing-stop.md);
[Decision 0002: limit orders only](../decisions/0002-limit-orders-only.md).

> This is a design document. Only an exploratory, read-only backtest exists
> (`backtest/buy_with_stop_loss.py`, CLI mode `buy-with-stop-loss`); nothing
> here is wired into any paper or live order path, and the exploratory run is
> not Gate-2 evidence. Per `AGENTS.md` and `research/README.md`, promotion
> follows `research → backtest → paper → live`, and every order path must go
> through `paper_trading/execution/broker.py` invariants (paper gate, dollar
> caps, `client_order_id` journal, reconciliation, no market orders). See the
> [pipeline profile](../../docs/profiles/buy-with-stop-loss.md) for the current
> implementation and stage status.

---

## 1. Purpose

A protective stop-loss layer for an **existing long position**: a per-symbol
sell stop-limit whose stop is volatility-scaled and trails price upward. It is
a risk tool, not an alpha strategy, and it only ever reduces or closes a long
position (never opens or shorts).

One configurable switch chooses the mode:

| `daily_reset` | Order lifetime | Stop rule | Peak | What it protects |
|---|---|---|---|---|
| `False` (**default**) | GTC; client-side daily ratchet (replace stop upward) | `stop_t = max(stop_{t−1}, P_t·(1 − 5·σ_t))` | **Accumulated** across days | Slow multi-day bleed + drawdown from peak |
| `True` | `DAY` order resubmitted each session | `stop_t = P_t·(1 − 3·σ_t)` | **Reset** every day | Single-day / intraday crash filter; no peak accumulation |

Default `daily_reset = False` keeps the running high-water mark so a steady
−2%/day bleed eventually hits the trail (the slow-bleed ceiling). Setting
`daily_reset = True` discards yesterday's peak and re-anchors to today's price,
so the stop measures only today's move.

## 2. Design rule (all parameters configurable)

Let `σ_t` be the symbol's daily volatility estimate (as a decimal fraction of
price) over a completed-bar lookback, and `P_t` the day's reference price.

| Quantity | Default formula | Notes |
|---|---|---|
| `daily_reset` | `False` | see mode table above |
| Daily volatility `σ_t` | `daily_reset=False`: 42-day close-to-close stdev; `daily_reset=True`: `ATR(14) / close` (see §4) | decimal, e.g. `0.0265`; completed bars only |
| Stop multiple `k` | `5.0` when `daily_reset=False`; `3.0` when `daily_reset=True` | stop distance `= k · σ_t · P_t` |
| Reference price `P_t` | day's reference (open question: prior close vs open vs latest at submit) | anchor; trailing high-water mark uses the session/price peak |
| Stop price | `daily_reset=False`: `stop_t = max(stop_{t−1}, P_t·(1 − k·σ_t))`<br>`daily_reset=True`: `stop_t = P_t·(1 − k·σ_t)` | must satisfy `0 < stop < P_t` (non-reset: ratchet only moves stop up) |
| Limit offset | `0.5 · σ_t` (of stop price) | `limit = stop · (1 − 0.5 · σ_t)` |
| Side / qty | SELL, position qty (or configurable fraction) | never exceed the long position |
| Time in force | `daily_reset=False`: `GTC`; `daily_reset=True`: `DAY` | Alpaca has no GTD |
| Session | regular hours only (`extended_hours = false`) | blocks thin pre/post-market prints |

Validation: `0 < limit < stop < P_t`; round to 2 decimals (Alpaca stock tick
rule) and reject if rounding breaks the ordering. `limit` must be strictly
below `stop` for a sell stop-limit.

## 3. Modes in detail

### 3.1 `daily_reset = False` (default) — accumulated-peak trail

- `stop_t = max(stop_{t−1}, P_t·(1 − k·σ_t))`: the stop is **non-decreasing**
  and stores a high-water mark (`stop_{t−1}`). It measures drawdown from the
  peak, not a single-day move. A modest day's decline can trigger it if the peak
  was set earlier — that is the point: slow multi-day bleeds are caught.
- The high-water mark / stop price must be **persisted** (journal / state) so a
  restart does not reset the trail; recover from the live GTC order's
  `stop_price` if needed.
- Alpaca has no native limit-offset trailing stop (`trailing_stop` is
  market-on-trigger, prohibited), so the ratchet is applied client-side: a GTC
  `stop_limit` sell order is replaced upward (`stop_price` + recomputed
  `limit_price`) as the trail rises.
- Open nuance: because `σ_t` is recomputed, a **falling** σ tightens the stop
  even without a new price high (vol compression can stop you out). Options:
  freeze σ at entry, trail by `max(σ_t, σ_entry)`, or only ratchet on new price
  highs. Decision needed (§8).
- Blueprint reference: this mode corresponds to Tier 2 ("slow-bleed
  ceiling"); default `k = 5.0`.
- **Scaling convention (do not multiply by √14).** The stop distance is
  `5 · σ_daily` (`σ_daily` = 42-day close-to-close stdev), i.e. `13.25%` for a
  symbol with `σ = 2.65%`. Volatility scales with `√time`, so that is
  `5/√14 = 1.34` fourteen-day sigmas — already a wide, ~2-week drawdown
  threshold. A literal "5σ over 14 days" stop would be
  `5·√14·σ_daily = 18.7σ_daily` (~49.6% of price at `σ = 2.65%`), which is
  impractically wide. A straight-line bleed from peak to the `5σ_daily` stop
  over the 14-day window averages `5σ/14 = 0.357σ` per day (`0.95%`/day or
  `~$0.45`/day on a `$47.28` symbol at `σ = 2.65%`). The `1.34` is a
  **14-day-horizon sigma multiple** (`σ₁₄ = σ_daily·√14`), not a daily
  allowance: the `5σ_daily` distance is **cumulative from the peak** and does
  not replenish each morning. A steady `1σ_daily`/day bleed reaches the stop in
  about 6 sessions, not 14.
- Why 5 instead of 3: the accumulated-peak distance is measured over multiple
  days, and a peak-to-trough drawdown grows roughly with `σ·√H`, so a fixed
  `3σ` would be hit by routine multi-day pullbacks. `5σ_daily` is approximately
  a `1.3σ` move over a 14-trading-day accumulation (`5 / √14`), i.e. calibrated
  to roughly the blueprint's two-week horizon.
- **14-day rotation (client-side GTD substitute).** Alpaca has no GTD, so the
  daily job that already ratchets the trail also tracks the window start per
  symbol (journal/state) and, on the first session at/after 14 trading days,
  re-anchors the trail to that day's reference: `stop = P_t·(1 − 5·σ_t)`. Prefer
  an in-place replace that lowers `stop_price` (one live order, no window with
  no protection, no double-sell race); if replace cannot lower the stop, do
  cancel → confirm terminal → submit fresh, with a loud alert on submit failure.
  A missed rotation is benign: the GTC order stays live and protective, and the
  next job run rotates it. The window length is configurable.

### 3.2 `daily_reset = True` — daily crash filter

- `stop_t = P_t·(1 − k·σ_t)` re-anchored each morning; the previous day's peak
  is discarded when the DAY order expires at the close. The stop can be higher
  or lower than yesterday's — it is **not monotonic in time**.
- Overnight gap: a DAY order submitted before the open with a stop anchored to
  the prior close still triggers on an opening gap below the stop (subject to
  the limit-fill caveat in §5).
- Trade-off: no protection against a slow multi-day bleed (e.g. −2%/day never
  reaches −3σ in one day). If only this mode is used, that gap is a known
  limitation.
- Intraday trailing: a native `stop_limit` has a fixed stop price and does not
  trail intraday. Options: (a) static daily stop anchored to `P_t`; (b)
  client-side `replace_order` ratchet as price makes new highs (extends the
  adapter to pass `stop_price` on replace).

### 3.3 Conceptual loss comparison (rough, for comparing the two orders)

In units of `σ_daily` (42-day close-to-close). `ATR(14)/close` is typically
~1.3–2× `σ_daily`, so `3×ATR` ≈ `4–6 σ_daily`.

| Concept | `daily_reset=True` (3×ATR, DAY) | `daily_reset=False` (5×σ, GTC ratchet) |
|---|---|---|
| Reference | today's price, re-anchored daily | running peak |
| Single-day tolerance | `3×ATR` ≈ 4–6 `σ_daily` (~10–16% for σ=2.65%) | stop sits `5σ_daily` below peak; a single day can trigger it |
| Average bleed to trigger | **slow bleed never triggers** — allowance resets every day | ~`0.36 σ_daily`/day if evenly spread over 14 sessions (`5/14`) |
| Cumulative drawdown protection | none for slow bleed | capped at `5σ_daily` from peak (≈1.34 fourteen-day sigmas) |
| Loss at trigger | up to ~3×ATR in one session | `5σ_daily` from peak (plus gap/slippage) |

So the rule of thumb is: **`daily_reset=True` allows ~3 ATR (≈4–6σ_daily) in a
single day but nothing cumulative; `daily_reset=False` allows ~5σ_daily total
from the peak, which averages ~0.36σ_daily/day over a 14-day window and trips
sooner on a faster decline.**

## 4. Volatility estimator (`vol_estimator`)

All estimators return a daily volatility as a **fraction of price**, so the
stop and limit formulas are identical across modes. Mode-dependent defaults:

| Mode | Default estimator (decided) | Why it matches |
|---|---|---|
| `daily_reset = False` | `close_to_close_std`: sample stdev of daily log returns over `W = 42` RTH closes (~2 months) | multi-day / overnight moves are the relevant risk |
| `daily_reset = True` | `atr`: Wilder ATR over `n = 14` daily OHLC bars, normalized `ATR / close` | a single-session stop is exposed to the **intraday range** (and opening gap), which ATR's true range captures better than close-to-close returns |

Width sanity check: `ATR(14)/close` is typically ~1.3–2× the close-to-close
stdev (the true range includes intraday extremes), so `3 × ATR` often lands in
the same ballpark as `5 × σ_42d`. The two modes therefore differ mainly in
**peak accumulation**, not stop width; measure both per symbol before relying
on that.

`ATR`: `TR_t = max(H_t − L_t, |H_t − C_{t−1}|, |L_t − C_{t−1}|)`,
`ATR_t = Wilder RMA(TR, n)`, `σ_ATR = ATR_t / C_t`.
"Intraday ATR" from intraday bars (e.g. 5-min) is **not** recommended for v1:
it adds an intraday data dependency and bar-count scaling while daily-OHLC ATR
already contains the intraday range and the gap.

### 4.1 GARCH / EWMA assessment

GARCH(1,1) (`σ²_{t+1} = ω + α·ε²_t + β·σ²_t`) forecasts one-day-ahead
conditional variance and captures volatility clustering and mean reversion — a
genuinely good conceptual fit for "how wide should today's stop be".

Why not make it the v1 default:

- **Estimation burden.** Three parameters cannot be estimated stably on a
  42-day window; it needs a long return history (hundreds+ of observations) and
  an optimizer (e.g. `arch`), adding dependency, fit instability and audit
  complexity to a deterministic, testable risk tool.
- **Wrong target.** GARCH models close-to-close return variance, while a
  daily-reset stop is triggered by the **intraday path/range**. Range-based
  estimators (ATR, Parkinson, Garman-Klass) match the trigger better.
- **Pragmatic middle ground: EWMA** (RiskMetrics, `λ = 0.94`) is GARCH(1,1)
  with `ω = 0, α = 1 − λ, β = λ` — one parameter, no optimizer, captures
  clustering and gives a one-day-ahead forecast.
- **Recommendation:** make `vol_estimator` pluggable. v1 implements
  `close_to_close_std` and `atr`; optionally add `ewma` (λ = 0.94). Leave
  `garch` as a future plug-in if coverage diagnostics (trigger rate vs
  `k·σ`) show the simpler estimators systematically under- or over-shoot.
  Record the chosen estimator and parameters before any backtest.

## 5. Daily lifecycle

```text
[pre-open job — no scheduler exists in repo today]
  1. Read completed daily bars from cache -> compute σ_t for the chosen estimator
  2. Fetch day's reference price P_t
  3. Read live long position qty (abort if qty <= 0)
  4. daily_reset = True:
       ensure no stale sell order remains; submit fresh DAY SELL stop_limit
  4'. daily_reset = False:
       load persisted stop / high-water mark; compute new stop via ratchet;
       if stop rose, replace the live GTC SELL stop_limit (new stop + limit);
       if none exists, submit a new GTC SELL stop_limit
[market hours]
  5. Order rests at Alpaca; trigger on trade price (confirm basis on paper)
[close]
  6. daily_reset = True: DAY order expires; reconcile journal and record outcome
[after fill / trigger]
  7. Reconcile fills and partial fills; if triggered-and-unfilled, alert for
     manual review and apply the re-quote policy (open decision)
```

## 6. Explicit limitations

- **A stop-limit does not guarantee an exit.** If price gaps below `limit` or
  the market moves fast, the order triggers but does not fill and the position
  stays open while price keeps falling. The `0.5σ` buffer covers normal stress
  spreads, not an extreme gap.
- **A stop does not cap loss.** Overnight gaps and fast markets can jump the
  stop; `k·σ` is a trigger threshold, not a maximum loss. Size positions from
  the risk budget: `qty ≈ risk_dollars / (k · σ · price)`, subject to existing
  per-order / per-position caps.
- **Mode trade-off:** `daily_reset=True` gives no slow-bleed protection;
  `daily_reset=False` can whipsaw on a normal pullback from an accumulated peak
  and needs persisted peak state across restarts.
- **Depends on a daily job.** Without the pre-open recompute/submit/replace
  step the position is unprotected or stale; the repo has no scheduler today.
- **Backward-looking σ.** All candidate estimators lag a volatility regime
  shift; fat tails mean the noise-trigger rate is higher than a
  normal-distribution estimate.

## 7. Alpaca / repo constraints (verified in `two-tier-trailing-stop.md`)

| Requirement | Alpaca / repo reality | Consequence |
|---|---|---|
| Trailing stop-limit natively | Order types are `market, limit, stop, stop_limit, trailing_stop`; `trailing_stop` has no limit offset and is market-on-trigger | Emulate with `stop_limit` + daily submit/replace |
| GTC for `daily_reset=False` | `TimeInForce.GTC` supported; no GTD | GTC order persists; the daily job ratchets it and rotates/re-anchors it after 14 trading days using journal/state age; missed rotation leaves a live, still-protective order |
| DAY for `daily_reset=True` | `TimeInForce.DAY` supported | Matches daily reset |
| Replace with new `stop_price` | SDK `ReplaceOrderRequest` supports `stop_price`, but `paper_trading/execution/broker.py::replace_order` currently passes only `qty`, `limit_price`, `time_in_force` | Extend the adapter for both the ratchet and intraday trailing |
| Peak persistence | No server-side high-water mark for a stop-limit | Persist stop/peak in journal/state; recover from live order on restart |
| RTH only | `extended_hours` flag exists | Default `False` |
| Dollar caps, journal, paper gate | Enforced in `paper_trading/execution/broker.py`; position cap checked on BUY only | Sell path needs explicit `qty ≤ position qty` (never short); same `client_order_id` idempotency and journal |
| Double-sell guard | No "one live sell order per symbol" invariant | Add: reconcile/refresh before submit or replace; handle partial fills and rejected replaces |

## 8. Open decisions before implementation

1. Reference price `P_t`: prior close, today's open, or latest trade at submit;
   and for `daily_reset=False`, what counts as the new "peak" (intraday high vs
   daily close).
2. `daily_reset=False` ratchet: allow a falling σ to tighten the stop, or
   freeze σ at entry / use `max(σ_t, σ_entry)` / ratchet only on new highs.
3. Rotation mechanics for `daily_reset=False`: confirm on paper that Alpaca
   accepts a replace that lowers `stop_price` for the 14-day re-anchor vs
   needing cancel-then-submit; whether the rotation window is 14 trading days
   or another configurable length.
4. Whether to add `ewma` (λ = 0.94) as an optional estimator now, or leave
   `garch` as a future plug-in (both off by default).
5. Intraday trailing when `daily_reset=True`: static daily stop vs client-side
   replace ratchet.
6. Scope: all open positions, a configured watchlist, or symbols opted in per
   pipeline; full position vs fraction.
7. Triggered-but-unfilled policy: alert only, bounded re-quote loop, or
   marketable-limit fallback with a max-slippage collar (still limit-only).
8. Whether the tool becomes part of a registered pipeline's risk budget /
   stop-loss policy (`governance/validation-gates.md`,
   `governance/pipelines/registry.json`).
9. Config home (`core/config.py` settings) and how the daily job is scheduled.

## 9. Verification required before promotion

- **Backtest:** daily bars cannot resolve intraday stop triggers or whether the
  limit filled. Use intraday bars, or model conservatively (trigger only if the
  low trades through `stop`; fill only if price trades through `limit`;
  gap-through counts as unfilled). Validate each mode and estimator separately.
- **Paper:** confirm trigger basis, fill behavior, ratchet/peak persistence
  across replaces and restarts, and unfilled-trigger handling; Gate 3 requires
  >90% parity.
- **Risk reporting:** count stops submitted, triggered, filled, unfilled
  (triggered-not-filled), and rejected; record breaches as alerts for manual
  review.

## 10. Exploratory MU backtest (2026-07-29 close → 2026-11-09)

Exploratory only (not Gate-2 evidence): Alpaca IEX daily bars, buy $100,000 at
the **2026-07-29 close of $738.76** (135.362 shares), stop active from the next
session, mark/exit on 2026-11-09. Fill model: trigger if low ≤ stop; gap-down
fills at open when `limit < open ≤ stop`; otherwise fills at limit if price
trades through it. Reproduce with
`python -m backtest.cli --mode buy-with-stop-loss --symbol MU --start 2026-07-29 --end 2026-11-09 --capital 100000`
(fetches the same Alpaca IEX bars through `core/data.py`); numbers below match
that module's fresh API run.

| Scenario | Triggered? | Exit | Final equity | Return | Max DD |
|---|---|---|---|---|---|
| Buy & hold to Nov 9 close ($733.34) | — | — | $99,266 | −0.73% | −40.01% (Oct 1 → Nov 5) |
| **No rotation — `daily_reset=False`, 5σ** | **Yes, Oct 13** | **Oct 13 open $934.07** | **$126,438** | **+26.44%** | **−14.94%** (Oct 1 → Oct 13) |
| 14-day rotation — `daily_reset=False`, 5σ | Yes, Oct 13 | Oct 13 open $934.07 | $126,438 | +26.44% | −14.94% |
| `daily_reset=True` — 3×ATR(14), DAY | No | marked at Nov 9 close | $99,266 | −0.73% | −40.01% |

Details for the default (no rotation):

- Entry σ(42-day) = 6.88% → initial stop = $484.63.
- Peak = **$1108.57** intraday high on 2026-09-25 (highest close $1098.15 on
  2026-10-01, equity peak $148,648).
- Stop ratcheted to **$938.54** on Oct 5 (σ = 3.07%, so 5σ = 15.35% =
  $170.03 below peak; stop = peak − 5σ). Limit = $923.47.
- Oct 13 gapped from the Oct 12 close of $989.11 to open **$934.07**, below the
  stop and above the limit → filled at the open (0.48% below stop).
- **Return +26.44%** ($126,438) vs buy & hold −0.73% ($99,266) → **+27.17 pp**.
  Max DD **−14.94%** vs −40.01%: the stop gave up 5σ (15.34%) from the peak,
  then avoided the further −21.5% fall from $934.07 to the Nov 9 close.
- **14-day rotation** made no difference: rotation dates were Aug 18, Sep 8 and
  Sep 28, and the stop was hit Oct 13 before the next rotation on Oct 16.
- **`daily_reset=True` never triggered** (closest: Nov 5 low $652.53 vs stop
  $643.59, 1.4% cushion) and rode the full −40% drawdown.

**Conclusion:** the accumulated-peak trail with **no rotation** (`daily_reset =
False`, 5σ, no 14-day re-anchor) is the best of the three for locking in the
maximum water-mark profit: it gives up **5σ from the peak** (15.34% here) to
realize +26.44%, versus −0.73% for buy & hold and daily-reset mode, while the
14-day rotation only adds path-dependent re-anchoring luck.

## 11. Possible enhancement — hard give-back cap (NOT adopted, default off)

Idea: bound the give-back from the peak with a configurable percentage `g`,
separate from the σ rule:

`stop_t = max(stop_{t-1}, peak_t · (1 − min(k·σ_t, g)))`

This is mathematically the **tighter of two independent stops**: the
volatility-scaled 5σ trail and a fixed "never give back more than g% of peak"
ceiling. It is defensible as an explicit owner risk-budget statement (and can
only help the wide-stop case when a vol spike inflates σ, e.g. MU's 6.88%
entry σ → 34% stop), but it is **not volatility-scaled**: it binds hardest in
high-vol regimes, when normal 1–2σ pullbacks are largest, and causes earlier
whipsaw exits. It does not fix the opposite problem (quiet-regime σ too small →
5σ too tight) — that would need a floor, not a cap.

MU evidence (`g = 10%`, same backtest setup):

| Window | 5σ only | 5σ + 10% cap |
|---|---|---|
| May 1 → Dec 1 | +60.60% (exit Jul 17) | +40.30% (exit May 12) |
| Jul 29 → Nov 9 | **+26.44%** (exit Oct 13) | **+9.07%** (exit Aug 3, 3 sessions after entry) |
| Oct 1 → Dec 1 | −11.18% (exit Oct 13) | −6.83% (exit Oct 12) |

A cap sweep in Jul–Nov (8/10/12/15/20%) gave +11.49% / +9.07% / +6.64% /
+6.46% / +26.44% — nothing beat plain 5σ. **Decision: keep 5σ only and leave
the cap off by default.** If ever adopted, make `max_giveback_from_peak_pct`
an optional config and consider a vol-aware alternative (e.g. winsorizing σ or
a floor in σ units) instead of a fixed percentage.

## Source files (current, for later wiring)

- `backtest/buy_with_stop_loss.py` — exploratory daily-bar backtest of all three variants (no orders)
- `governance/pipelines/registry.json` — pipeline `buy_with_stop_loss` at `research` stage
- `core/universes/Stock_universe.json` — shared single-stock scope (`MU`)
- `docs/profiles/buy-with-stop-loss.md` — profile, run record and stage status
- `paper_trading/execution/broker.py` — adapter invariants (caps, journal, paper gate, replace)
- `paper_trading/execution/journal.py` — order journal / reconciliation
- `core/data.py` — daily bar cache for σ / ATR computation
- `core/config.py` — settings and safety gates
- `research/ideas/two-tier-trailing-stop.md` — parent blueprint
- `docs/decisions/0002-limit-orders-only.md` — limit-only invariant
- `AGENTS.md` — hard rules (paper first, no market orders)
