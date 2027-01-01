"""Calibration-only automated optimizer for the linear-blend stop rule.

The optimizer minimizes a drawdown/opportunity cost on the calibration
sleeves only:

    opportunity_s       = max(0, R_BH_s - R_stop_s)
    drawdown_excess_s   = max(0, |DD_stop_s| - |DD_BH_s|)
    J(k, w) = alpha * mean(opportunity_s)
            + beta  * mean(drawdown_excess_s)
            + lambda * (((k - k0) / k_scale)^2 + ((w - w0) / w_scale)^2)

Defaults: alpha=0.6, beta=0.4, lambda=0.01, k0=9, w0=0.5. The search is a
small pure-Python bounded Nelder-Mead solver (no scipy/optuna dependency) over
``4 < k < 12`` and ``0 <= w <= 1``. Validation data is never part of the
optimization; it is only evaluated once after the solver converges.
"""

from __future__ import annotations

import argparse
import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable

import numpy as np
import pandas as pd

from backtest.buy_with_stop_loss import fetch_alpaca_bars
from research.strategies.intraday_blend_stop import build_blend_pool
from research.strategies.validation_protocol import (
    DEFAULT_CONTINUOUS_BOUNDS,
    DEFAULT_SPLIT,
    ContinuousSearchBounds,
    evaluate_validation_gate,
    record_continuous_fallback,
    record_validation_decision,
    validate_split_protocol,
)

DEFAULT_ALPHA = 0.6
DEFAULT_BETA = 0.4
DEFAULT_LAMBDA = 0.01
DEFAULT_K0 = 9.0
DEFAULT_W0 = 0.5
DEFAULT_K_SCALE = 4.0
DEFAULT_W_SCALE = 0.5
DEFAULT_INIT_K = 8.0
DEFAULT_INIT_W = 0.5
DEFAULT_MAX_ITER = 120
DEFAULT_EPSILON = 1e-4
DEFAULT_X_TOL = 1e-3


@dataclass(frozen=True)
class ObjectiveWeights:
    """Weights and prior for the calibration objective J(k, w)."""

    alpha: float = DEFAULT_ALPHA
    beta: float = DEFAULT_BETA
    lam: float = DEFAULT_LAMBDA
    k0: float = DEFAULT_K0
    w0: float = DEFAULT_W0
    k_scale: float = DEFAULT_K_SCALE
    w_scale: float = DEFAULT_W_SCALE

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def validate(self) -> list[str]:
        errors: list[str] = []
        if self.alpha < 0.0 or self.beta < 0.0:
            errors.append("alpha and beta must be non-negative")
        if self.alpha == 0.0 and self.beta == 0.0:
            errors.append("at least one of alpha or beta must be positive")
        if self.lam < 0.0:
            errors.append("lambda must be non-negative")
        if self.k_scale <= 0.0 or self.w_scale <= 0.0:
            errors.append("regularization scales must be positive")
        return errors


DEFAULT_WEIGHTS = ObjectiveWeights()


def objective_from_rows(
    rows: pd.DataFrame,
    k: float,
    w: float,
    weights: ObjectiveWeights = DEFAULT_WEIGHTS,
) -> dict[str, float]:
    """Compute J(k, w) and its components from sleeve result rows."""
    errors = weights.validate()
    if errors:
        raise ValueError("Invalid objective weights: " + "; ".join(errors))
    needed = {
        "buy_hold_return_pct",
        "total_return_pct",
        "max_drawdown_pct",
        "buy_hold_mdd_pct",
    }
    missing = needed - set(rows.columns)
    if missing:
        raise ValueError(f"Rows missing columns: {sorted(missing)}")
    if rows.empty:
        raise ValueError("Cannot compute objective on empty rows.")

    bh = rows["buy_hold_return_pct"].to_numpy(dtype=float)
    stop = rows["total_return_pct"].to_numpy(dtype=float)
    stop_dd = np.abs(rows["max_drawdown_pct"].to_numpy(dtype=float))
    bh_dd = np.abs(rows["buy_hold_mdd_pct"].to_numpy(dtype=float))
    opportunity = np.maximum(0.0, bh - stop)
    drawdown_excess = np.maximum(0.0, stop_dd - bh_dd)
    opp_mean = float(opportunity.mean())
    dd_mean = float(drawdown_excess.mean())
    regularization = weights.lam * (
        ((float(k) - weights.k0) / weights.k_scale) ** 2
        + ((float(w) - weights.w0) / weights.w_scale) ** 2
    )
    j_value = weights.alpha * opp_mean + weights.beta * dd_mean + regularization
    return {
        "J": float(j_value),
        "opportunity_loss_pp": opp_mean,
        "drawdown_excess_pp": dd_mean,
        "regularization": float(regularization),
    }


