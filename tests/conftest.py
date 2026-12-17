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
    """Write a config dict (plus CSV) to tmp_path and return the config path."""

    def _write(overrides: dict | None = None, df: pd.DataFrame | None = None) -> Path:
        if df is None:
            df = make_data()
        df.to_csv(tmp_path / "data.csv", index=False)
        cfg = {
            "data_path": "data.csv",
            "date_column": "date",
            "target_column": "sales",
            "spend_columns": ["tv", "search"],
            "control_columns": ["promo"],
            "output_dir": "out",
        }
        cfg.update(overrides or {})
        cfg = {k: v for k, v in cfg.items() if v is not None}
        path = tmp_path / "config.yaml"
        path.write_text(yaml.safe_dump(cfg))
        return path

    return _write


def make_data(n: int = 104, seed: int = 0) -> pd.DataFrame:
    """National weekly data with spend in the same units as sales."""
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


def make_geo_data(n: int = 60, geos: tuple[str, ...] = ("north", "south", "west")) -> pd.DataFrame:
    """Geo-level weekly data: one row per geo per week."""
    frames = []
    for i, geo in enumerate(geos):
        frames.append(make_data(n, seed=i).assign(region=geo, population=1_000_000 * (i + 1)))
    return pd.concat(frames, ignore_index=True)
