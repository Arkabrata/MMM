"""Load and validate a model config file.

A config is plain data (paths, column names, numbers). It is read with ``yaml.safe_load`` and never names Python classes, so a config file cannot run code.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

ADSTOCK_TYPES = ("geometric", "delayed", "weibull_pdf", "weibull_cdf")
SATURATION_TYPES = ("logistic", "hill", "michaelis_menten", "tanh")


class ConfigError(ValueError):
    """Raised when a config file is missing keys or has invalid values."""


@dataclass
class SamplerConfig:
    chains: int = 4
    tune: int = 1500
    draws: int = 1000
    target_accept: float = 0.9
    random_seed: int = 42


@dataclass
class ModelConfig:
    data_path: Path
    date_column: str
    target_column: str
    channel_columns: list[str]
    control_columns: list[str] = field(default_factory=list)
    adstock: str = "geometric"
    adstock_max_lag: int = 8
    saturation: str = "logistic"
    yearly_seasonality: int = 2
    output_dir: Path = Path("outputs")
    sampler: SamplerConfig = field(default_factory=SamplerConfig)

    @property
    def all_columns(self) -> list[str]:
        return [self.date_column, self.target_column, *self.channel_columns, *self.control_columns]


def _require(raw: dict[str, Any], key: str) -> Any:
    if key not in raw or raw[key] in (None, "", []):
        raise ConfigError(f"Missing required config key: '{key}'")
    return raw[key]


def _as_str_list(value: Any, key: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ConfigError(f"'{key}' must be a list of column names")
    return value


def load_config(path: str | Path) -> ModelConfig:
    """Read a YAML config and return a validated ``ModelConfig``.

    Relative ``data_path`` and ``output_dir`` values are resolved against the config file's folder, so a config works from any working directory.
    """
    path = Path(path)
    if not path.exists():
        raise ConfigError(f"Config file not found: {path}")
    raw = yaml.safe_load(path.read_text()) or {}
    if not isinstance(raw, dict):
        raise ConfigError("Config file must be a YAML mapping (key: value pairs)")

    known = {
        "data_path", "date_column", "target_column", "channel_columns", "control_columns",
        "adstock", "adstock_max_lag", "saturation", "yearly_seasonality", "output_dir", "sampler",
    }  # fmt: skip
    unknown = set(raw) - known
    if unknown:
        raise ConfigError(f"Unknown config keys: {sorted(unknown)}. Allowed: {sorted(known)}")

    base = path.parent
    channels = _as_str_list(_require(raw, "channel_columns"), "channel_columns")
    controls = _as_str_list(raw.get("control_columns"), "control_columns")

    overlap = set(channels) & set(controls)
    if overlap:
        raise ConfigError(f"Columns listed as both channel and control: {sorted(overlap)}")
    if len(set(channels)) != len(channels):
        raise ConfigError("channel_columns contains duplicates")

    adstock = raw.get("adstock", "geometric")
    if adstock not in ADSTOCK_TYPES:
        raise ConfigError(f"adstock must be one of {ADSTOCK_TYPES}, got '{adstock}'")
    saturation = raw.get("saturation", "logistic")
    if saturation not in SATURATION_TYPES:
        raise ConfigError(f"saturation must be one of {SATURATION_TYPES}, got '{saturation}'")

    lag = raw.get("adstock_max_lag", 8)
    if not isinstance(lag, int) or lag < 1:
        raise ConfigError("adstock_max_lag must be a positive integer (weeks)")
    seasonality = raw.get("yearly_seasonality", 2)
    if not isinstance(seasonality, int) or seasonality < 0:
        raise ConfigError("yearly_seasonality must be an integer >= 0 (0 switches it off)")

    sampler_raw = raw.get("sampler") or {}
    try:
        sampler = SamplerConfig(**sampler_raw)
    except TypeError as err:
        raise ConfigError(f"Invalid sampler settings: {err}") from err

    return ModelConfig(
        data_path=(base / _require(raw, "data_path")).resolve(),
        date_column=_require(raw, "date_column"),
        target_column=_require(raw, "target_column"),
        channel_columns=channels,
        control_columns=controls,
        adstock=adstock,
        adstock_max_lag=lag,
        saturation=saturation,
        yearly_seasonality=seasonality,
        output_dir=(base / raw.get("output_dir", "outputs")).resolve(),
        sampler=sampler,
    )
