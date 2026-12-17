import numpy as np
import pytest

from mmm_tool.config import load_config
from mmm_tool.data import DataError, check_data, load_data

from .conftest import EXAMPLE_CONFIG, make_data, make_geo_data

GEO = {"geo_column": "region", "population_column": "population"}


def _check(write_config, df, overrides=None):
    config = load_config(write_config(overrides, df=df))
    return check_data(load_data(config), config)


def test_example_data_passes():
    config = load_config(EXAMPLE_CONFIG)
    report = check_data(load_data(config), config)
    assert report.n_periods == 179
    assert report.warnings == []


def test_clean_data_has_no_warnings(write_config):
    assert _check(write_config, make_data()).warnings == []


def test_unsorted_dates_are_sorted(write_config):
    config = load_config(write_config(df=make_data().sample(frac=1, random_state=1)))
    assert load_data(config)["date"].is_monotonic_increasing


def test_missing_column(write_config):
    with pytest.raises(DataError, match="Columns missing"):
        _check(write_config, make_data(), {"spend_columns": ["tv", "radio"]})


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
    assert any("Only 30 periods" in w for w in warnings)


def test_warns_correlated_channels(write_config):
    df = make_data()
    df["search"] = df["tv"] * 0.5 + np.random.default_rng(1).normal(0, 0.5, len(df))
    assert any("highly correlated" in w for w in _check(write_config, df).warnings)


def test_warns_flat_spend(write_config):
    df = make_data().assign(search=lambda d: 100 + d["search"] * 0.01)
    assert any("barely varies" in w for w in _check(write_config, df).warnings)


def test_warns_too_many_channels_for_history(write_config):
    df = make_data(n=60)
    rng = np.random.default_rng(2)
    channels = [f"ch{i}" for i in range(6)]
    for c in channels:
        df[c] = rng.uniform(1, 100, len(df))
    warnings = _check(write_config, df, {"spend_columns": channels}).warnings
    assert any("periods for 6 channels" in w for w in warnings)


def test_warns_spend_not_in_currency(write_config):
    df = make_data().assign(tv=lambda d: d["tv"] / 1000, search=lambda d: d["search"] / 1000)
    assert any("x total spend" in w for w in _check(write_config, df).warnings)


def test_no_spend_scale_warning_for_non_revenue(write_config):
    df = make_data().assign(tv=lambda d: d["tv"] / 1000, search=lambda d: d["search"] / 1000)
    warnings = _check(write_config, df, {"kpi_type": "non_revenue"}).warnings
    assert not any("x total spend" in w for w in warnings)


def test_geo_data_passes(write_config):
    report = _check(write_config, make_geo_data(), GEO)
    assert (report.n_periods, report.n_geos) == (60, 3)
    assert report.warnings == []


def test_geo_duplicate_rows(write_config):
    df = make_geo_data()
    df = df._append(df.iloc[0])
    with pytest.raises(DataError, match="duplicate geo/date pairs"):
        _check(write_config, df, GEO)


def test_geo_uneven_periods(write_config):
    df = make_geo_data()
    df = df.drop(index=df[df["region"] == "west"].index[-1])
    with pytest.raises(DataError, match="same periods"):
        _check(write_config, df, GEO)


def test_geo_needs_positive_population(write_config):
    df = make_geo_data().assign(population=0)
    with pytest.raises(DataError, match="must be positive"):
        _check(write_config, df, GEO)
