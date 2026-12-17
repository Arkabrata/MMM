import json
import shutil

import pandas as pd
import pytest
import yaml

from mmm_tool.cli import main

from .conftest import EXAMPLE_CONFIG, ROOT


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
    for name in ["channels.csv", "parameters.csv", "model_fit.png",
                 "contributions_over_time.png", "model.nc", "run_info.json"]:  # fmt: skip
        assert (run_dir / name).exists(), name

    channels = pd.read_csv(run_dir / "channels.csv", index_col="channel")
    assert set(channels.index) == {"x1", "x2"}
    assert channels["share_of_media_contribution"].sum() == pytest.approx(1)
    assert (channels["roas_mean"] > 0).all()
    assert json.loads((run_dir / "run_info.json").read_text())["quick_mode"] is True
