"""Budget optimisation on a fitted model, using Meridian's ``BudgetOptimizer``.

Two scenarios:
- Fixed budget: split a total budget (default: historical spend) to maximise incremental outcome.
- Flexible budget: spend as much as keeps overall ROI (or marginal ROI) at or above a target.

Each channel's spend is kept within bounds expressed as fractions of its historical spend, e.g. ``lower=0.3, upper=0.5`` allows 70% to 150% of current spend. Meridian keeps each channel's flighting pattern (how spend is spread over weeks and geos) and cost per media unit fixed; only the total per channel changes.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
from meridian.analysis.optimizer import BudgetOptimizer, OptimizationResults
from meridian.model.model import Meridian, load_mmm

CONFIDENCE = 0.94
DEFAULT_BOUND = 0.3  # +/- 30% of historical spend per channel unless told otherwise


class OptimizeError(ValueError):
    """Raised for invalid optimisation settings."""


@dataclass
class Bounds:
    """Allowed spend change per channel, as fractions of historical spend."""

    lower: float = DEFAULT_BOUND  # max decrease, 0..1 (1 = channel may be switched off)
    upper: float = DEFAULT_BOUND  # max increase, >= 0

    def validate(self, channel: str = "") -> None:
        where = f" for '{channel}'" if channel else ""
        if not 0 <= self.lower <= 1:
            raise OptimizeError(f"Max decrease{where} must be between 0 and 1, got {self.lower}")
        if self.upper < 0:
            raise OptimizeError(f"Max increase{where} must be >= 0, got {self.upper}")


@dataclass
class Plan:
    allocation: pd.DataFrame  # one row per channel
    totals: dict[str, float]
    response_curves: pd.DataFrame  # long format: channel, spend, outcome, ci_lo, ci_hi
    results: OptimizationResults  # Meridian's object, for its HTML summary

    def print(self) -> None:
        t = self.totals
        print(f"\nScenario: {t['scenario']}")
        print(
            f"Budget: {t['current_budget']:,.0f} -> {t['optimal_budget']:,.0f} | "
            f"Incremental outcome: {t['current_outcome']:,.0f} -> {t['optimal_outcome']:,.0f} "
            f"({t['outcome_change_pct']:+.1%}) | ROI: {t['current_roi']:.2f} -> {t['optimal_roi']:.2f}"
        )
        cols = ["current_spend", "optimal_spend", "spend_change_pct", "current_roi", "optimal_roi"]
        print(self.allocation[cols].round(3).to_string())


def load_model(run_dir: str | Path) -> Meridian:
    """Load the fitted model saved by ``mmm-tool fit``.

    ``model.pkl`` is a pickle. Loading a pickle can run code, so only pass run folders this tool created on your machine.
    """
    path = Path(run_dir) / "model.pkl"
    if not path.exists():
        raise OptimizeError(f"No model.pkl in {run_dir}. Pass a folder created by `mmm-tool fit`.")
    return load_mmm(str(path))


def _bounds_arrays(
    channels: list[str], default: Bounds, per_channel: Mapping[str, Bounds] | None
) -> tuple[list[float], list[float]]:
    per_channel = dict(per_channel or {})
    unknown = set(per_channel) - set(channels)
    if unknown:
        raise OptimizeError(f"Unknown channels in bounds: {sorted(unknown)}. Channels: {channels}")
    default.validate()
    lower, upper = [], []
    for ch in channels:
        b = per_channel.get(ch, default)
        b.validate(ch)
        lower.append(b.lower)
        upper.append(b.upper)
    return lower, upper


def optimize(
    mmm: Meridian,
    *,
    budget: float | None = None,
    bounds: Bounds | None = None,
    channel_bounds: Mapping[str, Bounds] | None = None,
    target_roi: float | None = None,
    target_mroi: float | None = None,
) -> Plan:
    """Find the spend split that maximises incremental outcome.

    Pass ``budget`` (or nothing, for the historical budget) for a fixed-budget scenario, or exactly one of ``target_roi`` / ``target_mroi`` for a flexible-budget scenario.
    """
    if target_roi is not None and target_mroi is not None:
        raise OptimizeError("Set either target_roi or target_mroi, not both")
    flexible = target_roi is not None or target_mroi is not None
    if flexible and budget is not None:
        raise OptimizeError(
            "A target ROI scenario chooses the budget itself; do not also set budget"
        )
    if budget is not None and budget <= 0:
        raise OptimizeError("budget must be positive")
    for name, value in (("target_roi", target_roi), ("target_mroi", target_mroi)):
        if value is not None and value <= 0:
            raise OptimizeError(f"{name} must be positive")

    channels = [str(c) for c in mmm.input_data.media_channel.values]
    lower, upper = _bounds_arrays(channels, bounds or Bounds(), channel_bounds)

    results = BudgetOptimizer(mmm).optimize(
        fixed_budget=not flexible,
        budget=budget,
        target_roi=target_roi,
        target_mroi=target_mroi,
        spend_constraint_lower=lower,
        spend_constraint_upper=upper,
        confidence_level=CONFIDENCE,
    )
    before, after = results.nonoptimized_data, results.optimized_data

    def mean(ds, var: str) -> pd.Series:
        return ds[var].sel(metric="mean").to_series()

    allocation = pd.DataFrame(
        {
            "current_spend": before["spend"].to_series(),
            "optimal_spend": after["spend"].to_series(),
            "current_outcome": mean(before, "incremental_outcome"),
            "optimal_outcome": mean(after, "incremental_outcome"),
            "current_roi": mean(before, "roi"),
            "optimal_roi": mean(after, "roi"),
            "optimal_marginal_roi": mean(after, "mroi"),
            "min_allowed_spend": before["spend"].to_series()
            * (1 - pd.Series(lower, index=channels)),
            "max_allowed_spend": before["spend"].to_series()
            * (1 + pd.Series(upper, index=channels)),
        }
    )
    allocation.insert(2, "spend_change", allocation["optimal_spend"] - allocation["current_spend"])
    allocation.insert(
        3, "spend_change_pct", allocation["spend_change"] / allocation["current_spend"]
    )
    allocation.index.name = "channel"

    current_outcome = float(before.attrs["total_incremental_outcome"])
    optimal_outcome = float(after.attrs["total_incremental_outcome"])
    if flexible:
        target = (
            f"ROI >= {target_roi}" if target_roi is not None else f"marginal ROI >= {target_mroi}"
        )
        scenario = f"flexible budget ({target})"
    else:
        scenario = "fixed budget"
    totals = {
        "scenario": scenario,
        "start_date": str(before.attrs["start_date"]),
        "end_date": str(before.attrs["end_date"]),
        "current_budget": float(before.attrs["budget"]),
        "optimal_budget": float(after.attrs["budget"]),
        "current_outcome": current_outcome,
        "optimal_outcome": optimal_outcome,
        "outcome_change": optimal_outcome - current_outcome,
        "outcome_change_pct": (optimal_outcome - current_outcome) / current_outcome,
        "current_roi": float(before.attrs["total_roi"]),
        "optimal_roi": float(after.attrs["total_roi"]),
    }

    curves = results.get_response_curves()
    response = pd.DataFrame(
        {
            "spend": curves["spend"].to_series(),
            "outcome": curves["incremental_outcome"].sel(metric="mean").to_series(),
            "ci_lo": curves["incremental_outcome"].sel(metric="ci_lo").to_series(),
            "ci_hi": curves["incremental_outcome"].sel(metric="ci_hi").to_series(),
        }
    ).reset_index()

    return Plan(allocation=allocation, totals=totals, response_curves=response, results=results)


def plot_allocation(plan: Plan, path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    a = plan.allocation.sort_values("current_spend")
    y = np.arange(len(a))
    fig, ax = plt.subplots(figsize=(9, 0.7 * len(a) + 1.8))
    ax.barh(y + 0.2, a["current_spend"], height=0.4, color="0.7", label="Current")
    ax.barh(y - 0.2, a["optimal_spend"], height=0.4, color="C0", label="Optimised")
    for yi, (cur, opt) in enumerate(zip(a["current_spend"], a["optimal_spend"], strict=True)):
        ax.annotate(f"{(opt - cur) / cur:+.0%}", (max(cur, opt), yi), xytext=(6, -4),
                    textcoords="offset points", fontsize=9)  # fmt: skip
    ax.set_yticks(y, a.index)
    t = plan.totals
    ax.set(
        title=f"Budget allocation: outcome {t['outcome_change_pct']:+.1%} ({t['scenario']})",
        xlabel="Spend",
    )
    ax.legend(frameon=False, loc="lower right")
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(path, dpi=120)
    plt.close(fig)


def plot_response_curves(plan: Plan, path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(9, 5))
    for i, (channel, curve) in enumerate(plan.response_curves.groupby("channel", sort=False)):
        color = f"C{i % 10}"
        ax.plot(curve["spend"], curve["outcome"], color=color, label=channel)
        ax.fill_between(
            curve["spend"], curve["ci_lo"], curve["ci_hi"], color=color, alpha=0.15, lw=0
        )
        row = plan.allocation.loc[channel]
        for spend, marker, outcome in (
            (row["current_spend"], "o", row["current_outcome"]),
            (row["optimal_spend"], "D", row["optimal_outcome"]),
        ):
            ax.plot(spend, outcome, marker=marker, color=color, ms=7, mec="black")
    ax.plot([], [], "o", color="0.5", mec="black", label="current")
    ax.plot([], [], "D", color="0.5", mec="black", label="optimised")
    ax.set(
        title="Response curves: incremental outcome vs spend",
        xlabel="Spend",
        ylabel="Incremental outcome",
    )
    ax.legend(frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(path, dpi=120)
    plt.close(fig)


def save_plan(plan: Plan, run_dir: Path, name: str) -> Path:
    """Write a plan's tables, plots and Meridian's HTML summary into ``run_dir/optimisations/<name>``."""
    import json

    out = Path(run_dir) / "optimisations" / name
    out.mkdir(parents=True, exist_ok=True)
    plan.allocation.to_csv(out / "allocation.csv")
    plan.response_curves.to_csv(out / "response_curves.csv", index=False)
    (out / "summary.json").write_text(json.dumps(plan.totals, indent=2))
    plot_allocation(plan, out / "allocation.png")
    plot_response_curves(plan, out / "response_curves.png")
    try:
        plan.results.output_optimization_summary("optimisation_report.html", str(out))
    except Exception as err:  # the HTML report is a bonus; the CSVs are the result
        print(f"Warning: Meridian optimisation report failed ({type(err).__name__}: {err})")
    return out
