"""Google Ads connector (Search, YouTube, Display, Performance Max, Shopping, Demand Gen), using the Google Ads API over REST.

Credentials (environment variables):
    GOOGLE_ADS_DEVELOPER_TOKEN   from the Google Ads API Center of a manager account (needs Basic or
                                 Standard access to read production accounts)
    GOOGLE_ADS_CLIENT_ID         OAuth client of a Google Cloud project with the Google Ads API enabled
    GOOGLE_ADS_CLIENT_SECRET
    GOOGLE_ADS_REFRESH_TOKEN     refresh token for a user with access to the account (scope
                                 https://www.googleapis.com/auth/adwords)
    GOOGLE_ADS_LOGIN_CUSTOMER_ID optional: manager account ID when accessing a client account through it

YouTube ads are Google Ads campaigns of type VIDEO (and DEMAND_GEN), so they come through this connector.
"""

from __future__ import annotations

import os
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

DEFAULT_API_VERSION = "v26"
API_HOST = "https://googleads.googleapis.com"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REQUIRED_ENV = [
    "GOOGLE_ADS_DEVELOPER_TOKEN",
    "GOOGLE_ADS_CLIENT_ID",
    "GOOGLE_ADS_CLIENT_SECRET",
    "GOOGLE_ADS_REFRESH_TOKEN",
]
LOGIN_CUSTOMER_ENV = "GOOGLE_ADS_LOGIN_CUSTOMER_ID"
CHUNK_DAYS = 366

# Campaign advertising_channel_type -> channel. Override per source with `channel_map`.
DEFAULT_CHANNEL_MAP = {
    "SEARCH": "google_search",
    "VIDEO": "youtube",
    "DISPLAY": "google_display",
    "PERFORMANCE_MAX": "google_pmax",
    "SHOPPING": "google_shopping",
    "DEMAND_GEN": "google_demand_gen",
    "DISCOVERY": "google_demand_gen",  # Discovery campaigns became Demand Gen
    "MULTI_CHANNEL": "google_app",
}
OTHER_CHANNEL = "google_other"

QUERY = """
SELECT segments.date, campaign.id, campaign.name, campaign.advertising_channel_type,
       metrics.cost_micros, metrics.impressions
FROM campaign
WHERE segments.date BETWEEN '{start}' AND '{end}'
""".strip()


def _digits(customer_id: str) -> str:
    digits = customer_id.replace("-", "").strip()
    if not digits.isdigit() or len(digits) != 10:
        raise ValueError(
            f"Google Ads customer ID '{customer_id}' should be 10 digits, e.g. 123-456-7890"
        )
    return digits


def _error_text(response: requests.Response) -> str:
    """Pull the useful message out of a Google API error (dict or list-wrapped for streams)."""
    try:
        body = response.json()
    except ValueError:
        return response.text[:300]
    if isinstance(body, list) and body:
        body = body[0]
    err = body.get("error", body) if isinstance(body, dict) else {}
    if isinstance(err, str):  # OAuth errors: {"error": "invalid_grant", "error_description": ...}
        return f"{err}: {body.get('error_description', '')}"
    parts = [str(err.get("status", "")), str(err.get("message", ""))]
    for detail in err.get("details", []) or []:
        for e in detail.get("errors", []) or []:
            code = e.get("errorCode", {})
            parts.append(f"{'/'.join(f'{k}={v}' for k, v in code.items())}: {e.get('message', '')}")
    return " ".join(p for p in parts if p).strip()


@dataclass
class GoogleAdsSource:
    customer_id: str
    login_customer_id: str | None = None
    channel_map: dict[str, str] = field(default_factory=dict)  # overrides DEFAULT_CHANNEL_MAP
    campaign_rules: list[ChannelRule] = field(default_factory=list)  # checked before channel_map
    api_version: str = DEFAULT_API_VERSION

    @property
    def label(self) -> str:
        return f"Google Ads {self.customer_id}"

    def channel_for(self, channel_type: str, campaign_name: str) -> str:
        mapping = {**DEFAULT_CHANNEL_MAP, **self.channel_map}
        fallback = mapping.get(channel_type, OTHER_CHANNEL)
        return assign_channel(campaign_name, self.campaign_rules, fallback)


