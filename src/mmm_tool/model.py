"""Build, fit and diagnose a Google Meridian MMM from a ``ModelConfig``. All Meridian calls live here."""

from __future__ import annotations

import os
from dataclasses import dataclass

os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")  # silence TensorFlow start-up noise

import pandas as pd
from meridian import backend, constants
from meridian.analysis.analyzer import Analyzer
from meridian.data.data_frame_input_data_builder import DataFrameInputDataBuilder
from meridian.data.input_data import InputData
from meridian.model.model import Meridian
from meridian.model.prior_distribution import PriorDistribution
from meridian.model.spec import ModelSpec

from mmm_tool.calibration import LiftTests, calibrated_prior
from mmm_tool.config import ModelConfig

MAX_RHAT = 1.2  # Meridian's own threshold for a converged parameter (Analyzer.rhat_summary)
TIME = "time"  # Meridian expects dates as "YYYY-MM-DD" strings


@dataclass
class Diagnostics:
    divergences: int
    max_rhat: float
    rhat_by_param: pd.DataFrame
    r_squared: float
    mape: float

    @property
    def converged(self) -> bool:
        return self.divergences == 0 and self.max_rhat < MAX_RHAT

    def print(self) -> None:
        print("\nConvergence by parameter:")
        print(self.rhat_by_param.to_string())
        print(
            f"\nDivergences: {self.divergences} | worst r_hat: {self.max_rhat:.3f} "
            f"| R-squared: {self.r_squared:.3f} | MAPE: {self.mape:.1%}"
        )
        if self.converged:
            print("Convergence: OK")
        else:
            print(
                f"Convergence: NOT OK (need 0 divergences and r_hat < {MAX_RHAT}). "
                "Do not trust the results yet: raise sampler.n_adapt/n_burnin/n_keep, "
                "reduce knots, or simplify the model (fewer or merged channels)."
            )


def build_input_data(config: ModelConfig, df: pd.DataFrame) -> InputData:
    """Convert the validated DataFrame into Meridian's ``InputData``."""
    df = df.copy()
    df[TIME] = df[config.date_column].dt.strftime("%Y-%m-%d")
    geo = {"geo_col": config.geo_column} if config.geo_column else {}

    builder = DataFrameInputDataBuilder(kpi_type=config.kpi_type)
    builder = builder.with_kpi(df, kpi_col=config.target_column, time_col=TIME, **geo)
    builder = builder.with_media(
        df,
        media_cols=config.media_columns,
        media_spend_cols=config.spend_columns,
        media_channels=config.channels,
        time_col=TIME,
        **geo,
    )
    if config.control_columns:
        builder = builder.with_controls(
            df, control_cols=config.control_columns, time_col=TIME, **geo
        )
    if config.geo_column:
        builder = builder.with_population(
            df.drop_duplicates(config.geo_column),
            population_col=config.population_column,
            geo_col=config.geo_column,
        )
    if config.revenue_per_kpi_column:
        builder = builder.with_revenue_per_kpi(
            df, revenue_per_kpi_col=config.revenue_per_kpi_column, time_col=TIME, **geo
        )
    return builder.build()


def build_spec(
    config: ModelConfig,
    n_periods: int,
    *,
    input_data: InputData | None = None,
    lift_tests: LiftTests | None = None,
) -> ModelSpec:
    kwargs = {
        "max_lag": config.adstock_max_lag,
        "adstock_decay_spec": config.adstock,
        "knots": config.resolve_knots(n_periods),
    }
    if lift_tests is not None:
        if input_data is None:
            raise ValueError("input_data is required to calibrate with lift tests")
        # Calibrated channels get experiment-based priors; others keep roi_prior or the default.
        kwargs["prior"] = calibrated_prior(config, input_data, lift_tests)
    elif config.roi_prior:
        # Same construction as Meridian's default roi_m: backend distribution, backend float dtype.
        kwargs["prior"] = PriorDistribution(
            roi_m=backend.tfd.LogNormal(
                backend.np_float_dtype(config.roi_prior.mu),
                backend.np_float_dtype(config.roi_prior.sigma),
                name=constants.ROI_M,
            )
        )
    return ModelSpec(**kwargs)


def fit(
    config: ModelConfig,
    df: pd.DataFrame,
    *,
    quick: bool = False,
    lift_tests: LiftTests | None = None,
) -> Meridian:
    """Build and fit the model on the full dataset, calibrated with ``lift_tests`` if given.

    ``quick`` uses very few samples to check the pipeline runs; its results are not reliable.
    """
    data = build_input_data(config, df)
    n_periods = df[config.date_column].nunique()
    spec = build_spec(config, n_periods, input_data=data, lift_tests=lift_tests)
    if lift_tests is not None:
        print(f"Calibrating ROI priors with lift tests for: {', '.join(lift_tests.channels)}")
    mmm = Meridian(input_data=data, model_spec=spec)

    s = config.sampler
    if quick:
        kwargs = {"n_chains": 2, "n_adapt": 200, "n_burnin": 200, "n_keep": 200}
        n_prior = 200
    else:
        kwargs = {
            "n_chains": s.chains,
            "n_adapt": s.n_adapt,
            "n_burnin": s.n_burnin,
            "n_keep": s.n_keep,
        }
        n_prior = 500
    print(f"\nFitting Meridian ({spec.knots} knots, {config.adstock} adstock) with {kwargs} ...")
    mmm.sample_prior(n_prior, seed=s.seed)
    mmm.sample_posterior(seed=s.seed, **kwargs)
    return mmm


def diagnose(mmm: Meridian) -> Diagnostics:
    """Check convergence (divergences, r-hat) and goodness of fit."""
    analyzer = Analyzer(mmm)
    rhat = analyzer.rhat_summary(bad_rhat_threshold=MAX_RHAT)
    rhat_table = rhat.set_index("param")[["n_params", "avg_r_hat", "max_r_hat"]].round(3)
    accuracy = analyzer.predictive_accuracy().value.to_pandas().iloc[:, 0]
    divergences = int(mmm.inference_data.sample_stats["diverging"].sum())
    return Diagnostics(
        divergences=divergences,
        max_rhat=float(rhat["max_r_hat"].max()),
        rhat_by_param=rhat_table,
        r_squared=float(accuracy["R_Squared"]),
        mape=float(accuracy["MAPE"]),
    )
