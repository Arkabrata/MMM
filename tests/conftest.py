from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_CONFIG = ROOT / "configs" / "example.yaml"


def pytest_collection_modifyitems(config, items):
    """Skip slow tests unless selected with `-m slow`."""
    if "slow" in (config.getoption("-m") or ""):
        return
    skip = pytest.mark.skip(reason="slow: run with `uv run pytest -m slow`")
    for item in items:
        if "slow" in item.keywords:
            item.add_marker(skip)


@pytest.fixture
def write_config(tmp_path):
    """Write a config dict (plus optional CSV) to tmp_path and return the config path."""

    def _write(overrides: dict | None = None, df: pd.DataFrame | None = None) -> Path:
        if df is None:
            df = make_data()
        df.to_csv(tmp_path / "data.csv", index=False)
        cfg = {
            "data_path": "data.csv",
            "date_column": "date",
            "target_column": "sales",
            "channel_columns": ["tv", "search"],
            "control_columns": ["promo"],
            "output_dir": "out",
        }
        cfg.update(overrides or {})
        path = tmp_path / "config.yaml"
        path.write_text(yaml.safe_dump(cfg))
        return path

    return _write


def make_data(n: int = 104, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        {
            "date": pd.date_range("2023-01-02", periods=n, freq="W-MON"),
            "sales": rng.normal(1000, 50, n),
            "tv": rng.uniform(0, 100, n),
            "search": rng.uniform(10, 50, n),
            "promo": rng.integers(0, 2, n),
        }
    )
