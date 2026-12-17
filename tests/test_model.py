"""Checks the translation from config + DataFrame to Meridian objects, without fitting."""

from mmm_tool.config import load_config
from mmm_tool.data import load_data
from mmm_tool.model import build_input_data, build_spec

from .conftest import make_geo_data


def test_national_input_data(write_config):
    config = load_config(write_config())
    data = build_input_data(config, load_data(config))
    assert data.kpi.shape == (1, 104)  # one national geo, 104 weeks
    assert list(data.media_channel.values) == ["tv", "search"]
    assert data.controls.shape == (1, 104, 1)
    assert data.kpi_type == "revenue"


def test_geo_input_data(write_config):
    config = load_config(
        write_config(
            {"geo_column": "region", "population_column": "population"}, df=make_geo_data()
        )
    )
    data = build_input_data(config, load_data(config))
    assert data.kpi.shape == (3, 60)
    assert sorted(data.geo.values) == ["north", "south", "west"]
    assert data.population.values.min() == 1_000_000


def test_media_columns_used_as_exposure(write_config, tmp_path):
    from .conftest import make_data

    df = make_data().assign(tv_imps=lambda d: d["tv"] * 10, search_imps=lambda d: d["search"] * 10)
    config = load_config(write_config({"media_columns": ["tv_imps", "search_imps"]}, df=df))
    data = build_input_data(config, load_data(config))
    assert float(data.media.sum()) == float(data.media_spend.sum()) * 10


def test_spec_settings(write_config):
    config = load_config(
        write_config(
            {"adstock": "binomial", "adstock_max_lag": 4, "roi_prior": {"mu": 1.0, "sigma": 0.3}}
        )
    )
    spec = build_spec(config, n_periods=104)
    assert spec.adstock_decay_spec == "binomial"
    assert spec.max_lag == 4
    assert spec.knots == 12
    assert float(spec.prior.roi_m.loc) == 1.0
