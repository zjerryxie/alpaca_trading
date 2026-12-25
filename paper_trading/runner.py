"""Forward-looking paper trading runners (Block 1).

These runners refresh market data, derive the latest frozen signal, submit
capped limit orders through the paper adapter, reconcile the journal, and return
a :class:`RunOutput` for the performance report. They never use market orders.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from typing import Any

from alpaca.trading.enums import OrderSide

from core.config import settings
from core.data import AlpacaDataDownloader
from core.reporting import RunOutput
from core.strategies.ma_crossover import MovingAverageCrossover
from core.strategy_1_config import Strategy1Config
from paper_trading.execution.broker import AlpacaBroker
from paper_trading.execution.fills import compare_fills, fills_from_journal, load_fills_csv
from paper_trading.execution.journal import OrderJournal
from paper_trading.strategy_1 import Strategy1PaperExecutor


def _compare_alpaca_vs_ibkr(csv_path: str) -> tuple[list[str], dict[str, Any]]:
    """Diff Alpaca paper fills (from the journal) against an IBKR fills CSV."""
    lines = [f"=== Alpaca vs IBKR fill comparison ({csv_path}) ==="]
    journal = OrderJournal(settings.journal_path)
    alpaca_fills = fills_from_journal(journal.load())
    try:
        ibkr_fills = load_fills_csv(csv_path)
    except Exception as exc:  # noqa: BLE001 - comparison is best-effort evidence
        msg = f"  Could not load IBKR CSV: {exc}"
        lines.append(msg)
        return lines, {"error": str(exc)}
    result = compare_fills(alpaca_fills, ibkr_fills)
    for sym, m in result["symbols"].items():
        lines.append(
            f"  {sym:6s} alpaca_vwap={m['alpaca_vwap']} ibkr_vwap={m['ibkr_vwap']} "
            f"diff={m['vwap_diff_bps']}bps qty={m['alpaca_qty']}/{m['ibkr_qty']}"
        )
    lines.append(f"  Overall: {result['overall']}")
    return lines, result


def run_sma_paper(
    symbols: list[str],
    fast: int,
    slow: int,
    order_dollars: float,
    compare_ibkr: str | None = None,
    *,
    broker: AlpacaBroker | None = None,
) -> RunOutput:
    """Forward paper execution check for the promoted SMA crossover strategy."""
    strategy = MovingAverageCrossover(fast_window=fast, slow_window=slow)
    broker = broker or AlpacaBroker()

    account = broker.get_account_summary()
    market_open = broker.is_market_open()
    lines = [
        f"=== Paper Execution Check ({strategy.name}) ===",
        f"Account: {account}",
        f"Market Open Now?: {market_open}",
    ]
    decisions: list[dict[str, Any]] = []

    for sym in symbols:
        downloader = AlpacaDataDownloader()
        end_dt = datetime.now(timezone.utc) - timedelta(minutes=16)
        start_dt = end_dt - timedelta(days=max(slow * 3, 120))
        bars = downloader.fetch_bars(
            [sym], start=start_dt, end=end_dt, timeframe="1Day", save_parquet=False
        )
        signals_df = strategy.generate_signals(bars[sym])
        latest_signal = int(signals_df["signal"].iloc[-1])
        latest_close = float(signals_df["close"].iloc[-1])

        if latest_signal == 1:
            qty = max(1, int(order_dollars // latest_close))
            lines.append(
                f"[{sym}] BUY signal detected! Submitting {qty} share(s) "
                f"(~${qty * latest_close:,.2f}) via limit..."
            )
            res = broker.submit_limit_order(symbol=sym, qty=qty, side=OrderSide.BUY)
            lines.append(f"       Order Result: {res}")
            decisions.append(
                {"symbol": sym, "action": "submitted_buy", "qty": qty, "result": asdict(res)}
            )
        elif latest_signal == -1:
            pos_val = broker.get_current_position_value(sym)
            if pos_val > 0:
                pos = broker.trading_client.get_open_position(sym)
                qty = float(pos.qty)
                lines.append(
                    f"[{sym}] SELL signal detected! Closing {qty} share(s) via limit..."
                )
                res = broker.submit_limit_order(symbol=sym, qty=qty, side=OrderSide.SELL)
                lines.append(f"       Order Result: {res}")
                decisions.append(
                    {
                        "symbol": sym,
                        "action": "submitted_sell",
                        "qty": qty,
                        "result": asdict(res),
                    }
                )
            else:
                msg = f"[{sym}] SELL signal detected, but no open position to close."
                lines.append(msg)
                decisions.append({"symbol": sym, "action": "hold", "reason": msg})
        else:
            msg = f"[{sym}] HOLD (no new crossover on latest bar; close=${latest_close:.2f})."
            lines.append(msg)
            decisions.append(
                {"symbol": sym, "action": "hold", "close": latest_close, "reason": msg}
            )

    lines.append("\nReconciling journal against Alpaca order state...")
    rec = broker.reconcile()
    lines.append(
        f"  Updated entries: {len(rec['updated'])} | Partial fills: {len(rec['partial_fills'])}"
    )

    comparison = None
    if compare_ibkr:
        comp_lines, comparison = _compare_alpaca_vs_ibkr(compare_ibkr)
        lines.extend([""] + comp_lines)

    return RunOutput(
        title=f"Paper Trading — {strategy.name}",
        body="\n".join(lines),
        payload={
            "mode": "sma",
            "strategy": strategy.name,
            "symbols": symbols,
            "order_dollars": order_dollars,
            "account": account,
            "market_open": market_open,
            "decisions": decisions,
            "reconciliation": rec,
            "fill_comparison": comparison,
        },
    )


def run_strategy1_paper(
    cfg: Strategy1Config,
    *,
    order_dollars: float | None = None,
    use_cache: bool = False,
    executor: Strategy1PaperExecutor | None = None,
) -> RunOutput:
    """Forward paper execution for the frozen strategy_1 SMA workflow."""
    executor = executor or Strategy1PaperExecutor(cfg)
    decision = executor.run(order_dollars=order_dollars, use_cache=use_cache)
    rec = executor.broker.reconcile()
    lines = [
        f"=== strategy_1 paper execution ({cfg.symbol}, frozen "
        f"{cfg.fast_window}/{cfg.slow_window}) ===",
        f"  target={decision.target_pos} close={decision.latest_close:.2f}",
        f"  action={decision.action} | {decision.reason}",
    ]
    if decision.order_result is not None:
        lines.append(f"  order={decision.order_result}")
    lines.append(
        f"  reconciliation: updated={len(rec['updated'])} "
        f"partial_fills={len(rec['partial_fills'])}"
    )
    payload = {
        "mode": "strategy_1",
        "symbol": decision.symbol,
        "fast_window": cfg.fast_window,
        "slow_window": cfg.slow_window,
        "target_pos": decision.target_pos,
        "latest_close": decision.latest_close,
        "action": decision.action,
        "reason": decision.reason,
        "order_result": (
            asdict(decision.order_result) if decision.order_result is not None else None
        ),
        "reconciliation": rec,
    }
    return RunOutput(
        title=f"Paper Trading — strategy_1 {cfg.symbol}",
        body="\n".join(lines),
        payload=payload,
    )
