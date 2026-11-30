import numpy as np

from finance.impact import optimal_participation, participation_tradeoff


def test_closed_form_matches_grid_minimum():
    q, k, sigma = 0.05, 0.6, 0.02
    for lam in (1.0, 2.0):
        grid = participation_tradeoff(q, sigma, k, lam, rhos=np.linspace(0.01, 0.9, 8901))
        best = float(grid.loc[grid["objective_bps"].idxmin(), "rho"])
        assert abs(best - lam * np.sqrt(q / 3) / k) < 2e-4


def test_faster_and_larger_orders_raise_participation():
    assert optimal_participation(0.05, 0.6, 2.0) > optimal_participation(0.05, 0.6, 1.0)
    assert optimal_participation(0.2, 0.6, 1.0) > optimal_participation(0.02, 0.6, 1.0)


def test_bounds_and_bad_input():
    assert optimal_participation(1e-6, 0.6, 1.0) == 0.05
    assert optimal_participation(5.0, 0.6, 2.0) == 0.50
    assert np.isnan(optimal_participation(float("nan"), 0.6, 1.0))
    assert np.isnan(optimal_participation(0.1, 0.0, 1.0))
