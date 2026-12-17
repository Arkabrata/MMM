"""Meta (Facebook / Instagram) ads connector, using the Marketing API Insights endpoint.

Credentials (environment variables):
    META_ACCESS_TOKEN   a token with ads_read on the ad account (a System User token is best for
                        scheduled pulls; user tokens expire after about 60 days)

Pulls daily spend and impressions per campaign, then assigns campaigns to channels by name rules.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import pandas as pd
import requests

from mmm_tool.connectors.base import (
    DAILY_COLUMNS,
    ChannelRule,
    ConnectorError,
    Http,
    assign_channel,
    date_chunks,
    redact,
    require_env,
)

DEFAULT_API_VERSION = "v27.0"
BASE_URL = "https://graph.facebook.com"
TOKEN_ENV = "META_ACCESS_TOKEN"
CHUNK_DAYS = 30  # daily campaign rows per request window; keeps responses small
# Meta error codes that mean "slow down / try again" rather than "this is wrong".
RATE_LIMIT_CODES = {4, 17, 32, 613, 80000, 80001, 80002, 80003, 80004, 80005, 80006, 80008, 80009, 80014}  # fmt: skip
AUTH_CODES = {102, 190}
PERMISSION_CODES = {10, 200, 294}


def _error(response: requests.Response) -> dict[str, Any]:
    try:
        return response.json().get("error") or {}
    except ValueError:
        return {}


def _is_rate_limited(response: requests.Response) -> bool:
    if response.status_code < 400:
        return False
    err = _error(response)
    return err.get("code") in RATE_LIMIT_CODES or bool(err.get("is_transient"))


@dataclass
class MetaSource:
    account_id: str
    channel: str = "meta"  # channel for campaigns no rule matches
    campaign_rules: list[ChannelRule] = field(default_factory=list)
    api_version: str = DEFAULT_API_VERSION

    @property
    def account_path(self) -> str:
        digits = self.account_id.removeprefix("act_")
        return f"act_{digits}"

    @property
    def label(self) -> str:
        return f"Meta {self.account_path}"


class MetaConnector:
    def __init__(self, source: MetaSource, http: Http | None = None) -> None:
        self.source = source
        token = require_env([TOKEN_ENV], "Meta")[TOKEN_ENV]
        self._headers = {
            "Authorization": f"Bearer {token}"
        }  # header, so tokens never appear in URLs
        self.http = http or Http()
        self.http.secrets.append(token)
        self.http.retry_if = _is_rate_limited
        self.base = f"{BASE_URL}/{source.api_version}"

    def _get(self, url: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        response = self.http.request("GET", url, headers=self._headers, params=params)
        if response.status_code >= 400:
            err = _error(response)
            code, message = err.get("code"), err.get("message") or response.text[:300]
            if code in AUTH_CODES:
                hint = "The access token is invalid or expired; create a new one (a System User token does not expire)."
            elif code in PERMISSION_CODES:
                hint = f"The token lacks ads_read access to {self.source.account_path}."
            elif code in RATE_LIMIT_CODES:
                hint = "Meta's rate limit was still hit after retries; try again later or pull a shorter range."
            else:
                hint = ""
            raise ConnectorError(
                redact(
                    f"{self.source.label}: Meta API error {code}: {message}. {hint}".strip(),
                    self.http.secrets,
                )
            )
        try:
            return response.json()
        except ValueError as err:
            raise ConnectorError(f"{self.source.label}: unexpected non-JSON response") from err

    def account_currency(self) -> str:
        info = self._get(f"{self.base}/{self.source.account_path}", {"fields": "currency,name"})
        return str(info.get("currency", ""))

    def daily(self, start: date, end: date) -> pd.DataFrame:
        """Daily spend and impressions per channel between ``start`` and ``end`` (inclusive)."""
        rows = []
        url = f"{self.base}/{self.source.account_path}/insights"
        for chunk_start, chunk_end in date_chunks(start, end, CHUNK_DAYS):
            params: dict[str, Any] | None = {
                "level": "campaign",
                "fields": "campaign_id,campaign_name,spend,impressions",
                "time_increment": 1,
                "time_range": json.dumps(
                    {"since": chunk_start.isoformat(), "until": chunk_end.isoformat()}
                ),
                "limit": 500,
            }
            next_url: str | None = url
            while next_url:
                page = self._get(next_url, params)
                for item in page.get("data", []):
                    rows.append(
                        {
                            "date": item["date_start"],
                            "channel": assign_channel(
                                item.get("campaign_name", ""),
                                self.source.campaign_rules,
                                self.source.channel,
                            ),
                            "spend": float(item.get("spend", 0) or 0),
                            "impressions": int(float(item.get("impressions", 0) or 0)),
                        }
                    )
                next_url = page.get("paging", {}).get("next")
                params = None  # the "next" URL already carries every parameter
        return pd.DataFrame(rows, columns=DAILY_COLUMNS)
