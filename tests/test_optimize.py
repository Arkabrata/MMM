import json
import shutil

import pytest
import yaml

from mmm_tool.cli import main
from mmm_tool.optimize import Bounds, OptimizeError, _bounds_arrays, optimize

from .conftest import EXAMPLE_CONFIG, ROOT


def test_bounds_validation():
    Bounds(0, 0).validate()
    Bounds(1, 5).validate()
    with pytest.raises(OptimizeError, match="between 0 and 1"):
        Bounds(1.5, 0.3).validate()
    with pytest.raises(OptimizeError, match=">= 0"):
        Bounds(0.3, -0.1).validate("tv")


def test_bounds_arrays_per_channel_override():
    lower, upper = _bounds_arrays(["tv", "search"], Bounds(0.3, 0.3), {"tv": Bounds(0.5, 0.1)})
    assert lower == [0.5, 0.3]
    assert upper == [0.1, 0.3]


def test_bounds_arrays_unknown_channel():
    with pytest.raises(OptimizeError, match="Unknown channels"):
        _bounds_arrays(["tv"], Bounds(), {"radio": Bounds()})


@pytest.mark.parametrize(
    "kwargs, message",
    [
        ({"target_roi": 2, "target_mroi": 1}, "not both"),
        ({"budget": 100, "target_roi": 2}, "do not also set budget"),
        ({"budget": -5}, "budget must be positive"),
        ({"target_roi": 0}, "target_roi must be positive"),
    ],
)
def test_invalid_scenarios_rejected_before_touching_model(kwargs, message):
    with pytest.raises(OptimizeError, match=message):
        optimize(object(), **kwargs)  # the model is never used when arguments are invalid


@pytest.fixture(scope="module")
def fitted_run(tmp_path_factory):
    """Quick-fit the demo data once for all slow optimiser tests."""
    tmp = tmp_path_factory.mktemp("opt")
    shutil.copy(ROOT / "data" / "example_weekly.csv", tmp / "data.csv")
    cfg = yaml.safe_load(EXAMPLE_CONFIG.read_text())
    cfg.update(data_path="data.csv", output_dir="out")
    (tmp / "config.yaml").write_text(yaml.safe_dump(cfg))
    assert main(["fit", str(tmp / "config.yaml"), "--quick"]) == 0
    (run_dir,) = (tmp / "out").iterdir()
    return run_dir


@pytest.mark.slow
def test_fixed_budget_keeps_total_and_respects_bounds(fitted_run):
    from mmm_tool.optimize import load_model

    plan = optimize(load_model(fitted_run), bounds=Bounds(0.2, 0.2))
    a = plan.allocation
    assert a["optimal_spend"].sum() == pytest.approx(a["current_spend"].sum(), rel=1e-3)
    assert (a["optimal_spend"] >= a["min_allowed_spend"] - 1).all()
    assert (a["optimal_spend"] <= a["max_allowed_spend"] + 1).all()
    assert plan.totals["optimal_outcome"] >= plan.totals["current_outcome"] - 1
    assert set(plan.response_curves["channel"]) == {"x1", "x2"}


@pytest.mark.slow
def test_frozen_channel_does_not_move(fitted_run):
    from mmm_tool.optimize import load_model

    plan = optimize(load_model(fitted_run), channel_bounds={"x2": Bounds(0, 0)})
    x2 = plan.allocation.loc["x2"]
    assert x2["optimal_spend"] == pytest.approx(x2["current_spend"], rel=1e-3)


@pytest.mark.slow
def test_optimize_command_writes_outputs(fitted_run):
    assert (
        main(["optimize", str(fitted_run), "--budget", "100000", "--channel-bound", "x1=0.5:0.5"])
        == 0
    )
    (out,) = (fitted_run / "optimisations").iterdir()
    for name in ["allocation.csv", "response_curves.csv", "summary.json", "allocation.png",
                 "response_curves.png", "optimisation_report.html"]:  # fmt: skip
        assert (out / name).exists(), name
    summary = json.loads((out / "summary.json").read_text())
    assert summary["optimal_budget"] == pytest.approx(100000, rel=1e-3)


def test_optimize_command_rejects_bad_run(tmp_path, capsys):
    assert main(["optimize", str(tmp_path)]) == 1
    assert "No model.pkl" in capsys.readouterr().err
