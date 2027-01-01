"""Tests for the calibration-only linear-blend objective and solver."""

from __future__ import annotations

import pandas as pd
import pytest

from research.strategies.intraday_blend_objective import (
    ObjectiveWeights,
    nelder_mead_minimize,
    objective_from_rows,
)


def _rows() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "total_return_pct": [5.0, -10.0, 20.0],
            "buy_hold_return_pct": [12.0, -8.0, 15.0],
            "max_drawdown_pct": [-12.0, -18.0, -10.0],
            "buy_hold_mdd_pct": [-10.0, -15.0, -10.0],
        }
    )


def test_objective_penalizes_opportunity_and_drawdown_excess():
    weights = ObjectiveWeights(alpha=0.6, beta=0.4, lam=0.0)
    result = objective_from_rows(_rows(), k=9.0, w=0.5, weights=weights)
    # opportunity_loss = mean([7, 2, 0]) = 3.0
    # drawdown_excess = mean([2, 3, 0]) = 5/3
    assert result["opportunity_loss_pp"] == pytest.approx(3.0)
    assert result["drawdown_excess_pp"] == pytest.approx(5.0 / 3.0)
    assert result["J"] == pytest.approx(0.6 * 3.0 + 0.4 * 5.0 / 3.0)


def test_regularization_anchors_parameters_to_prior():
    weights = ObjectiveWeights(alpha=1.0, beta=0.0, lam=0.01)
    at_prior = objective_from_rows(_rows(), k=9.0, w=0.5, weights=weights)
    shifted = objective_from_rows(_rows(), k=13.0, w=1.0, weights=weights)
    expected_reg = 0.01 * (((13.0 - 9.0) / 4.0) ** 2 + ((1.0 - 0.5) / 0.5) ** 2)
    assert at_prior["regularization"] == pytest.approx(0.0)
    assert shifted["regularization"] == pytest.approx(expected_reg)
    assert shifted["J"] > at_prior["J"]


def test_invalid_weights_are_rejected():
    with pytest.raises(ValueError, match="Invalid objective weights"):
        objective_from_rows(
            _rows(),
            k=9.0,
            w=0.5,
            weights=ObjectiveWeights(alpha=0.0, beta=0.0),
        )


def test_nelder_mead_converges_on_quadratic_inside_bounds():
    def objective(k: float, w: float) -> dict[str, float]:
        return {"J": (k - 9.0) ** 2 + (w - 0.4) ** 2}

    result = nelder_mead_minimize(
        objective,
        init_k=8.0,
        init_w=0.5,
        max_iter=200,
    )
    assert result["converged"] is True
    assert result["k"] == pytest.approx(9.0, abs=0.15)
    assert result["w"] == pytest.approx(0.4, abs=0.05)
    assert 4.0 < result["k"] < 12.0
    assert 0.0 <= result["w"] <= 1.0
