import pytest

from mmm_tool.config import ConfigError, load_config

from .conftest import EXAMPLE_CONFIG


def test_example_config_loads():
    config = load_config(EXAMPLE_CONFIG)
    assert config.channel_columns == ["x1", "x2"]
    assert config.data_path.exists()
    assert config.sampler.chains == 4


def test_paths_resolve_relative_to_config(write_config, tmp_path):
    config = load_config(write_config())
    assert config.data_path == (tmp_path / "data.csv").resolve()
    assert config.output_dir == (tmp_path / "out").resolve()


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"channel_columns": []}, "channel_columns"),
        ({"channel_columns": "tv"}, "list of column names"),
        ({"channel_columns": ["tv", "tv"]}, "duplicates"),
        ({"control_columns": ["tv"]}, "both channel and control"),
        ({"adstock": "exponential"}, "adstock must be one of"),
        ({"saturation": "linear"}, "saturation must be one of"),
        ({"adstock_max_lag": 0}, "adstock_max_lag"),
        ({"yearly_seasonality": -1}, "yearly_seasonality"),
        ({"sampler": {"chainz": 4}}, "Invalid sampler"),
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