class GoogleAdsConnector:
    def __init__(self, source: GoogleAdsSource, http: Http | None = None) -> None:
        self.source = source
        self.customer = _digits(source.customer_id)
        login = source.login_customer_id or os.environ.get(LOGIN_CUSTOMER_ENV)
        self.login_customer = _digits(login) if login else None
        self.creds = require_env(REQUIRED_ENV, "Google Ads")
        self.http = http or Http()
        self.http.secrets.extend(self.creds.values())
        self._access_token: str | None = None

    def _token(self) -> str:
        if self._access_token:
            return self._access_token
        response = self.http.request(
            "POST",
            TOKEN_URL,
            data={
                "grant_type": "refresh_token",
                "client_id": self.creds["GOOGLE_ADS_CLIENT_ID"],
                "client_secret": self.creds["GOOGLE_ADS_CLIENT_SECRET"],
                "refresh_token": self.creds["GOOGLE_ADS_REFRESH_TOKEN"],
            },
        )
        if response.status_code >= 400:
            raise ConnectorError(
                redact(
                    f"Google OAuth token refresh failed ({_error_text(response)}). Check the client ID/secret "
                    "and that the refresh token has not been revoked.",
                    self.http.secrets,
                )
            )
        token = response.json().get("access_token")
        if not token:
            raise ConnectorError("Google OAuth response had no access_token")
        self.http.secrets.append(token)
        self._access_token = token
        return token

    def _search(self, query: str) -> list[dict[str, Any]]:
        headers = {
            "Authorization": f"Bearer {self._token()}",
            "developer-token": self.creds["GOOGLE_ADS_DEVELOPER_TOKEN"],
            "Content-Type": "application/json",
        }
        if self.login_customer:
            headers["login-customer-id"] = self.login_customer
        url = (
            f"{API_HOST}/{self.source.api_version}/customers/{self.customer}/googleAds:searchStream"
        )
        response = self.http.request("POST", url, headers=headers, json={"query": query})
        if response.status_code >= 400:
            text = _error_text(response)
            hint = ""
            if response.status_code == 401 or "UNAUTHENTICATED" in text:
                hint = "Credentials were rejected."
            elif response.status_code == 403 or "PERMISSION_DENIED" in text:
                hint = (
                    "The user or developer token cannot read this account. If it is managed through an MCC, "
                    "set login_customer_id; a developer token with only Test access cannot read real accounts."
                )
            elif response.status_code == 404:
                hint = f"API version {self.source.api_version} may have been retired; set a newer api_version."
            raise ConnectorError(
                redact(
                    f"{self.source.label}: Google Ads API error: {text}. {hint}".strip(),
                    self.http.secrets,
                )
            )
        batches = response.json()
        if isinstance(batches, dict):  # tolerate a single non-streamed response
            batches = [batches]
        return [row for batch in batches for row in batch.get("results", [])]

    def account_currency(self) -> str:
        rows = self._search("SELECT customer.currency_code FROM customer")
        return str(rows[0].get("customer", {}).get("currencyCode", "")) if rows else ""

    def daily(self, start: date, end: date) -> pd.DataFrame:
        """Daily spend and impressions per channel between ``start`` and ``end`` (inclusive)."""
        rows = []
        for chunk_start, chunk_end in date_chunks(start, end, CHUNK_DAYS):
            query = QUERY.format(start=chunk_start.isoformat(), end=chunk_end.isoformat())
            for result in self._search(query):
                campaign = result.get("campaign", {})
                metrics = result.get("metrics", {})
                rows.append(
                    {
                        "date": result.get("segments", {}).get("date"),
                        "channel": self.source.channel_for(
                            campaign.get("advertisingChannelType", ""), campaign.get("name", "")
                        ),
                        "spend": int(metrics.get("costMicros", 0) or 0) / 1_000_000,
                        "impressions": int(metrics.get("impressions", 0) or 0),
                    }
                )
        return pd.DataFrame(rows, columns=DAILY_COLUMNS)
