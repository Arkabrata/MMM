"""The fit pipeline shared by the CLI and the web UI: fit, diagnose, write outputs."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from mmm_tool.calibration import LiftTests
from mmm_tool.config import ModelConfig


@dataclass
class FitResult:
    run_dir: Path
    converged: bool
    summary: str  # one-line convergence/fit summary


def run_fit(
    config: ModelConfig,
    df: pd.DataFrame,
    *,
    quick: bool = False,
    lift_tests: LiftTests | None = None,
) -> FitResult:
    """Fit the model on validated data (calibrated with lift tests if given), write the run folder and return where it went."""
    # Imported here so config/data checks stay fast: Meridian (TensorFlow/JAX) is slow to import.
    from mmm_tool.model import diagnose, fit
    from mmm_tool.report import write_outputs

    mmm = fit(config, df, quick=quick, lift_tests=lift_tests)
    diagnostics = diagnose(mmm)
    diagnostics.print()
    run_dir = write_outputs(mmm, df, config, diagnostics, quick=quick)
    summary = (
        f"{diagnostics.divergences} divergences, worst r-hat {diagnostics.max_rhat:.3f}, "
        f"R² {diagnostics.r_squared:.3f}, MAPE {diagnostics.mape:.1%}"
    )
    return FitResult(run_dir=run_dir, converged=diagnostics.converged, summary=summary)
