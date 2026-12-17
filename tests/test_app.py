"""Smoke tests for the Streamlit UI, using Streamlit's headless AppTest runner."""

import json
import shutil
from pathlib import Path

import pandas as pd
import pytest
import yaml
from streamlit.testing.v1 import AppTest

from .conftest import ROOT

APP = str(ROOT / "src" / "mmm_tool" / "app.py")


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A project folder with the example config and data; the app reads paths from the cwd."""
    shutil.copytree(ROOT / "configs", tmp_path / "configs")
    (tmp_path / "data").mkdir()
    for name in ["example_weekly.csv", "example_lift_tests.csv"]:
        shutil.copy(ROOT / "data" / name, tmp_path / "data")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("MMM_APP_PASSWORD", raising=False)
    return tmp_path


def fake_run(project: Path) -> Path:
    """A run folder with the files the Results page reads (no fitting needed)."""
    run = project / "outputs" / "run_20260101_120000"
    run.mkdir(parents=True)
    pd.DataFrame(
        {
            "channel": ["x1", "x2", "All Channels"],
            "spend": [100.0, 50.0, 150.0],
            "share_of_spend": [0.67, 0.33, 1.0],
            "incremental_outcome": [500.0, 100.0, 600.0],
            "share_of_total_outcome": [0.4, 0.1, 0.5],
            "share_of_media_outcome": [0.83, 0.17, 1.0],
            "roi_mean": [5.0, 2.0, 4.0],
            "roi_ci_lower": [4.0, 1.5, 3.5],
            "roi_ci_upper": [6.0, 2.5, 4.5],
            "marginal_roi": [3.0, 1.2, None],
            "cost_per_incremental_kpi": [0.2, 0.5, 0.25],
        }
    ).to_csv(run / "channels.csv", index=False)
    dates = pd.date_range("2024-01-01", periods=10, freq="W-MON")
    pd.DataFrame(
        {
            "date": dates,
            "actual": range(10),
            "predicted": range(10),
            "predicted_ci_lower": range(10),
            "predicted_ci_upper": range(10),
            "baseline": range(10),
        }  # fmt: skip
    ).to_csv(run / "fit.csv", index=False)
    info = {"data_path": "data/example_weekly.csv", "channels": ["x1", "x2"], "converged": True,
            "quick_mode": False, "r_squared": 0.9, "mape": 0.05, "max_rhat": 1.01}  # fmt: skip
    (run / "run_info.json").write_text(json.dumps(info))
    (run / "posterior.nc").write_bytes(b"")
    return run


def select_page(at: AppTest, page: str) -> AppTest:
    at.sidebar.radio[0].set_value(page)
    return at.run(timeout=60)


def test_fit_page_runs_data_checks(project):
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception
    assert any("Data OK: 179 periods" in s.value for s in at.success)
    assert any(b.label == "Fit model" for b in at.button)


def test_password_gate(project, monkeypatch):
    monkeypatch.setenv("MMM_APP_PASSWORD", "s3cret-pw")
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception
    assert not at.sidebar.radio  # no navigation or page content before login
    assert not any(b.label == "Fit model" for b in at.button)

    at.text_input[0].input("wrong")
    at.button[0].click()
    at.run()
    assert any("Incorrect password" in e.value for e in at.error)
    assert not at.sidebar.radio

    at.text_input[0].input("s3cret-pw")
    at.button[0].click()
    at.run()
    assert not at.exception
    assert at.sidebar.radio  # pages are reachable now
    assert any("Data OK: 179 periods" in s.value for s in at.success)
    assert not at.text_input or all(t.label != "Password" for t in at.text_input)


def test_results_page_without_runs(project):
    at = select_page(AppTest.from_file(APP).run(timeout=60), "Results")
    assert not at.exception
    assert any("No fitted runs yet" in i.value for i in at.info)


def test_results_page_shows_run(project):
    fake_run(project)
    at = select_page(AppTest.from_file(APP).run(timeout=60), "Results")
    assert not at.exception
    labels = [m.label for m in at.metric]
    assert "Media ROI" in labels and "R²" in labels
    assert at.metric[labels.index("Media ROI")].value == "4.00"


def test_optimiser_page_shows_controls(project):
    fake_run(project)
    at = select_page(AppTest.from_file(APP).run(timeout=60), "Budget optimiser")
    assert not at.exception
    assert any(b.label == "Optimise" for b in at.button)
    assert at.number_input[0].value == 150.0  # defaults to historical spend


def test_upload_csv_builds_config(project):
    from .conftest import make_data

    df = make_data().rename(
        columns={"date": "week", "sales": "revenue", "tv": "tv_spend", "search": "search_spend"}
    )
    at = AppTest.from_file(APP, default_timeout=60).run()
    at.radio[0].set_value("Upload a CSV").run()
    at.file_uploader[0].set_value(("shop data.csv", df.to_csv(index=False).encode(), "text/csv"))
    at.run()
    assert not at.exception

    # Columns are guessed from their names.
    assert at.selectbox[0].value == "week"
    assert at.selectbox[1].value == "revenue"
    assert at.multiselect[0].value == ["tv_spend", "search_spend"]
    at.multiselect[1].set_value(["promo"])

    next(b for b in at.button if b.label == "Use these settings").click()
    at.run()
    assert not at.exception

    saved = project / "data" / "uploads" / "shop_data.yaml"
    assert saved.exists() and (project / "data" / "uploads" / "shop_data.csv").exists()
    cfg = yaml.safe_load(saved.read_text())
    assert cfg["spend_columns"] == ["tv_spend", "search_spend"]
    assert cfg["control_columns"] == ["promo"]
    assert any("Data OK: 104 periods" in s.value for s in at.success)


def test_fit_page_shows_lift_tests(project):
    at = AppTest.from_file(APP, default_timeout=60).run()
    at.selectbox[0].set_value(project / "configs" / "example_calibrated.yaml").run()
    assert not at.exception
    assert any(h.value == "Lift-test calibration" for h in at.subheader)
    assert any("calibrate the ROI of x1, x2" in c.value for c in at.caption)


def test_results_page_marks_calibrated_run(project):
    run = fake_run(project)
    info = json.loads((run / "run_info.json").read_text())
    (run / "run_info.json").write_text(json.dumps({**info, "calibrated_channels": ["x2"]}))
    pd.DataFrame(
        [
            {
                "channel": "x2",
                "test_roi": 2.5,
                "test_roi_se": 0.3,
                "adjusted_roi": 2.5,
                "adjusted_roi_se": 0.39,
            }
        ]
    ).to_csv(run / "calibration.csv", index=False)
    at = select_page(AppTest.from_file(APP).run(timeout=60), "Results")
    assert not at.exception
    assert any("Calibrated with lift tests for: x2" in i.value for i in at.info)
