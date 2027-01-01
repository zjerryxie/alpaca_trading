# Idea: Two-Tier Trailing Stop-Limit (Stop-Loss Strategy)

Status: **staging / not implemented** — reference blueprint only
Created: 2026-12-28
Target area (if promoted): `execution → risk management → stop loss`
Origin: IBKR server-side blueprint (user-supplied), recorded verbatim for reference

> Related design: [Volatility-scaled trailing stop-limit](volatility-trailing-stop-limit.md)
> — single-tier tool with a `daily_reset` toggle (Tier 1 / Tier 2 behavior, 0.5σ limit buffer).
>
> This document is a design reference. Nothing here is wired into any runner,
> backtest or paper path. Per `AGENTS.md`, promotion follows
> `research → backtest → paper → live`, and **no IBKR Gateway code may enter
> this repository** — see "Alpaca adaptation notes" before any implementation.

---

## 1. The Strategic Rationale (Why This Architecture Works)

For a long-only portfolio without short selling or options, traditional
single-tier stops force a painful trade-off: tight stops get whipsawed by
routine daily noise, while wide stops allow catastrophic single-day losses.
Pairing two volatility-scaled trailing stop-limit orders solves both problems
simultaneously:

| Component | Design Rule | Core Rationale (Why) |
|---|---|---|
| Order 1: Intraday Crash Filter | DAY Trailing Stop-Limit at 3 × Daily Vol | Stops single-day shocks without multi-day whipsaws. A 3-sigma drop catches genuine intraday panics or sudden news shocks, while resetting at 4:00 PM ET prevents normal 2%–3% daily swings from accumulating into false triggers. |
| Order 2: Slow-Bleed Ceiling | GTD (14-Day) Trailing Stop-Limit at 5 × Daily Vol | Protects against gradual bear markets. Because Order 1 resets every morning, a steady -2%/day drift would never trigger it. Order 2 accumulates peaks across two weeks, capping cumulative multi-day drawdowns at 5 standard deviations. |
| Volatility Scaling (2-Month Rolling) | 42-Trading-Day Return Std. Dev. | Adapts automatically to each asset's regime. A 42-day (~2-month) rolling window is long enough to ignore quiet-week anomalies yet responsive enough to widen stops during geopolitical volatility (e.g., REMX at ~2.65% daily vol vs. a calm large-cap at ~1.0%). |
| Limit Price Offsets | 0.5 × Vol (Order 1) / 0.75 × Vol (Order 2) | Prevents flash-crash fills while ensuring execution. Linking the limit offset to daily volatility (rather than a static bid-ask spread) gives the order room to fill through wide panic spreads without dumping shares into a momentary liquidity vacuum. |
| Regular Hours Only (outsideRth = False) | Triggered only 9:30 AM – 4:00 PM ET | Blocks thin-session false triggers. Prevents illiquid overnight or pre-market quotes (like 240 bps spreads) from prematurely stopping you out before real price discovery begins. |
| IBKR Server-Side OCA (ocaType = 1) | Shared ocaGroup string | Prevents double fills and short-sale errors. IBKR's matching engine automatically cancels the surviving order the instant either leg fills — even if your MacBook sleeps or disconnects. |

## 2. End-to-End Daily Execution Pipeline (MacBook + IB Gateway)

```text
[9:25 AM ET Scheduler (launchd)]
       │
       ▼
1. Connect to IB Gateway (127.0.0.1:4001/4002) using fixed clientId=10
       │
       ▼
2. Pull 65 calendar days of RTH daily bars -> Compute 42-day rolling daily volatility (σ)
       │
       ▼
3. Check live long position quantity (abort if qty <= 0) & inspect open OCA orders
       │
       ├──► Order 2 (GTD 5×σ):
       │      • If ACTIVE: Modify trailingPercent & lmtPriceOffset in-place (preserves 2-week peak!)
       │      • If EXPIRED/MISSING: Create new 14-day GTD TRAIL LIMIT order
       │
       └──► Order 1 (DAY 3×σ):
              • Submit fresh DAY TRAIL LIMIT order (resets peak for today's session)
       │
       ▼
4. Both orders live on IBKR servers under identical ocaGroup (ocaType = 1)
       │
       ├──► Scenario A: Normal day -> Order 1 expires at 4:00 PM ET; Order 2 stays active overnight
       ├──► Scenario B: Intraday crash (-3σ) -> Order 1 fills; IBKR auto-cancels Order 2
       └──► Scenario C: Multi-day bleed (-5σ from peak) -> Order 2 fills; IBKR auto-cancels Order 1
```

## 3. Concrete Parameter Example (REMX at ~$47.28, σ = 2.65%)

| Parameter | Order 1 (Daily Crash Filter) | Order 2 (2-Week Slow-Bleed Ceiling) |
|---|---|---|
| Order Type | TRAIL LIMIT | TRAIL LIMIT |
| Trailing Distance (trailingPercent) | 3.0 × 2.65% = 7.95% (~$3.76/sh) | 5.0 × 2.65% = 13.25% (~$6.26/sh) |
| Limit Offset (lmtPriceOffset) | 0.5 × 2.65% × $47.28 = $0.58 | 0.75 × 2.65% × $47.28 = $0.88 |
| Time in Force (tif) | DAY (Expires 4:00 PM ET daily) | GTD (Expires in 14 calendar days) |
| Peak Behavior | Resets to today's opening/intraday high | Preserves highest peak across 2 weeks |
| OCA Linking | ocaGroup = "REMX_DUAL_STOP", ocaType = 1 | ocaGroup = "REMX_DUAL_STOP", ocaType = 1 |