def evaluate_partition(
    symbols: list[str],
    *,
    frames: dict[str, pd.DataFrame],
    start_date: str,
    end_date: str,
    k: float,
    w: float,
    weights: ObjectiveWeights = DEFAULT_WEIGHTS,
    slippage_bps: float = 0.0,
) -> tuple[dict[str, Any], pd.DataFrame]:
    """Evaluate one frozen (k, w) on a date partition."""
    selected = {symbol: (float(k), float(w)) for symbol in symbols}
    rows, _ = build_blend_pool(
        symbols,
        frames=frames,
        start_date=start_date,
        end_date=end_date,
        selected=selected,
        slippage_bps=slippage_bps,
    )
    if rows.empty:
        raise ValueError(
            f"No sleeves for {symbols} in {start_date}..{end_date}."
        )
    objective = objective_from_rows(rows, k, w, weights)
    objective.update(
        {
            "k": float(k),
            "w": float(w),
            "sleeves": int(len(rows)),
            "mean_return_pct": float(rows["total_return_pct"].mean()),
            "buy_hold_return_pct": float(rows["buy_hold_return_pct"].mean()),
            "mean_excess_pp": float(rows["excess_return_pct"].mean()),
            "max_drawdown_pct": float(rows["max_drawdown_pct"].mean()),
            "buy_hold_mdd_pct": float(rows["buy_hold_mdd_pct"].mean()),
            "triggers": int(rows["triggered"].sum()),
        }
    )
    return objective, rows


def _sigmoid(value: float) -> float:
    if value >= 0.0:
        z = math.exp(-value)
        return 1.0 / (1.0 + z)
    z = math.exp(value)
    return z / (1.0 + z)


def _inverse_sigmoid(prob: float) -> float:
    clipped = min(max(prob, 1e-12), 1.0 - 1e-12)
    return math.log(clipped / (1.0 - clipped))


def _to_uv(
    k: float, w: float, bounds: ContinuousSearchBounds
) -> tuple[float, float]:
    k_frac = (k - bounds.k_min) / (bounds.k_max - bounds.k_min)
    w_frac = (w - bounds.w_min) / (bounds.w_max - bounds.w_min)
    return _inverse_sigmoid(k_frac), _inverse_sigmoid(w_frac)


def _to_kw(
    u: float, v: float, bounds: ContinuousSearchBounds
) -> tuple[float, float]:
    k = bounds.k_min + (bounds.k_max - bounds.k_min) * _sigmoid(u)
    w = bounds.w_min + (bounds.w_max - bounds.w_min) * _sigmoid(v)
    return k, w


