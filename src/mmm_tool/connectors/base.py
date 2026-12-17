"""Shared pieces for ad-platform connectors: credentials, HTTP with retries, channel rules, weekly aggregation.

Connectors return *daily* rows (date, channel, spend, impressions); ``to_weekly`` turns them into the one-row-per-week shape the model needs.
"""

from __future__ import annotations

import os
import re
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
import requests

USER_AGENT = "mmm-tool-connectors"
TIMEOUT = 60  # seconds per request
MAX_RETRIES = 5
DAILY_COLUMNS = ["date", "channel", "spend", "impressions"]


class ConnectorError(RuntimeError):
    """Raised for auth, permission, quota or response problems with an ad platform."""


# ---------------------------------------------------------------------------
# Credentials
# ---------------------------------------------------------------------------


def load_dotenv(path: Path) -> None:
    """Load KEY=VALUE lines from ``path`` into the environment (existing variables win).

    Kept deliberately simple: no interpolation, optional quotes, ``#`` comments.
    """
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip().removeprefix("export ").strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        os.environ.setdefault(key, value)


def require_env(names: Iterable[str], platform: str) -> dict[str, str]:
    """Return the named environment variables, or fail listing every missing one (never their values)."""
    names = list(names)
    missing = [n for n in names if not os.environ.get(n)]
    if missing:
        raise ConnectorError(
            f"{platform}: missing credentials {missing}. Set them as environment variables or in a "
            "git-ignored .env file in the project folder (see docs/connectors.md)."
        )
    return {n: os.environ[n] for n in names}


def redact(text: str, secrets: Iterable[str]) -> str:
    """Remove secret values from text before it is shown or raised."""
    for secret in secrets:
        if secret and len(secret) > 4:
            text = text.replace(secret, "***")
    return text


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------

Transport = Callable[..., requests.Response]


@dataclass
class Http:
    """Thin HTTP client with retries. ``transport`` is swappable so tests never touch the network."""

    secrets: list[str] = field(default_factory=list)
    transport: Transport = requests.request
    sleep: Callable[[float], None] = time.sleep
    retry_if: Callable[[requests.Response], bool] | None = None

    def request(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        headers = {"User-Agent": USER_AGENT, **kwargs.pop("headers", {})}
        for attempt in range(MAX_RETRIES):
            try:
                response = self.transport(method, url, headers=headers, timeout=TIMEOUT, **kwargs)
            except requests.RequestException as err:
                if attempt == MAX_RETRIES - 1:
                    raise ConnectorError(
                        redact(f"Network error calling {url}: {err}", self.secrets)
                    ) from None
                self.sleep(2**attempt)
                continue
            retry = response.status_code in (429, 500, 502, 503, 504)
            if not retry and self.retry_if is not None:
                retry = self.retry_if(response)
            if retry and attempt < MAX_RETRIES - 1:
                wait = float(response.headers.get("Retry-After", 2**attempt))
                self.sleep(min(wait, 60))
                continue
            return response
        return response  # pragma: no cover - loop always returns


# ---------------------------------------------------------------------------
# Channel rules
# ---------------------------------------------------------------------------


@dataclass
class ChannelRule:
    """Assign campaigns whose name contains any of ``contains`` (case-insensitive) to ``name``."""

    name: str
    contains: list[str]

    def matches(self, campaign_name: str) -> bool:
        lowered = campaign_name.lower()
        return any(token.lower() in lowered for token in self.contains)


CHANNEL_NAME = re.compile(r"^[a-z][a-z0-9_]*$")


def check_channel_name(name: str) -> str:
    if not CHANNEL_NAME.match(name):
        raise ValueError(
            f"Channel name '{name}' must be lowercase letters, digits and underscores, "
            "starting with a letter (it becomes a column name)"
        )
    return name


def parse_rules(raw: Any, where: str) -> list[ChannelRule]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError(f"{where}.campaign_rules must be a list")
    rules = []
    for i, item in enumerate(raw):
        if not isinstance(item, Mapping) or set(item) != {"name", "contains"}:
            raise ValueError(f"{where}.campaign_rules[{i}] needs exactly 'name' and 'contains'")
        contains = item["contains"]
        if isinstance(contains, str):
            contains = [contains]
        if not contains or not all(isinstance(c, str) and c for c in contains):
            raise ValueError(f"{where}.campaign_rules[{i}].contains must be text or a list of text")
        rules.append(ChannelRule(name=check_channel_name(item["name"]), contains=list(contains)))
    return rules


def assign_channel(campaign_name: str, rules: list[ChannelRule], fallback: str) -> str:
    for rule in rules:
        if rule.matches(campaign_name):
            return rule.name
    return fallback


# ---------------------------------------------------------------------------
# Dates
# ---------------------------------------------------------------------------

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def week_start_of(day: pd.Series, week_start: str) -> pd.Series:
    offset = (day.dt.weekday - WEEKDAYS.index(week_start)) % 7
    return day - pd.to_timedelta(offset, unit="D")


def last_complete_week_end(today: date, week_start: str) -> date:
    """The last day of the most recent full week before ``today``."""
    start_idx = WEEKDAYS.index(week_start)
    days_since_start = (today.weekday() - start_idx) % 7
    current_week_start = today - timedelta(days=days_since_start)
    return current_week_start - timedelta(days=1)


def date_chunks(start: date, end: date, days: int) -> list[tuple[date, date]]:
    chunks, cursor = [], start
    while cursor <= end:
        chunk_end = min(cursor + timedelta(days=days - 1), end)
        chunks.append((cursor, chunk_end))
        cursor = chunk_end + timedelta(days=1)
    return chunks


def to_weekly(daily: pd.DataFrame, start: date, end: date, week_start: str) -> pd.DataFrame:
    """Sum daily rows to one row per week with ``<channel>_spend`` and ``<channel>_impressions`` columns.

    Every week between ``start`` and ``end`` appears, with zeros where a channel did not run. Weeks are labelled by their first day.
    """
    weeks = pd.date_range(
        week_start_of(pd.Series([pd.Timestamp(start)]), week_start).iloc[0],
        pd.Timestamp(end),
        freq="7D",
    )
    if daily.empty:
        return pd.DataFrame({"week": weeks})
    d = daily.copy()
    d["date"] = pd.to_datetime(d["date"])
    d["week"] = week_start_of(d["date"], week_start)
    grouped = d.groupby(["week", "channel"])[["spend", "impressions"]].sum().unstack("channel")
    grouped = grouped.reindex(weeks, fill_value=0).fillna(0)
    out = pd.DataFrame({"week": weeks})
    for channel in sorted(d["channel"].unique()):
        out[f"{channel}_spend"] = grouped[("spend", channel)].round(2).to_numpy()
        out[f"{channel}_impressions"] = grouped[("impressions", channel)].astype("int64").to_numpy()
    return out
