import numpy as np
import pytest

from mmm_tool.config import load_config
from mmm_tool.data import DataError, check_data, load_data

from .conftest import EXAMPLE_CONFIG, make_data


def _check(write_config, df, overrides=None):
    config = load_config(write_config(overrides, df=df))
    return check_data(load_data(config), config)


def test_example_data_passes():
    config = load_config(EXAMPLE_CONFIG)
    report = check_data(load_data(config), config)
    assert report.n_rows == 179


def test_clean_data_has_no_warnings(write_config):
    assert _check(write_config, make_data()).warnings == []


def test_unsorted_dates_are_sorted(write_config):
    config = load_config(write_config(df=make_data().sample(frac=1, random_state=1)))
    df = load_data(config)
    assert df["date"].is_monotonic_increasing


def test_missing_column(write_config):
    with pytest.raises(DataError, match="Columns missing"):
        _check(write_config, make_data(), {"channel_columns": ["tv", "radio"]})


@pytest.mark.parametrize(
    "mutate, message",
    [
        (lambda d: d.assign(tv=d["tv"].astype(str) + "x"), "must be numeric"),
        (lambda d: d.assign(tv=d["tv"].where(d.index != 3)), "Missing values"),
        (lambda d: d.assign(date=d["date"].where(d.index != 5, d["date"][4])), "duplicate dates"),
        (lambda d: d.assign(tv=d["tv"] - 1000), "cannot be negative"),
        (lambda d: d.assign(search=0.0), "zero total spend"),
    ],
)
def test_blocking_problems(write_config, mutate, message):
    with pytest.raises(DataError, match=message):
        _check(write_config, mutate(make_data()))


def test_warns_short_history(write_config):
    warnings = _check(write_config, make_data(n=30)).warnings
    assert any("Only 30 rows" in w for w in warnings)


def test_warns_correlated_channels(write_config):
    df = make_data()
    df["search"] = df["tv"] * 0.5 + np.random.default_rng(1).normal(0, 0.5, len(df))
    warnings = _check(write_config, df).warnings
    assert any("highly correlated" in w for w in warnings)


def test_warns_flat_spend(write_config):
    df = make_data().assign(search=lambda d: 100 + d["search"] * 0.01)
    assert any("barely varies" in w for w in _check(write_config, df).warnings)


def test_warns_too_many_channels_for_history(write_config):
    df = make_data(n=60)
    rng = np.random.default_rng(2)
    channels = [f"ch{i}" for i in range(6)]
    for c in channels:
        df[c] = rng.uniform(1, 100, len(df))
    warnings = _check(write_config, df, {"channel_columns": channels}).warnings
    assert any("rows for 6 channels" in w for w in warnings)