def nelder_mead_minimize(
    objective_fn: Callable[[float, float], dict[str, Any]],
    *,
    init_k: float = DEFAULT_INIT_K,
    init_w: float = DEFAULT_INIT_W,
    bounds: ContinuousSearchBounds = DEFAULT_CONTINUOUS_BOUNDS,
    max_iter: int = DEFAULT_MAX_ITER,
    epsilon: float = DEFAULT_EPSILON,
    x_tol: float = DEFAULT_X_TOL,
) -> dict[str, Any]:
    """Minimize a 2D (k, w) objective with bounded Nelder-Mead.

    The solver transforms k and w through logistic maps so every candidate
    stays strictly inside the configured bounds. ``objective_fn(k, w)`` must
    return a dict containing key ``J``.
    """
    bound_errors = bounds.validate()
    if bound_errors:
        raise ValueError("Invalid bounds: " + "; ".join(bound_errors))
    if not bounds.contains(init_k, init_w) and not (
        init_w in (bounds.w_min, bounds.w_max)
        and bounds.k_min < init_k < bounds.k_max
    ):
        raise ValueError(
            f"Initial point (k={init_k}, w={init_w}) is outside bounds."
        )
    if max_iter <= 0:
        raise ValueError("max_iter must be positive.")

    cache: dict[tuple[float, float], dict[str, Any]] = {}

    def evaluate_uv(u: float, v: float) -> float:
        k, w = _to_kw(u, v, bounds)
        key = (round(k, 12), round(w, 12))
        if key not in cache:
            result = objective_fn(k, w)
            if "J" not in result:
                raise ValueError("objective_fn must return a dict with 'J'.")
            cached = dict(result)
            cached["k"] = k
            cached["w"] = w
            cache[key] = cached
        return float(cache[key]["J"])

    u0, v0 = _to_uv(float(init_k), float(init_w), bounds)
    step = 0.5
    vertices: list[list[float]] = [
        [u0, v0],
        [u0 + step, v0],
        [u0, v0 + step],
    ]
    values = [evaluate_uv(*point) for point in vertices]
    history: list[dict[str, float]] = []
    converged = False
    prev_best_j: float | None = None
    iterations = 0
    for iteration in range(1, max_iter + 1):
        order = sorted(range(len(values)), key=lambda idx: values[idx])
        vertices = [vertices[idx] for idx in order]
        values = [values[idx] for idx in order]
        best_u, best_v = vertices[0]
        best_k, best_w = _to_kw(best_u, best_v, bounds)
        history.append(
            {"iteration": iteration, "k": best_k, "w": best_w, "J": values[0]}
        )
        spread = max(
            math.hypot(point[0] - best_u, point[1] - best_v)
            for point in vertices[1:]
        )
        if (
            prev_best_j is not None
            and abs(values[0] - prev_best_j) < epsilon
            and spread < x_tol
        ):
            converged = True
            break
        prev_best_j = values[0]
        iterations = iteration

        centroid = [
            (vertices[0][0] + vertices[1][0]) / 2.0,
            (vertices[0][1] + vertices[1][1]) / 2.0,
        ]
        worst = vertices[2]
        reflected = [
            centroid[0] + (centroid[0] - worst[0]),
            centroid[1] + (centroid[1] - worst[1]),
        ]
        reflected_val = evaluate_uv(*reflected)
        if reflected_val < values[0]:
            expanded = [
                centroid[0] + 2.0 * (reflected[0] - centroid[0]),
                centroid[1] + 2.0 * (reflected[1] - centroid[1]),
            ]
            expanded_val = evaluate_uv(*expanded)
            if expanded_val < reflected_val:
                vertices[2], values[2] = expanded, expanded_val
            else:
                vertices[2], values[2] = reflected, reflected_val
        elif reflected_val < values[1]:
            vertices[2], values[2] = reflected, reflected_val
        else:
            if reflected_val < values[2]:
                contracted = [
                    centroid[0] + 0.5 * (reflected[0] - centroid[0]),
                    centroid[1] + 0.5 * (reflected[1] - centroid[1]),
                ]
                target_val = reflected_val
            else:
                contracted = [
                    centroid[0] + 0.5 * (worst[0] - centroid[0]),
                    centroid[1] + 0.5 * (worst[1] - centroid[1]),
                ]
                target_val = values[2]
            contracted_val = evaluate_uv(*contracted)
            if contracted_val < target_val:
                vertices[2], values[2] = contracted, contracted_val
            else:
                for idx in (1, 2):
                    vertices[idx] = [
                        vertices[0][0] + 0.5 * (vertices[idx][0] - vertices[0][0]),
                        vertices[0][1] + 0.5 * (vertices[idx][1] - vertices[0][1]),
                    ]
                    values[idx] = evaluate_uv(*vertices[idx])

    order = sorted(range(len(values)), key=lambda idx: values[idx])
    best_point = vertices[order[0]]
    best_k, best_w = _to_kw(best_point[0], best_point[1], bounds)
    best_key = (round(best_k, 12), round(best_w, 12))
    best_result = cache[best_key]
    return {
        "k": float(best_k),
        "w": float(best_w),
        "J": float(best_result["J"]),
        "components": {
            key: float(value)
            for key, value in best_result.items()
            if key not in {"k", "w"}
        },
        "iterations": iterations,
        "evaluations": len(cache),
        "converged": converged,
        "history": history,
    }


