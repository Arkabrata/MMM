import pytest

from mmm_tool.config import ConfigError, load_config

from .conftest import EXAMPLE_CONFIG


def test_example_config_loads():
    config = load_config(EXAMPLE_CONFIG)
    assert config.channels == ["x1", "x2"]
    assert config.media_columns == ["x1", "x2"]  # defaults to spend
    assert config.data_path.exists()
    assert config.knots == "auto"


def test_paths_resolve_relative_to_config(write_config, tmp_path):
    config = load_config(write_config())
    assert config.data_path == (tmp_path / "data.csv").resolve()
    assert config.output_dir == (tmp_path / "out").resolve()


def test_media_columns_separate_from_spend(write_config):
    config = load_config(write_config({"media_columns": ["tv_imps", "search_imps"]}))
    assert config.media_columns == ["tv_imps", "search_imps"]
    assert "tv_imps" in config.all_columns


@pytest.mark.parametrize("n_periods, expected", [(179, 20), (104, 12), (5, 1)])
def test_auto_knots(write_config, n_periods, expected):
    assert load_config(write_config()).resolve_knots(n_periods) == expected


def test_fixed_knots(write_config):
    assert load_config(write_config({"knots": 7})).resolve_knots(179) == 7


def test_roi_prior(write_config):
    config = load_config(write_config({"roi_prior": {"mu": 0.9, "sigma": 0.5}}))
    assert (config.roi_prior.mu, config.roi_prior.sigma) == (0.9, 0.5)


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"spend_columns": []}, "spend_columns"),
        ({"spend_columns": "tv"}, "list of column names"),
        ({"spend_columns": ["tv", "tv"]}, "duplicates"),
        ({"media_columns": ["tv_imps"]}, "one entry per spend column"),
        ({"control_columns": ["tv"]}, "both media and control"),
        ({"geo_column": "region"}, "population_column is required"),
        ({"kpi_type": "profit"}, "kpi_type must be one of"),
        ({"revenue_per_kpi_column": "price"}, "only applies when kpi_type"),
        ({"adstock": "weibull"}, "adstock must be one of"),
        ({"adstock_max_lag": 0}, "adstock_max_lag"),
        ({"knots": 0}, "knots must be"),
        ({"knots": "many"}, "knots must be"),
        ({"roi_prior": {"mu": 0, "sigma": -1}}, "sigma must be positive"),
        ({"roi_prior": {"median": 2}}, "Invalid 'roi_prior'"),
        ({"sampler": {"chainz": 4}}, "Invalid 'sampler'"),
        ({"class": "os.system"}, "Unknown config keys"),
    ],
)
def test_invalid_configs_rejected(write_config, overrides, message):
    with pytest.raises(ConfigError, match=message):
        load_config(write_config(overrides))


def test_python_tags_are_not_executed(tmp_path):
    path = tmp_path / "evil.yaml"
    path.write_text("data_path: !!python/object/apply:os.system ['echo pwned']\n")
    with pytest.raises(Exception, match="could not determine a constructor"):
        load_config(path)
