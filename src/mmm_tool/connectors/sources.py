"""Sources config and the pull pipeline: ad platforms -> weekly media CSV (+ sales) -> model config.

Example (configs/sources_example.yaml):

    start_date: 2024-01-01
    end_date: 2025-12-28           # optional; default: end of the last complete week
    week_start: monday
    currency: INR                  # optional; the pull fails if an account reports another currency
    output: ../data/media_weekly.csv
    sources:
      - type: meta
        account_id: act_1234567890
        campaign_rules:            # optional; first match wins, others go to `channel`
          - {name: meta_retargeting, contains: [retarget, rtg]}
        channel: meta_prospecting
      - type: google_ads
        customer_id: 123-456-7890
        channel_map: {PERFORMANCE_MAX: google_pmax}
    sales:                         # optional: join your own sales data by week
      path: ../data/sales.csv
      date_column: date
      target_column: revenue       # summed per week
      control_columns: [avg_price] # averaged per week
    model_config: ../configs/from_sources.yaml   # optional: write a ready-to-fit model config

Credentials never go in this file; see docs/connectors.md.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from mmm_tool.connectors.base import (
    WEEKDAYS,
    ConnectorError,
    check_channel_name,
    last_complete_week_end,
    parse_rules,
    to_weekly,
    week_start_of,
)
from mmm_tool.connectors.google_ads import DEFAULT_API_VERSION as GOOGLE_VERSION
from mmm_tool.connectors.google_ads import GoogleAdsConnector, GoogleAdsSource
from mmm_tool.connectors.meta import DEFAULT_API_VERSION as META_VERSION
from mmm_tool.connectors.meta import MetaConnector, MetaSource

SECRET_WORDS = ("token", "secret", "password", "client_id", "refresh", "api_key", "apikey")


class SourcesConfigError(ValueError):
    """Raised for an invalid sources config."""


@dataclass
class SalesSpec:
    path: Path
    date_column: str
    target_column: str
    control_columns: list[str] = field(default_factory=list)


@dataclass
class SourcesConfig:
    start_date: date
    end_date: date | None
    week_start: str
    output: Path
    sources: list[MetaSource | GoogleAdsSource]
    currency: str | None = None
    sales: SalesSpec | None = None
    model_config: Path | None = None


def _reject_secrets(node: Any, where: str = "") -> None:
    """Refuse configs that try to hold credentials, so they never end up in git."""
    if isinstance(node, dict):
        for key, value in node.items():
            if any(word in str(key).lower() for word in SECRET_WORDS):
                raise SourcesConfigError(
                    f"'{where}{key}' looks like a credential. Credentials must come from environment "
                    "variables or a git-ignored .env file, never from a config file."
                )
            _reject_secrets(value, f"{where}{key}.")
    elif isinstance(node, list):
        for i, item in enumerate(node):
            _reject_secrets(item, f"{where}{i}.")


def _as_date(value: Any, key: str) -> date:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError as err:
        raise SourcesConfigError(f"{key} must be a date like 2025-01-06, got {value!r}") from err


def _parse_source(raw: Any, i: int) -> MetaSource | GoogleAdsSource:
    where = f"sources[{i}]"
    if not isinstance(raw, dict) or "type" not in raw:
        raise SourcesConfigError(f"{where} needs a 'type' (meta or google_ads)")
    kind = raw["type"]
    try:
        if kind == "meta":
            allowed = {"type", "account_id", "channel", "campaign_rules", "api_version"}
            _check_keys(raw, allowed, where)
            if "account_id" not in raw:
                raise SourcesConfigError(f"{where} (meta) needs account_id")
            return MetaSource(
                account_id=str(raw["account_id"]),
                channel=check_channel_name(raw.get("channel", "meta")),
                campaign_rules=parse_rules(raw.get("campaign_rules"), where),
                api_version=str(raw.get("api_version", META_VERSION)),
            )
        if kind == "google_ads":
            allowed = {"type", "customer_id", "login_customer_id", "channel_map", "campaign_rules", "api_version"}  # fmt: skip
            _check_keys(raw, allowed, where)
            if "customer_id" not in raw:
                raise SourcesConfigError(f"{where} (google_ads) needs customer_id")
            channel_map = raw.get("channel_map") or {}
            if not isinstance(channel_map, dict):
                raise SourcesConfigError(
                    f"{where}.channel_map must map campaign types to channel names"
                )
            source = GoogleAdsSource(
                customer_id=str(raw["customer_id"]),
                login_customer_id=str(raw["login_customer_id"])
                if raw.get("login_customer_id")
                else None,
                channel_map={str(k).upper(): check_channel_name(v) for k, v in channel_map.items()},
                campaign_rules=parse_rules(raw.get("campaign_rules"), where),
                api_version=str(raw.get("api_version", GOOGLE_VERSION)),
            )
            from mmm_tool.connectors.google_ads import _digits

            _digits(source.customer_id)
            if source.login_customer_id:
                _digits(source.login_customer_id)
            return source
    except ValueError as err:
        if isinstance(err, SourcesConfigError):
            raise
        raise SourcesConfigError(f"{where}: {err}") from err
    raise SourcesConfigError(f"{where}.type must be 'meta' or 'google_ads', got {kind!r}")


def _check_keys(raw: dict, allowed: set[str], where: str) -> None:
    unknown = set(raw) - allowed
    if unknown:
        raise SourcesConfigError(
            f"{where}: unknown keys {sorted(unknown)}. Allowed: {sorted(allowed)}"
        )


def load_sources_config(path: str | Path) -> SourcesConfig:
    path = Path(path)
    if not path.exists():
        raise SourcesConfigError(f"Sources config not found: {path}")
    raw = yaml.safe_load(path.read_text()) or {}
    if not isinstance(raw, dict):
        raise SourcesConfigError("Sources config must be a YAML mapping")
    _reject_secrets(raw)
    allowed = {
        "start_date",
        "end_date",
        "week_start",
        "currency",
        "output",
        "sources",
        "sales",
        "model_config",
    }
    _check_keys(raw, allowed, "sources config")

    for key in ("start_date", "output", "sources"):
        if not raw.get(key):
            raise SourcesConfigError(f"Missing required key: '{key}'")
    week_start = str(raw.get("week_start", "monday")).lower()
    if week_start not in WEEKDAYS:
        raise SourcesConfigError(f"week_start must be a weekday name, got {week_start!r}")
    if not isinstance(raw["sources"], list):
        raise SourcesConfigError("'sources' must be a list")

    base = path.parent
    start = _as_date(raw["start_date"], "start_date")
    end = _as_date(raw["end_date"], "end_date") if raw.get("end_date") else None
    if end and end < start:
        raise SourcesConfigError("end_date is before start_date")

    sales = None
    if raw.get("sales"):
        s = raw["sales"]
        _check_keys(s, {"path", "date_column", "target_column", "control_columns"}, "sales")
        for key in ("path", "date_column", "target_column"):
            if not s.get(key):
                raise SourcesConfigError(f"sales needs '{key}'")
        sales = SalesSpec(
            path=(base / s["path"]).resolve(),
            date_column=s["date_column"],
            target_column=s["target_column"],
            control_columns=list(s.get("control_columns") or []),
        )
    if raw.get("model_config") and sales is None:
        raise SourcesConfigError("model_config needs a 'sales' section (the model needs a target)")

    return SourcesConfig(
        start_date=start,
        end_date=end,
        week_start=week_start,
        output=(base / raw["output"]).resolve(),
        sources=[_parse_source(s, i) for i, s in enumerate(raw["sources"])],
        currency=str(raw["currency"]).upper() if raw.get("currency") else None,
        sales=sales,
        model_config=(base / raw["model_config"]).resolve() if raw.get("model_config") else None,
    )


# ---------------------------------------------------------------------------
# Pull
# ---------------------------------------------------------------------------


@dataclass
class PullResult:
    weekly: pd.DataFrame
    output: Path
    channels: list[str]
    start: date
    end: date
    currency: str
    warnings: list[str] = field(default_factory=list)
    model_config: Path | None = None

    def print(self) -> None:
        weeks = len(self.weekly)
        print(
            f"Pulled {weeks} weeks ({self.start} to {self.end}), currency {self.currency or 'unknown'}"
        )
        spend = {c: self.weekly[f"{c}_spend"].sum() for c in self.channels}
        for channel, total in sorted(spend.items(), key=lambda kv: -kv[1]):
            print(f"  {channel:<24} spend {total:>16,.2f}")
        for w in self.warnings:
            print(f"Warning: {w}")
        print(f"Written to {self.output}")
        if self.model_config:
            print(f"Model config written to {self.model_config}")


Connector = MetaConnector | GoogleAdsConnector
ConnectorFactory = Callable[[MetaSource | GoogleAdsSource], Connector]


def default_factory(source: MetaSource | GoogleAdsSource) -> Connector:
    if isinstance(source, MetaSource):
        return MetaConnector(source)
    return GoogleAdsConnector(source)


def aligned_range(config: SourcesConfig, today: date) -> tuple[date, date, list[str]]:
    """Snap the requested range to whole weeks so no week is partly missing."""
    notes = []
    start = config.start_date
    offset = (WEEKDAYS.index(config.week_start) - start.weekday()) % 7
    if offset:
        start = start + timedelta(days=offset)
        notes.append(f"start_date moved to {start} so the first week is complete")
    latest = last_complete_week_end(today, config.week_start)
    end = config.end_date or latest
    if end > latest:
        notes.append(f"end_date moved to {latest}: the week after it is not complete yet")
        end = latest
    week_end_offset = (end.weekday() - (WEEKDAYS.index(config.week_start) - 1) % 7) % 7
    if week_end_offset:
        end = end - timedelta(days=week_end_offset)
        notes.append(f"end_date moved to {end} so the last week is complete")
    if end < start:
        raise SourcesConfigError("The date range contains no complete week")
    return start, end, notes


def _merge_sales(
    weekly: pd.DataFrame, sales: SalesSpec, week_start: str, warnings: list[str]
) -> pd.DataFrame:
    if not sales.path.exists():
        raise SourcesConfigError(f"Sales file not found: {sales.path}")
    df = pd.read_csv(sales.path)
    needed = [sales.date_column, sales.target_column, *sales.control_columns]
    missing = [c for c in needed if c not in df.columns]
    if missing:
        raise SourcesConfigError(f"Sales file is missing columns {missing}")
    df[sales.date_column] = pd.to_datetime(df[sales.date_column])
    df["week"] = week_start_of(df[sales.date_column], week_start)
    agg = {sales.target_column: "sum", **{c: "mean" for c in sales.control_columns}}
    by_week = df.groupby("week").agg(agg).reset_index()
    clash = set(by_week.columns) & set(weekly.columns) - {"week"}
    if clash:
        raise SourcesConfigError(f"Sales columns clash with media columns: {sorted(clash)}")
    merged = weekly.merge(by_week, on="week", how="inner")
    dropped = len(weekly) - len(merged)
    if dropped:
        warnings.append(f"{dropped} week(s) had media data but no sales data and were dropped")
    if merged.empty:
        raise SourcesConfigError("No weeks overlap between the media data and the sales data")
    return merged


def _write_model_config(config: SourcesConfig, channels: list[str], weekly: pd.DataFrame) -> None:
    assert config.model_config is not None and config.sales is not None
    path = config.model_config
    rel_data = Path(_relative(config.output, path.parent))
    media = [
        f"{c}_impressions" if weekly[f"{c}_impressions"].sum() > 0 else f"{c}_spend"
        for c in channels
    ]
    model = {
        "data_path": str(rel_data),
        "date_column": "week",
        "target_column": config.sales.target_column,
        "kpi_type": "revenue",
        "spend_columns": [f"{c}_spend" for c in channels],
        "media_columns": media,
        "control_columns": config.sales.control_columns,
        "adstock": "geometric",
        "adstock_max_lag": 8,
        "knots": "auto",
        "output_dir": _relative(path.parent.parent / "outputs", path.parent),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    header = (
        "# Generated by `mmm-tool pull`. Review it, then run `mmm-tool check` and `mmm-tool fit`.\n"
    )
    path.write_text(header + yaml.safe_dump(model, sort_keys=False))


def _relative(target: Path, start: Path) -> str:
    import os

    return os.path.relpath(target, start)


def pull(
    config: SourcesConfig,
    *,
    today: date | None = None,
    factory: ConnectorFactory | None = None,
) -> PullResult:
    """Pull every source, aggregate to weeks, optionally join sales and write a model config."""
    if not config.sources:
        raise SourcesConfigError("No sources configured")
    start, end, warnings = aligned_range(config, today or date.today())
    factory = factory or default_factory

    frames, currencies = [], {}
    for source in config.sources:
        connector = factory(source)
        currencies[source.label] = connector.account_currency().upper()
        frames.append(connector.daily(start, end))

    distinct = {c for c in currencies.values() if c}
    if len(distinct) > 1:
        raise ConnectorError(
            f"Accounts report different currencies {currencies}. Convert spend to one currency "
            "before modelling (pull each separately and convert, or use accounts in one currency)."
        )
    currency = distinct.pop() if distinct else ""
    if config.currency and currency and currency != config.currency:
        raise ConnectorError(
            f"Accounts report {currency}, but the config expects {config.currency}"
        )

    daily = pd.concat(frames, ignore_index=True)
    weekly = to_weekly(daily, start, end, config.week_start)
    channels = sorted({c.removesuffix("_spend") for c in weekly.columns if c.endswith("_spend")})
    idle = [c for c in channels if weekly[f"{c}_spend"].sum() == 0]
    if idle:
        warnings.append(f"Dropped channels with no spend in the period: {idle}")
        weekly = weekly.drop(columns=[f"{c}_{m}" for c in idle for m in ("spend", "impressions")])
        channels = [c for c in channels if c not in idle]
    if not channels:
        raise ConnectorError("No spend found in any source for the selected period")

    if config.sales:
        weekly = _merge_sales(weekly, config.sales, config.week_start, warnings)

    config.output.parent.mkdir(parents=True, exist_ok=True)
    out = weekly.assign(week=weekly["week"].dt.strftime("%Y-%m-%d"))
    out.to_csv(config.output, index=False)
    if config.model_config:
        _write_model_config(config, channels, weekly)

    return PullResult(
        weekly=weekly,
        output=config.output,
        channels=channels,
        start=start,
        end=end,
        currency=currency,
        warnings=warnings,
        model_config=config.model_config,
    )