def optimize_blend_on_calibration(
    symbols: list[str],
    *,
    frames: dict[str, pd.DataFrame],
    calibration_start: str,
    calibration_end: str,
    weights: ObjectiveWeights = DEFAULT_WEIGHTS,
    bounds: ContinuousSearchBounds = DEFAULT_CONTINUOUS_BOUNDS,
    init_k: float = DEFAULT_INIT_K,
    init_w: float = DEFAULT_INIT_W,
    max_iter: int = DEFAULT_MAX_ITER,
    epsilon: float = DEFAULT_EPSILON,
    slippage_bps: float = 0.0,
) -> dict[str, Any]:
    """Run the automated solver using calibration sleeves only."""

    def objective_fn(k: float, w: float) -> dict[str, Any]:
        result, _ = evaluate_partition(
            symbols,
            frames=frames,
            start_date=calibration_start,
            end_date=calibration_end,
            k=k,
            w=w,
            weights=weights,
            slippage_bps=slippage_bps,
        )
        return result

    return nelder_mead_minimize(
        objective_fn,
        init_k=init_k,
        init_w=init_w,
        bounds=bounds,
        max_iter=max_iter,
        epsilon=epsilon,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbol", default="MU")
    parser.add_argument("--alpha", type=float, default=DEFAULT_ALPHA)
    parser.add_argument("--beta", type=float, default=DEFAULT_BETA)
    parser.add_argument("--lam", type=float, default=DEFAULT_LAMBDA)
    parser.add_argument("--max-iter", type=int, default=DEFAULT_MAX_ITER)
    parser.add_argument("--epsilon", type=float, default=DEFAULT_EPSILON)
    parser.add_argument("--slippage-bps", type=float, default=0.0)
    parser.add_argument("--state", default="")
    parser.add_argument("--experiment-id", default="mu-blend-objective")
    parser.add_argument("--design-id", default="auto-objective-trial")
    parser.add_argument("--output-prefix", default="")
    args = parser.parse_args()

    split = DEFAULT_SPLIT
    errors = validate_split_protocol(split)
    if errors:
        print("Invalid split protocol: " + "; ".join(errors))
        return 1
    weights = ObjectiveWeights(alpha=args.alpha, beta=args.beta, lam=args.lam)
    weight_errors = weights.validate()
    if weight_errors:
        print("Invalid weights: " + "; ".join(weight_errors))
        return 1
    symbols = [args.symbol.upper()]
    frames, _ = fetch_alpaca_bars(
        symbols,
        split.train_start,
        "2026-12-29",
        warmup_days=425,
        save_parquet=False,
    )
    optimization = optimize_blend_on_calibration(
        symbols,
        frames=frames,
        calibration_start=split.train_start,
        calibration_end=split.train_end,
        weights=weights,
        max_iter=args.max_iter,
        epsilon=args.epsilon,
        slippage_bps=args.slippage_bps,
    )
    k, w = optimization["k"], optimization["w"]
    print(f"Weights: {weights.to_dict()}")
    print(
        f"Objective solver: converged={optimization['converged']} "
        f"iterations={optimization['iterations']} "
        f"evaluations={optimization['evaluations']} "
        f"J={optimization['J']:.4f}"
    )
    print(f"Selected: k={k:.6f}, w={w:.6f}")
    print("Calibration components:", json.dumps(optimization["components"]))

    val_metrics, val_rows = evaluate_partition(
        symbols,
        frames=frames,
        start_date=split.validation_start,
        end_date=split.validation_end,
        k=k,
        w=w,
        weights=weights,
        slippage_bps=args.slippage_bps,
    )
    gate = evaluate_validation_gate(
        {
            "mean_excess_pp": val_metrics["mean_excess_pp"],
            "mean_return_pct": val_metrics["mean_return_pct"],
        }
    )
    print(
        f"Validation: mean return={val_metrics['mean_return_pct']:+.3f}% "
        f"B&H={val_metrics['buy_hold_return_pct']:+.3f}% "
        f"excess={val_metrics['mean_excess_pp']:+.3f}pp "
        f"triggers={val_metrics['triggers']}/{val_metrics['sleeves']}"
    )
    print(
        f"Decision: {gate['decision']} "
        + ("; ".join(gate["reasons"]) if gate["reasons"] else "(passed)")
    )

    if args.state:
        record_continuous_fallback(
            args.state,
            experiment_id=args.experiment_id,
            design_id=args.design_id,
            split_name=split.name,
            k=k,
            w=w,
            metrics={
                "calibration_J": optimization["J"],
                "calibration_opportunity_loss_pp": optimization["components"].get(
                    "opportunity_loss_pp"
                ),
                "calibration_drawdown_excess_pp": optimization["components"].get(
                    "drawdown_excess_pp"
                ),
                "calibration_mean_pct": optimization["components"].get(
                    "mean_return_pct"
                ),
                "calibration_excess_pp": optimization["components"].get(
                    "mean_excess_pp"
                ),
                "validation_mean_pct": val_metrics["mean_return_pct"],
                "validation_excess_pp": val_metrics["mean_excess_pp"],
                "validation_triggers": val_metrics["triggers"],
                "iterations": optimization["iterations"],
                "evaluations": optimization["evaluations"],
                "converged": optimization["converged"],
            },
            notes="Automated Nelder-Mead minimization of J(k,w) on calibration only.",
        )
        record_validation_decision(
            args.state,
            experiment_id=args.experiment_id,
            metrics={
                "mean_excess_pp": val_metrics["mean_excess_pp"],
                "mean_return_pct": val_metrics["mean_return_pct"],
            },
            notes="Post-continuous-fallback validation gate.",
        )
    if args.output_prefix:
        prefix = Path(args.output_prefix)
        prefix.parent.mkdir(parents=True, exist_ok=True)
        val_rows.to_csv(
            prefix.with_name(prefix.name + "_validation.csv"), index=False
        )
        history = pd.DataFrame(optimization["history"])
        history.to_csv(
            prefix.with_name(prefix.name + "_history.csv"), index=False
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
