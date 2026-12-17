"""Load and validate a model config file.

A config is plain data (paths, column names, numbers). It is read with ``yaml.safe_load`` and checked against an allowlist of keys, so a config file cannot run code.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

ADSTOCK_TYPES = ("geometric", "binomial")
KPI_TYPES = ("revenue", "non_revenue")
WEEKS_PER_KNOT = 9  # "auto" knots: about one baseline change-point every two months


class ConfigError(ValueError):
    """Raised when a config file is missing keys or has invalid values."""


@dataclass
class SamplerConfig:
    chains: int = 4
    n_adapt: int = 1000
    n_burnin: int = 500
    n_keep: int = 1000
    seed: int = 42


@dataclass
class RoiPrior:
    """LogNormal(mu, sigma) prior on every channel's ROI. Meridian's default is mu=0.2, sigma=0.9 (median ROI about 1.2)."""

    mu: float = 0.2
    sigma: float = 0.9


@dataclass
class ModelConfig:
    data_path: Path
    date_column: str
    target_column: str
    spend_columns: list[str]
    media_columns: list[str]
    control_columns: list[str] = field(default_factory=list)
    geo_column: str | None = None
    population_column: str | None = None
    kpi_type: str = "revenue"
    revenue_per_kpi_column: str | None = None
    adstock: str = "geometric"
    adstock_max_lag: int = 8
    knots: int | str = "auto"
    roi_prior: RoiPrior | None = None
    lift_tests: Path | None = None  # CSV of incrementality experiments, see calibration.py
    output_dir: Path = Path("outputs")
    sampler: SamplerConfig = field(default_factory=SamplerConfig)

    @property
    def channels(self) -> list[str]:
        """Channel names, taken from the spend columns."""
        return self.spend_columns

    @property
    def all_columns(self) -> list[str]:
        cols = [self.date_column, self.target_column, *self.spend_columns]
        cols += [c for c in self.media_columns if c not in cols]
        cols += self.control_columns
        for optional in (self.geo_column, self.population_column, self.revenue_per_kpi_column):
            if optional:
                cols.append(optional)
        return cols

    def resolve_knots(self, n_periods: int) -> int:
        if self.knots == "auto":
            return max(1, round(n_periods / WEEKS_PER_KNOT))
        return int(self.knots)


KNOWN_KEYS = {
    "data_path", "date_column", "target_column", "spend_columns", "media_columns",
    "control_columns", "geo_column", "population_column", "kpi_type", "revenue_per_kpi_column",
    "adstock", "adstock_max_lag", "knots", "roi_prior", "lift_tests", "output_dir", "sampler",
}  # fmt: skip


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


def _optional_str(raw: dict[str, Any], key: str) -> str | None:
    value = raw.get(key)
    if value is not None and not isinstance(value, str):
        raise ConfigError(f"'{key}' must be a column name")
    return value


def _build(cls, raw: Any, key: str):
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ConfigError(f"'{key}' must be a mapping")
    try:
        return cls(**raw)
    except TypeError as err:
        raise ConfigError(f"Invalid '{key}' settings: {err}") from err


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

    unknown = set(raw) - KNOWN_KEYS
    if unknown:
        raise ConfigError(f"Unknown config keys: {sorted(unknown)}. Allowed: {sorted(KNOWN_KEYS)}")

    spend = _as_str_list(_require(raw, "spend_columns"), "spend_columns")
    if len(set(spend)) != len(spend):
        raise ConfigError("spend_columns contains duplicates")
    media = _as_str_list(raw.get("media_columns"), "media_columns") or list(spend)
    if len(media) != len(spend):
        raise ConfigError(
            f"media_columns must have one entry per spend column ({len(spend)}), got {len(media)}"
        )
    controls = _as_str_list(raw.get("control_columns"), "control_columns")
    overlap = (set(spend) | set(media)) & set(controls)
    if overlap:
        raise ConfigError(f"Columns listed as both media and control: {sorted(overlap)}")

    geo = _optional_str(raw, "geo_column")
    population = _optional_str(raw, "population_column")
    if geo and not population:
        raise ConfigError("population_column is required when geo_column is set")

    kpi_type = raw.get("kpi_type", "revenue")
    if kpi_type not in KPI_TYPES:
        raise ConfigError(f"kpi_type must be one of {KPI_TYPES}, got '{kpi_type}'")
    revenue_per_kpi = _optional_str(raw, "revenue_per_kpi_column")
    if revenue_per_kpi and kpi_type == "revenue":
        raise ConfigError("revenue_per_kpi_column only applies when kpi_type is 'non_revenue'")

    adstock = raw.get("adstock", "geometric")
    if adstock not in ADSTOCK_TYPES:
        raise ConfigError(f"adstock must be one of {ADSTOCK_TYPES}, got '{adstock}'")
    lag = raw.get("adstock_max_lag", 8)
    if not isinstance(lag, int) or isinstance(lag, bool) or lag < 1:
        raise ConfigError("adstock_max_lag must be a positive integer (periods)")
    knots = raw.get("knots", "auto")
    if knots != "auto" and (not isinstance(knots, int) or isinstance(knots, bool) or knots < 1):
        raise ConfigError("knots must be 'auto' or a positive integer")

    roi_prior = _build(RoiPrior, raw.get("roi_prior"), "roi_prior")
    lift_tests = _optional_str(raw, "lift_tests")
    if roi_prior and roi_prior.sigma <= 0:
        raise ConfigError("roi_prior.sigma must be positive")
    sampler = _build(SamplerConfig, raw.get("sampler"), "sampler") or SamplerConfig()

    base = path.parent
    return ModelConfig(
        data_path=(base / _require(raw, "data_path")).resolve(),
        date_column=_require(raw, "date_column"),
        target_column=_require(raw, "target_column"),
        spend_columns=spend,
        media_columns=media,
        control_columns=controls,
        geo_column=geo,
        population_column=population,
        kpi_type=kpi_type,
        revenue_per_kpi_column=revenue_per_kpi,
        adstock=adstock,
        adstock_max_lag=lag,
        knots=knots,
        roi_prior=roi_prior,
        lift_tests=(path.parent / lift_tests).resolve() if lift_tests else None,
        output_dir=(base / raw.get("output_dir", "outputs")).resolve(),
        sampler=sampler,
    )
