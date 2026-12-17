"""Turn a fitted Meridian model into tables, plots, an HTML report and saved model files."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # write plots to files, never open windows

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from meridian.analysis.analyzer import Analyzer
from meridian.analysis.summarizer import Summarizer
from meridian.model.model import Meridian, save_mmm

from mmm_tool.config import ModelConfig
from mmm_tool.model import Diagnostics

CONFIDENCE = 0.94
ALL_CHANNELS = "All Channels"  # Meridian's name for the total row


def channel_table(mmm: Meridian) -> pd.DataFrame:
    """Spend, incremental outcome, shares, ROI (with credible interval), marginal ROI and cost per incremental KPI per channel."""
    metrics = Analyzer(mmm).summary_metrics(confidence_level=CONFIDENCE, include_prior=False)
    post = metrics.sel(distribution="posterior")

    def stat(var: str, metric: str = "mean") -> pd.Series:
        return post[var].sel(metric=metric).to_series()

    table = pd.DataFrame(
        {
            "spend": metrics["spend"].to_series(),
            "share_of_spend": metrics["pct_of_spend"].to_series() / 100,
            "incremental_outcome": stat("incremental_outcome"),
            "share_of_total_outcome": stat("pct_of_contribution") / 100,
            "roi_mean": stat("roi"),
            "roi_ci_lower": stat("roi", "ci_lo"),
            "roi_ci_upper": stat("roi", "ci_hi"),
            "marginal_roi": stat("mroi"),
            "cost_per_incremental_kpi": stat("cpik"),
        }
    )
    channels = table.drop(index=ALL_CHANNELS).sort_values("incremental_outcome", ascending=False)
    channels.insert(
        4,
        "share_of_media_outcome",
        channels["incremental_outcome"] / channels["incremental_outcome"].sum(),
    )
    total = table.loc[[ALL_CHANNELS]].assign(share_of_media_outcome=1.0)
    out = pd.concat([channels, total[channels.columns]])
    out.index.name = "channel"
    return out


def plot_model_fit(mmm: Meridian, path: Path) -> None:
    fit = Analyzer(mmm).expected_vs_actual_data(aggregate_geos=True, confidence_level=CONFIDENCE)
    fit = fit.isel(evaluation_set=0)
    dates = pd.to_datetime(fit["time"].values)

    fig, ax = plt.subplots(figsize=(11, 4.5))
    ax.fill_between(
        dates,
        fit["expected"].sel(metric="ci_lo"),
        fit["expected"].sel(metric="ci_hi"),
        alpha=0.25,
        color="C0",
        linewidth=0,
    )
    ax.plot(dates, fit["expected"].sel(metric="mean"), color="C0", label="Predicted")
    ax.plot(
        dates, fit["baseline"].sel(metric="mean"), color="C2", ls="--", label="Baseline (no media)"
    )
    ax.plot(dates, fit["actual"], color="black", lw=1.2, label="Actual")
    ax.set(title=f"Model fit: predicted vs actual ({CONFIDENCE:.0%} interval)", ylabel="Outcome")
    ax.legend(loc="upper left", frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(path, dpi=120)
    plt.close(fig)


def plot_roi(table: pd.DataFrame, path: Path) -> None:
    roi = table.drop(index=ALL_CHANNELS).sort_values("roi_mean")
    lower = roi["roi_mean"] - roi["roi_ci_lower"]
    upper = roi["roi_ci_upper"] - roi["roi_mean"]

    fig, ax = plt.subplots(figsize=(8, 0.6 * len(roi) + 1.6))
    y = np.arange(len(roi))
    ax.barh(y, roi["roi_mean"], color="C0", alpha=0.8)
    ax.errorbar(roi["roi_mean"], y, xerr=[lower, upper], fmt="none", ecolor="black", capsize=4)
    ax.axvline(1, color="grey", ls=":", lw=1)
    ax.set_yticks(y, roi.index)
    ax.set(
        title=f"ROI by channel (mean, {CONFIDENCE:.0%} interval)", xlabel="Return per unit of spend"
    )
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(path, dpi=120)
    plt.close(fig)


def write_outputs(
    mmm: Meridian, df: pd.DataFrame, config: ModelConfig, diagnostics: Diagnostics, *, quick: bool
) -> Path:
    """Write everything for one run into a timestamped folder and return its path."""
    run_dir = config.output_dir / datetime.now().strftime("run_%Y%m%d_%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)

    table = channel_table(mmm)
    table.to_csv(run_dir / "channels.csv")
    diagnostics.rhat_by_param.to_csv(run_dir / "convergence.csv")
    plot_model_fit(mmm, run_dir / "model_fit.png")
    plot_roi(table, run_dir / "roi.png")

    try:
        Summarizer(mmm).output_model_results_summary("meridian_report.html", str(run_dir))
    except Exception as err:  # the HTML report is a bonus; never lose a finished fit over it
        print(f"Warning: Meridian HTML report failed ({type(err).__name__}: {err})")

    mmm.inference_data.to_netcdf(run_dir / "posterior.nc")
    # Pickle, as Meridian saves models. Loading a pickle can run code: only load files you made.
    save_mmm(mmm, str(run_dir / "model.pkl"))

    dates = df[config.date_column]
    meta = {
        "engine": "google-meridian",
        "data_path": str(config.data_path),
        "periods": int(dates.nunique()),
        "geos": int(df[config.geo_column].nunique()) if config.geo_column else 1,
        "date_range": [str(dates.min().date()), str(dates.max().date())],
        "channels": config.channels,
        "controls": config.control_columns,
        "kpi_type": config.kpi_type,
        "adstock": config.adstock,
        "adstock_max_lag": config.adstock_max_lag,
        "knots": mmm.model_spec.knots,
        "quick_mode": quick,
        "converged": diagnostics.converged,
        "divergences": diagnostics.divergences,
        "max_rhat": diagnostics.max_rhat,
        "r_squared": diagnostics.r_squared,
        "mape": diagnostics.mape,
    }
    (run_dir / "run_info.json").write_text(json.dumps(meta, indent=2))

    print("\nChannel results (outcome in target units; ROI = incremental outcome per unit spend):")
    print(table.round(3).to_string())
    return run_dir
