import json
import shutil

import pandas as pd
import pytest
import yaml

from mmm_tool.cli import main

from .conftest import EXAMPLE_CONFIG, ROOT, make_geo_data


def test_check_command(capsys):
    assert main(["check", str(EXAMPLE_CONFIG)]) == 0
    assert "Data checks passed" in capsys.readouterr().out


def test_check_command_reports_errors(tmp_path, capsys):
    bad = tmp_path / "bad.yaml"
    bad.write_text("date_column: d\n")
    assert main(["check", str(bad)]) == 1
    assert "Error:" in capsys.readouterr().err


@pytest.mark.slow
def test_quick_fit_writes_outputs(tmp_path):
    shutil.copy(ROOT / "data" / "example_weekly.csv", tmp_path / "data.csv")
    cfg = yaml.safe_load(EXAMPLE_CONFIG.read_text())
    cfg.update(data_path="data.csv", output_dir="out")
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump(cfg))

    assert main(["fit", str(config_path), "--quick"]) == 0

    (run_dir,) = (tmp_path / "out").iterdir()
    for name in ["channels.csv", "convergence.csv", "model_fit.png", "roi.png",
                 "meridian_report.html", "posterior.nc", "model.pkl", "run_info.json"]:  # fmt: skip
        assert (run_dir / name).exists(), name

    channels = pd.read_csv(run_dir / "channels.csv", index_col="channel")
    assert list(channels.index) == ["x1", "x2", "All Channels"]
    media = channels.drop(index="All Channels")
    assert media["share_of_media_outcome"].sum() == pytest.approx(1)
    assert (media["roi_ci_lower"] < media["roi_mean"]).all()
    assert (media["roi_mean"] < media["roi_ci_upper"]).all()

    info = json.loads((run_dir / "run_info.json").read_text())
    assert info["engine"] == "google-meridian"
    assert info["quick_mode"] is True
    assert info["knots"] == 20
    assert info["r_squared"] > 0.8


@pytest.mark.slow
def test_quick_fit_geo_model(write_config):
    """Geo-level data with an ROI prior: the pipeline runs and reports per channel."""
    config_path = write_config(
        {
            "geo_column": "region",
            "population_column": "population",
            "roi_prior": {"mu": 0.5, "sigma": 0.5},
        },
        df=make_geo_data(),
    )
    assert main(["fit", str(config_path), "--quick"]) in (0, 2)  # random data may not converge

    (run_dir,) = (config_path.parent / "out").iterdir()
    channels = pd.read_csv(run_dir / "channels.csv", index_col="channel")
    assert list(channels.index[:-1]) in (["tv", "search"], ["search", "tv"])
    info = json.loads((run_dir / "run_info.json").read_text())
    assert info["geos"] == 3
    assert (run_dir / "meridian_report.html").exists()
