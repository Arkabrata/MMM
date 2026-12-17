"""Turn a fitted model into tables, plots and a saved model file."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # write plots to files, never open windows

import matplotlib.pyplot as plt
import pandas as pd
from pymc_marketing.mmm.mmm import MMM

from mmm_tool.config import ModelConfig
from mmm_tool.model import Diagnostics


def channel_table(mmm: MMM, df: pd.DataFrame, config: ModelConfig) -> pd.DataFrame:
    """Spend, contribution, shares and incremental ROAS per channel over the whole period."""
    contrib = mmm.idata["posterior"]["channel_contribution_original_scale"].sum("date")
    contrib_mean = contrib.mean(("chain", "draw")).to_series()
    spend = df[config.channel_columns].sum()

    roas = mmm.summary.roas(frequency="all_time", method="incremental", hdi_probs=[0.94])
    roas = roas.set_index("channel")
    lower = next(c for c in roas.columns if c.endswith("lower"))
    upper = next(c for c in roas.columns if c.endswith("upper"))

    table = pd.DataFrame(
        {
            "spend": spend,
            "share_of_spend": spend / spend.sum(),
            "contribution": contrib_mean,
            "share_of_media_contribution": contrib_mean / contrib_mean.sum(),
            "roas_mean": roas["mean"],
            "roas_94_lower": roas[lower],
            "roas_94_upper": roas[upper],
        }
    )
    table.index.name = "channel"
    return table.sort_values("contribution", ascending=False)


def save_plots(mmm: MMM, out: Path) -> list[Path]:
    paths = []

    fig, _ = mmm.plot.diagnostics.posterior_predictive(hdi_prob=0.94)
    fig.suptitle("Model fit: predicted vs observed")
    paths.append(out / "model_fit.png")
    fig.savefig(paths[-1], bbox_inches="tight", dpi=120)

    fig, _ = mmm.plot.decomposition.contributions_over_time(
        include=["channels", "controls", "baseline", "seasonality"], hdi_prob=0.94
    )
    fig.suptitle("Contributions over time")
    paths.append(out / "contributions_over_time.png")
    fig.savefig(paths[-1], bbox_inches="tight", dpi=120)

    plt.close("all")
    return paths


def write_outputs(
    mmm: MMM, df: pd.DataFrame, config: ModelConfig, diagnostics: Diagnostics, *, quick: bool
) -> Path:
    """Write everything for one run into a timestamped folder and return its path."""
    run_dir = config.output_dir / datetime.now().strftime("run_%Y%m%d_%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)

    table = channel_table(mmm, df, config)
    table.to_csv(run_dir / "channels.csv")
    diagnostics.summary.to_csv(run_dir / "parameters.csv")
    save_plots(mmm, run_dir)
    mmm.save(str(run_dir / "model.nc"), engine="h5netcdf")

    meta = {
        "data_path": str(config.data_path),
        "rows": len(df),
        "date_range": [
            str(df[config.date_column].min().date()),
            str(df[config.date_column].max().date()),
        ],
        "channels": config.channel_columns,
        "controls": config.control_columns,
        "adstock": config.adstock,
        "saturation": config.saturation,
        "quick_mode": quick,
        "converged": diagnostics.converged,
        "divergences": diagnostics.divergences,
        "max_rhat": diagnostics.max_rhat,
        "min_ess": diagnostics.min_ess,
    }
    (run_dir / "run_info.json").write_text(json.dumps(meta, indent=2))

    print("\nChannel results (contribution in target units; ROAS = contribution per unit spend):")
    print(table.round(3).to_string())
    return run_dir
