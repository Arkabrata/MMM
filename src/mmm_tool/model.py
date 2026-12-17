"""Build, fit and diagnose an MMM from a ``ModelConfig``. All pymc-marketing calls live here."""

from __future__ import annotations

from dataclasses import dataclass

import arviz as az
import pandas as pd
import xarray as xr
from pymc_extras.prior import Prior
from pymc_marketing.mmm import (
    DelayedAdstock,
    GeometricAdstock,
    HillSaturation,
    LogisticSaturation,
    MichaelisMentenSaturation,
    TanhSaturation,
    WeibullCDFAdstock,
    WeibullPDFAdstock,
)
from pymc_marketing.mmm.mmm import MMM

from mmm_tool.config import ModelConfig

ADSTOCKS = {
    "geometric": GeometricAdstock,
    "delayed": DelayedAdstock,
    "weibull_pdf": WeibullPDFAdstock,
    "weibull_cdf": WeibullCDFAdstock,
}
SATURATIONS = {
    "logistic": LogisticSaturation,
    "hill": HillSaturation,
    "michaelis_menten": MichaelisMentenSaturation,
    "tanh": TanhSaturation,
}
MAX_RHAT = 1.01
MIN_ESS = 400


@dataclass
class Diagnostics:
    divergences: int
    max_rhat: float
    min_ess: float
    summary: pd.DataFrame

    @property
    def converged(self) -> bool:
        return self.divergences == 0 and self.max_rhat <= MAX_RHAT and self.min_ess >= MIN_ESS

    def print(self) -> None:
        print("\nParameter summary:")
        print(self.summary.to_string())
        print(
            f"\nDivergences: {self.divergences} | worst r_hat: {self.max_rhat:.3f} "
            f"| lowest ESS: {self.min_ess:.0f}"
        )
        if self.converged:
            print("Convergence: OK")
        else:
            print(
                f"Convergence: NOT OK (need 0 divergences, r_hat <= {MAX_RHAT}, ESS >= {MIN_ESS}). "
                "Do not trust the results yet: raise sampler.tune/draws or target_accept, "
                "or simplify the model (fewer or merged channels)."
            )


def build_mmm(config: ModelConfig, X: pd.DataFrame) -> MMM:
    """Create the MMM object.

    If the saturation curve has a ``beta`` (maximum effect) parameter, its prior is scaled by each channel's share of spend, so big-budget channels may have bigger effects a priori. This is the setting pymc-marketing recommends and it avoids most divergences.
    """
    adstock = ADSTOCKS[config.adstock](l_max=config.adstock_max_lag)
    saturation = SATURATIONS[config.saturation]()

    model_config = {}
    if "beta" in saturation.default_priors:
        spend = X[config.channel_columns].sum()
        sigma = len(config.channel_columns) * spend / spend.sum()
        model_config["saturation_beta"] = Prior(
            "HalfNormal",
            sigma=xr.DataArray(
                sigma.to_numpy(), dims=("channel",), coords={"channel": config.channel_columns}
            ),
            dims="channel",
        )

    mmm = MMM(
        date_column=config.date_column,
        channel_columns=config.channel_columns,
        control_columns=config.control_columns or None,
        adstock=adstock,
        saturation=saturation,
        yearly_seasonality=config.yearly_seasonality or None,
        model_config=model_config,
        sampler_config={"progressbar": True},
    )
    mmm.plot_suite = "new"
    return mmm


def fit(config: ModelConfig, df: pd.DataFrame, *, quick: bool = False) -> MMM:
    """Build and fit the model on the full dataset, then sample the posterior predictive.

    ``quick`` uses very few samples to check the pipeline runs; its results are not reliable.
    """
    X = df.drop(columns=[config.target_column])
    y = df[config.target_column]
    mmm = build_mmm(config, X)

    # Build first so contributions are also recorded in the target's original units.
    mmm.build_model(X, y)
    contribution_vars = ["channel_contribution", "intercept_contribution", "y"]
    if config.control_columns:
        contribution_vars.append("control_contribution")
    if config.yearly_seasonality:
        contribution_vars.append("yearly_seasonality_contribution")
    mmm.add_original_scale_contribution_variable(var=contribution_vars)

    s = config.sampler
    if quick:
        kwargs = {"chains": 2, "tune": 200, "draws": 200}
    else:
        kwargs = {
            "chains": s.chains,
            "tune": s.tune,
            "draws": s.draws,
            "target_accept": s.target_accept,
        }
    print(f"\nFitting on {len(df)} rows with {kwargs} ...")
    mmm.fit(X=X, y=y, random_seed=s.random_seed, **kwargs)
    mmm.sample_posterior_predictive(X=X, random_seed=s.random_seed)
    return mmm


def diagnose(mmm: MMM) -> Diagnostics:
    """Check MCMC convergence on the media parameters and noise."""
    var_names = [f"adstock_{p}" for p in mmm.adstock.default_priors]
    var_names += [f"saturation_{p}" for p in mmm.saturation.default_priors]
    var_names.append("y_sigma")
    summary = az.summary(mmm.fit_result, var_names=var_names)
    return Diagnostics(
        divergences=int(mmm.idata["sample_stats"]["diverging"].sum()),
        max_rhat=float(summary["r_hat"].astype(float).max()),
        min_ess=float(summary["ess_bulk"].astype(float).min()),
        summary=summary,
    )
