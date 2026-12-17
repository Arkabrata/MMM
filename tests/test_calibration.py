import json
import shutil

import pandas as pd
import pytest
import yaml

from mmm_tool.calibration import CalibrationError, load_lift_tests
from mmm_tool.cli import main
from mmm_tool.config import load_config
from mmm_tool.data import load_data

from .conftest import ROOT, make_data

CALIBRATED_CONFIG = ROOT / "configs" / "example_calibrated.yaml"


def _tests(write_config, tmp_path, rows: list[dict], overrides: dict | None = None):
    """Write a lift-test CSV next to a config, then load and validate it."""
    pd.DataFrame(rows).to_csv(tmp_path / "lift.csv", index=False)
    config = load_config(write_config({"lift_tests": "lift.csv", **(overrides or {})}))
    return load_lift_tests(config.lift_tests, config, load_data(config))


ROI_ROW = {"channel": "tv", "start_date": "2023-03-06", "end_date": "2023-04-24", "roi": 2.0, "roi_se": 0.4}  # fmt: skip


def test_example_lift_tests_load():
    config = load_config(CALIBRATED_CONFIG)
    tests = load_lift_tests(config.lift_tests, config, load_data(config))
    assert tests.channels == ["x1", "x2"]
    x1 = tests.table.set_index("channel").loc["x1"]
    assert x1["spend"] == pytest.approx(1761.18, rel=1e-4)  # summed from the data
    assert x1["roi"] == pytest.approx(10500 / 1761.18, rel=1e-4)  # incremental_outcome / spend
    assert x1["roi_se"] == pytest.approx(2100 / 1761.18, rel=1e-4)


def test_lift_tests_path_resolves_relative_to_config(write_config, tmp_path):
    config = load_config(write_config({"lift_tests": "tests/lift.csv"}))
    assert config.lift_tests == (tmp_path / "tests" / "lift.csv").resolve()


def test_spend_from_data_matches_window(write_config, tmp_path):
    tests = _tests(write_config, tmp_path, [ROI_ROW])
    df = make_data()
    window = (df["date"] >= "2023-03-06") & (df["date"] <= "2023-04-24")
    assert tests.table.loc[0, "spend"] == pytest.approx(df.loc[window, "tv"].sum())


def test_explicit_spend_is_used(write_config, tmp_path):
    tests = _tests(write_config, tmp_path, [{**ROI_ROW, "spend": 1234.0}])
    assert tests.table.loc[0, "spend"] == 1234.0


def test_test_outside_data_needs_spend(write_config, tmp_path):
    row = {**ROI_ROW, "start_date": "2019-01-07", "end_date": "2019-02-25"}
    with pytest.raises(CalibrationError, match="outside the data"):
        _tests(write_config, tmp_path, [row])
    tests = _tests(write_config, tmp_path, [{**row, "spend": 500.0}])
    assert tests.table.loc[0, "spend"] == 500.0


def test_multiple_tests_per_channel(write_config, tmp_path):
    rows = [ROI_ROW, {**ROI_ROW, "start_date": "2023-09-04", "end_date": "2023-10-30", "roi": 1.5}]
    tests = _tests(write_config, tmp_path, rows)
    assert len(tests.table) == 2 and tests.channels == ["tv"]


@pytest.mark.parametrize(
    "rows, message",
    [
        ([{"channel": "tv", "start_date": "2023-03-06", "end_date": "2023-04-24"}], "either roi"),
        ([{**ROI_ROW, "channel": "radio"}], "unknown channels"),
        ([{**ROI_ROW, "end_date": "2023-01-02"}], "end_date before start_date"),
        ([{**ROI_ROW, "start_date": "not a date"}], "Could not parse"),
        ([{**ROI_ROW, "roi_se": 0}], "must be positive"),
        ([{**ROI_ROW, "roi": -3, "roi_se": 0.5}], "significantly negative"),
        ([{**ROI_ROW, "kpi_type": "profit"}], "kpi_type must be one of"),
        ([{**ROI_ROW, "kpi_type": "non_revenue"}], "non_revenue lift tests need"),
    ],
)
def test_invalid_lift_tests(write_config, tmp_path, rows, message):
    with pytest.raises(CalibrationError, match=message):
        _tests(write_config, tmp_path, rows)


def test_non_revenue_model_needs_revenue_per_kpi(write_config, tmp_path):
    with pytest.raises(CalibrationError, match="revenue scale"):
        _tests(write_config, tmp_path, [ROI_ROW], {"kpi_type": "non_revenue"})


def test_check_command_shows_lift_tests(capsys):
    assert main(["check", str(CALIBRATED_CONFIG)]) == 0
    assert "Lift tests: 2 experiment(s) for x1, x2" in capsys.readouterr().out


def test_check_command_reports_bad_lift_tests(write_config, tmp_path, capsys):
    pd.DataFrame([{**ROI_ROW, "channel": "radio"}]).to_csv(tmp_path / "lift.csv", index=False)
    assert main(["check", str(write_config({"lift_tests": "lift.csv"}))]) == 1
    assert "unknown channels" in capsys.readouterr().err


def test_calibrated_spec_has_experiment_priors(write_config, tmp_path):
    from meridian.model.calibration.base import CalibratedDistribution

    from mmm_tool.model import build_input_data, build_spec

    pd.DataFrame([ROI_ROW]).to_csv(tmp_path / "lift.csv", index=False)
    config = load_config(write_config({"lift_tests": "lift.csv"}))
    df = load_data(config)
    tests = load_lift_tests(config.lift_tests, config, df)
    data = build_input_data(config, df)
    spec = build_spec(config, 104, input_data=data, lift_tests=tests)
    assert isinstance(spec.prior.roi_m, CalibratedDistribution)
    outputs = spec.prior.roi_m.calibration_outputs  # one per channel, None if uncalibrated
    assert [o.channel_name if o else None for o in outputs] == ["tv", None]


@pytest.mark.slow
def test_calibrated_quick_fit(tmp_path):
    for name in ["example_weekly.csv", "example_lift_tests.csv"]:
        shutil.copy(ROOT / "data" / name, tmp_path / name)
    cfg = yaml.safe_load(CALIBRATED_CONFIG.read_text())
    cfg.update(
        data_path="example_weekly.csv", lift_tests="example_lift_tests.csv", output_dir="out"
    )
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(cfg))

    assert main(["fit", str(tmp_path / "config.yaml"), "--quick"]) == 0
    (run_dir,) = (tmp_path / "out").iterdir()
    calibration = pd.read_csv(run_dir / "calibration.csv")
    assert set(calibration["channel"]) == {"x1", "x2"}
    # Meridian widens the experiment uncertainty to account for spend/recency/duration differences.
    assert (calibration["adjusted_roi_se"] >= calibration["test_roi_se"]).all()
    assert json.loads((run_dir / "run_info.json").read_text())["calibrated_channels"] == [
        "x1",
        "x2",
    ]