## 4. Key Operational Safeguards (IBKR Original)

- **Always use the same clientId (10):** IBKR only permits the originating
  clientId (or Master API Client ID) to modify an existing multi-day GTD order
  in place without resetting its high-water mark.
- **Never set `lmtPrice` manually on TRAIL LIMIT:** always pass
  `trailingPercent` + `lmtPriceOffset` only; IBKR dynamically calculates both
  the stop price and limit price as the stock moves.
- **Overnight gap caveat:** because `outsideRth = False`, if catastrophic news
  causes the stock to open below Stop Price − Limit Offset (> 3.5σ gap for
  Order 1, or > 5.75σ gap for Order 2), the triggered limit order will rest on
  the book rather than fill at the bottom of the gap, giving you control over
  how to exit once morning spreads normalize.
- **Validate on a paper port first:** run across two consecutive market days
  on paper to confirm Order 2's trailing stop price stays anchored to Day 1's
  peak when modified on Day 2.

---

## 5. Alpaca Adaptation Notes (verified against alpaca-py 0.45.0, 2026-12-28)

The blueprint above assumes **IBKR server mechanics**. This repository is
Alpaca-only and `AGENTS.md` forbids IBKR Gateway code. Verified SDK facts that
any implementation must reconcile:

| Blueprint requirement | Alpaca reality (verified) | Consequence |
|---|---|---|
| TRAIL LIMIT (trailing stop **with limit offset**) | Order types are `market, limit, stop, stop_limit, trailing_stop`. `TrailingStopOrderRequest` supports `trail_price` / `trail_percent` but **no limit-price offset** (`lmtPriceOffset` has no equivalent). | The 0.5σ/0.75σ limit buffer cannot be expressed natively. A trailing stop on Alpaca executes as a stop (marketable) once triggered — this collides with the repo's **no market-order path** invariant (`AGENTS.md`, decision 0002). Design must either accept `stop_limit` with manually recomputed prices or re-express the offset client-side. |
| GTD 14-day time-in-force | `TimeInForce` = `day, gtc, opg, cls, ioc, fok`. **No GTD.** Closest is `gtc` (no auto-expiry). | The 14-day ceiling must be expired client-side (daily job cancels/recreates) or left as GTC with a manual rotation rule. |
| Server-side OCA (ocaType=1) linking two trailing stops | `OrderClass` = `simple, mleg, bracket, oco, oto`. `oco` exists but Alpaca OCO pairs a base order with **one** attached leg (limit or stop), not two independent trailing stops. `ReplaceOrderRequest` supports `qty, time_in_force, limit_price, stop_price, trail` (so in-place trailing modification **is** possible). | True two-trailing-stop OCA is not directly available. Alternatives: bracket/OTO structures, client-side cross-cancel (weaker than server-side — double-fill risk if the machine is asleep), or one combined structure. This is the biggest open design question. |
| In-place modify preserving the 2-week peak | `replace_order` accepts `trail` — modification without resubmission appears supported, but must be confirmed on paper that Alpaca preserves the high-water mark across a replace (IBKR does; Alpaca is undocumented here). | Must be validated empirically on the paper port before relying on it (mirrors the original safeguard). |
| RTH-only triggering (`outsideRth=False`) | Alpaca orders accept `extended_hours` flag. | Equivalent achievable; must default to regular hours only. |
| 42-day rolling σ from 65 calendar days of RTH bars | `core/data.py` bar cache + pandas `.rolling(42).std()` on daily returns. | Directly portable; no blocker. |
| launchd 9:25 AM ET scheduler | Not present in repo today (no scheduled rebalance/review process exists). | Would be a new operational component; needs runbook + governance coverage if promoted. |
| Dollar caps, journal, paper gate | Already enforced in `paper_trading/execution/broker.py`. | Any stop-loss order path must go through the same adapter invariants (caps, `client_order_id` journal, `_assert_paper_gate`). |

### Open design questions before implementation

1. **Order shape:** can Alpaca's `stop_limit` + daily client-side price
   recompute reproduce the two tiers faithfully enough (and stay inside the
   no-market-order rule), or is a native `trailing_stop` required with an
   accepted deviation from invariant 3? Decision 0002 (limit orders only)
   would govern.
2. **Mutual exclusion:** how to replace IBKR's server-side OCA — bracket
   order, client-side cross-cancel, or single-order design?
3. **GTD substitute:** client-side 14-day rotation of Order 2.
4. **Peak preservation across replace:** must be proven on the paper port.
5. **Governance:** whether this becomes part of a registered pipeline's risk
   budget / stop-loss policy (see `governance/validation-gates.md`).

## Source files (current, for later wiring)

- `paper_trading/execution/broker.py` — adapter invariants (caps, journal, paper gate)
- `paper_trading/execution/journal.py` — order journal / reconciliation
- `core/data.py` — bar cache for the 42-day σ computation
- `core/config.py` — settings and safety gates
- `AGENTS.md` — hard rules (paper first, no market orders, no IBKR code)
- `docs/decisions/0002-limit-orders-only.md` — governing decision for Q1
