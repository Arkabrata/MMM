"""Lift-test calibration: turn incrementality experiment results into ROI priors.

A lift test (geo holdout, conversion lift study, matched-market test...) measures a channel's incremental return directly. Meridian's ``CalibrationBuilder`` converts each result into a calibrated ROI prior, adjusting for differences between the test and the modelled period (spend level, how recent the test was, and carryover the test window did not capture). The model then weighs that prior against the observational data.

Lift-test CSV, one row per experiment:

    channel      channel name, as in spend_columns
    start_date   first day of the test (YYYY-MM-DD)
    end_date     last day of the test
    and EITHER
      roi, roi_se                                  measured ROI and its standard error
    OR
      incremental_outcome, incremental_outcome_se  measured lift in outcome units
    optional:
    spend        channel spend during the test (default: summed from the data, which then must cover the test window)
    kpi_type     revenue (default) or non_revenue (then roi is incremental KPI per unit spend)
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from mmm_tool.config import ModelConfig

REQUIRED = ["channel", "start_date", "end_date"]
KPI_TYPES = ("revenue", "non_revenue")


class CalibrationError(ValueError):
    """Raised when lift-test data cannot be used."""


@dataclass
class LiftTests:
    table: pd.DataFrame  # one row per experiment, with roi, roi_se, spend filled in

    @property
    def channels(self) -> list[str]:
        return sorted(self.table["channel"].unique())

    def print(self) -> None:
        print(f"Lift tests: {len(self.table)} experiment(s) for {', '.join(self.channels)}")
        cols = ["channel", "start_date", "end_date", "roi", "roi_se", "spend"]
        print(self.table[cols].to_string(index=False))


def load_lift_tests(path: Path, config: ModelConfig, df: pd.DataFrame) -> LiftTests:
    """Read and validate a lift-test CSV against the config and model data."""
    if not path.exists():
        raise CalibrationError(f"Lift-test file not found: {path}")
    tests = pd.read_csv(path)
    if tests.empty:
        raise CalibrationError(f"{path.name} has no rows")

    missing = [c for c in REQUIRED if c not in tests.columns]
    if missing:
        raise CalibrationError(f"{path.name} is missing columns: {missing}")
    has_roi = {"roi", "roi_se"} <= set(tests.columns)
    has_lift = {"incremental_outcome", "incremental_outcome_se"} <= set(tests.columns)
    if not has_roi and not has_lift:
        raise CalibrationError(
            f"{path.name} needs either roi + roi_se, or incremental_outcome + "
            "incremental_outcome_se columns"
        )

    unknown = sorted(set(tests["channel"]) - set(config.channels))
    if unknown:
        raise CalibrationError(
            f"Lift tests for unknown channels {unknown}. Channels: {config.channels}"
        )

    try:
        tests["start_date"] = pd.to_datetime(tests["start_date"])
        tests["end_date"] = pd.to_datetime(tests["end_date"])
    except (ValueError, TypeError) as err:
        raise CalibrationError(f"Could not parse lift-test dates: {err}") from err
    bad_dates = tests[tests["end_date"] < tests["start_date"]]
    if not bad_dates.empty:
        raise CalibrationError(f"end_date before start_date in rows {bad_dates.index.tolist()}")

    if "kpi_type" not in tests.columns:
        tests["kpi_type"] = "revenue"
    tests["kpi_type"] = tests["kpi_type"].fillna("revenue")
    bad_kpi = sorted(set(tests["kpi_type"]) - set(KPI_TYPES))
    if bad_kpi:
        raise CalibrationError(f"kpi_type must be one of {KPI_TYPES}, got {bad_kpi}")
    if config.kpi_type == "non_revenue" and not config.revenue_per_kpi_column:
        raise CalibrationError(
            "Lift-test calibration works on the revenue scale: use kpi_type 'revenue', or set "
            "revenue_per_kpi_column for a non-revenue KPI"
        )
    if (tests["kpi_type"] == "non_revenue").any() and config.kpi_type == "revenue":
        raise CalibrationError(
            "non_revenue lift tests need a non-revenue model with revenue_per_kpi_column, so the "
            "result can be converted to revenue"
        )

    tests["spend"] = _test_spend(tests, config, df)

    if has_roi:
        roi, roi_se = tests["roi"], tests["roi_se"]
    else:
        roi = tests["incremental_outcome"] / tests["spend"]
        roi_se = tests["incremental_outcome_se"] / tests["spend"]
    if has_roi and has_lift:  # prefer explicit ROI, fall back to lift per row
        roi = roi.fillna(tests["incremental_outcome"] / tests["spend"])
        roi_se = roi_se.fillna(tests["incremental_outcome_se"] / tests["spend"])
    tests["roi"], tests["roi_se"] = roi.astype(float), roi_se.astype(float)

    if tests[["roi", "roi_se"]].isna().any().any():
        raise CalibrationError(
            "Every lift test needs an ROI (or incremental outcome) and a standard error"
        )
    if (tests["roi_se"] <= 0).any():
        raise CalibrationError("Standard errors must be positive")
    significant_negative = tests[tests["roi"] + 1.96 * tests["roi_se"] < 0]
    if not significant_negative.empty:
        raise CalibrationError(
            "Lift tests with a significantly negative result cannot be used as ROI priors "
            f"(rows {significant_negative.index.tolist()}). Check them, or drop them."
        )

    cols = ["channel", "start_date", "end_date", "roi", "roi_se", "spend", "kpi_type"]
    return LiftTests(table=tests[cols].reset_index(drop=True))


def _test_spend(tests: pd.DataFrame, config: ModelConfig, df: pd.DataFrame) -> pd.Series:
    """Spend during each test: from the CSV if given, otherwise summed from the model data."""
    given = (
        tests["spend"] if "spend" in tests.columns else pd.Series(index=tests.index, dtype=float)
    )
    dates = df[config.date_column]
    spend = []
    for i, row in tests.iterrows():
        if pd.notna(given.get(i)):
            value = float(given[i])
        else:
            if row["start_date"] < dates.min() or row["end_date"] > dates.max():
                raise CalibrationError(
                    f"Lift test {i} ({row['channel']}, {row['start_date'].date()} to "
                    f"{row['end_date'].date()}) is outside the data, so its spend cannot be "
                    "computed. Add a spend column to the lift-test file."
                )
            window = (dates >= row["start_date"]) & (dates <= row["end_date"])
            spend_col = config.spend_columns[config.channels.index(row["channel"])]
            value = float(df.loc[window, spend_col].sum())
        if value <= 0:
            raise CalibrationError(f"Lift test {i} ({row['channel']}) has no spend during the test")
        spend.append(value)
    return pd.Series(spend, index=tests.index)


def calibrated_prior(config: ModelConfig, input_data, tests: LiftTests):
    """Build Meridian ROI priors with the lift tests applied (other channels keep the configured or default prior)."""
    from meridian import backend, constants
    from meridian.model.calibration.prior_builder import CalibrationBuilder
    from meridian.model.prior_distribution import PriorDistribution

    custom = None
    if config.roi_prior:
        custom = backend.tfd.LogNormal(
            backend.np_float_dtype(config.roi_prior.mu),
            backend.np_float_dtype(config.roi_prior.sigma),
            name=constants.ROI_M,
        )
    builder = CalibrationBuilder(
        input_data,
        custom_prior=custom,
        adstock_decay_spec=config.adstock,
        max_lag=config.adstock_max_lag,
    )
    for channel, group in tests.table.groupby("channel"):
        try:
            builder = builder.with_incrementality_experiment_result(
                channel,
                point_estimates=group["roi"].tolist(),
                standard_errors=group["roi_se"].tolist(),
                experiment_kpi_types=group["kpi_type"].tolist(),  # "revenue" / "non_revenue"
                experiment_total_spends=group["spend"].tolist(),
                experiment_start_dates=group["start_date"].dt.strftime("%Y-%m-%d").tolist(),
                experiment_end_dates=group["end_date"].dt.strftime("%Y-%m-%d").tolist(),
            )
        except (ValueError, TypeError) as err:
            raise CalibrationError(
                f"Lift tests for '{channel}' were rejected by Meridian: {err}"
            ) from err
    return PriorDistribution(roi_m=builder.build().roi_m)


def calibration_table(mmm) -> pd.DataFrame | None:
    """Raw vs adjusted experiment results, read back from a fitted model's calibrated prior."""
    from meridian.model.calibration.base import CalibratedDistribution

    dist = mmm.model_spec.prior.roi_m
    while hasattr(dist, "distribution") and not isinstance(dist, CalibratedDistribution):
        dist = dist.distribution
    if not isinstance(dist, CalibratedDistribution):
        return None
    rows = []
    for output in dist.calibration_outputs:
        if output is None:
            continue
        for exp in output.experiments:
            rows.append(
                {
                    "channel": output.channel_name,
                    "test_roi": exp.raw_experiment_result.point_estimate,
                    "test_roi_se": float(exp.raw_experiment_result.standard_error),
                    "adjusted_roi": float(exp.adjusted_experiment_result.point_estimate),
                    "adjusted_roi_se": float(exp.adjusted_experiment_result.standard_error),
                }
            )
    return pd.DataFrame(rows) if rows else None
