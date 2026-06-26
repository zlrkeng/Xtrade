"""Bayesian Online Changepoint Detection (Adams & MacKay, 2007).

Pure **numpy/scipy** — NO ML frameworks (honors the lean mandate). A causal,
online regime-change detector: at each bar it returns P(run-length = 0 | data),
i.e. the posterior probability that a changepoint *just occurred* — our
"severity score" regime filter (the principled replacement for the crude
Efficiency-Ratio gate that sank kama_bbands_v2).

Model: returns within a run are i.i.d. Gaussian with unknown mean & variance, a
**Normal-Gamma** conjugate prior ⇒ **Student-t** posterior predictive. Constant
hazard H = 1/λ (memoryless geometric run-length prior).
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.special import gammaln


def _student_t_logpdf(x, mu, kappa, alpha, beta):
    """Log posterior-predictive (Student-t) of a Normal-Gamma run, vectorised over runs."""
    df = 2.0 * alpha
    scale2 = beta * (kappa + 1.0) / (alpha * kappa)
    z2 = (x - mu) ** 2
    return (
        gammaln((df + 1.0) / 2.0) - gammaln(df / 2.0)
        - 0.5 * np.log(df * np.pi * scale2)
        - (df + 1.0) / 2.0 * np.log1p(z2 / (df * scale2))
    )


def changepoint_score(close: pd.Series, hazard_lambda: float = 250.0,
                      short_window: int = 21, scale: float = 100.0,
                      mu0: float = 0.0, kappa0: float = 1.0,
                      alpha0: float = 1.0, beta0: float = 1.0) -> pd.Series:
    """Regime-change severity in [0,1] = posterior mass P(run-length <= short_window).

    NOTE: P(r_t = 0) is uninformative under a constant hazard (it equals 1/lambda
    by construction). The useful signal is the run-length posterior collapsing
    onto SHORT runs after a break — so we return P(r_t <= ``short_window``), which
    spikes toward 1 just after a changepoint and decays as the new regime
    persists. ``close`` → arithmetic returns ×``scale`` (percent units). Fully
    causal: bar t uses only data up to t.
    """
    rets = (close.pct_change().fillna(0.0).to_numpy(dtype=float)) * scale
    T = rets.size
    H = 1.0 / hazard_lambda
    cp = np.zeros(T)

    # run-length posterior R[r] = P(r_t = r | x_{1:t}); start certain at r=0
    R = np.array([1.0])
    mu = np.array([mu0]); kappa = np.array([kappa0])
    alpha = np.array([alpha0]); beta = np.array([beta0])

    for t in range(T):
        x = rets[t]
        pred = np.exp(_student_t_logpdf(x, mu, kappa, alpha, beta))

        growth = R * pred * (1.0 - H)          # r -> r+1
        cp_mass = float(np.sum(R * pred * H))   # collapse to r = 0

        newR = np.empty(R.size + 1)
        newR[0] = cp_mass
        newR[1:] = growth
        s = newR.sum()
        if not np.isfinite(s) or s <= 0.0:      # numerical guard
            newR = np.zeros_like(newR); newR[0] = 1.0; s = 1.0
        R = newR / s
        cp[t] = float(R[: short_window + 1].sum())   # P(run-length <= short_window)

        # Normal-Gamma update: index 0 = fresh run (prior), indices 1.. = updated
        n_mu = np.empty(mu.size + 1); n_kappa = np.empty_like(n_mu)
        n_alpha = np.empty_like(n_mu); n_beta = np.empty_like(n_mu)
        n_mu[0] = mu0; n_kappa[0] = kappa0; n_alpha[0] = alpha0; n_beta[0] = beta0
        n_kappa[1:] = kappa + 1.0
        n_mu[1:] = (kappa * mu + x) / (kappa + 1.0)
        n_alpha[1:] = alpha + 0.5
        n_beta[1:] = beta + (kappa * (x - mu) ** 2) / (2.0 * (kappa + 1.0))
        mu, kappa, alpha, beta = n_mu, n_kappa, n_alpha, n_beta

    return pd.Series(cp, index=close.index, name="cp_prob")
