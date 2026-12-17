"""Connector tests. No network: responses are built from the documented Meta and Google Ads API shapes."""

import json
from datetime import date

import pandas as pd
import pytest
import requests
import yaml

from mmm_tool.connectors.base import (
    MAX_RETRIES,
    ConnectorError,
    Http,
    last_complete_week_end,
    load_dotenv,
    parse_rules,
    redact,
    require_env,
    to_weekly,
)
from mmm_tool.connectors.google_ads import GoogleAdsConnector, GoogleAdsSource
from mmm_tool.connectors.meta import MetaConnector, MetaSource
from mmm_tool.connectors.sources import (
    SourcesConfigError,
    aligned_range,
    load_sources_config,
    pull,
)

META_TOKEN = "EAAB-meta-secret-token-123"
GOOGLE_ENV = {
    "GOOGLE_ADS_DEVELOPER_TOKEN": "dev-token-secret-456",
    "GOOGLE_ADS_CLIENT_ID": "client-id-789.apps.googleusercontent.com",
    "GOOGLE_ADS_CLIENT_SECRET": "client-secret-abc",
    "GOOGLE_ADS_REFRESH_TOKEN": "1//refresh-token-def",
}


def response(status: int = 200, body=None, headers: dict | None = None) -> requests.Response:
    r = requests.Response()
    r.status_code = status
    r._content = json.dumps(body if body is not None else {}).encode()
    r.headers.update(headers or {})
    return r


class FakeTransport:
    """Records requests and replies from a handler(method, url, kwargs) -> Response."""

    def __init__(self, handler):
        self.handler = handler
        self.calls = []

    def __call__(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        return self.handler(method, url, kwargs)


def http_with(handler) -> tuple[Http, FakeTransport]:
    transport = FakeTransport(handler)
    return Http(transport=transport, sleep=lambda s: None), transport


@pytest.fixture
def meta_env(monkeypatch):
    monkeypatch.setenv("META_ACCESS_TOKEN", META_TOKEN)


@pytest.fixture
def google_env(monkeypatch):
    for k, v in GOOGLE_ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("GOOGLE_ADS_LOGIN_CUSTOMER_ID", raising=False)


# ---------------------------------------------------------------------------
# base
# ---------------------------------------------------------------------------


def test_load_dotenv(tmp_path, monkeypatch):
    monkeypatch.setenv("ALREADY_SET", "keep")
    monkeypatch.delenv("NEW_ONE", raising=False)
    monkeypatch.delenv("QUOTED", raising=False)
    (tmp_path / ".env").write_text(
        "# comment\nNEW_ONE=value\nexport QUOTED='with spaces'\nALREADY_SET=overwrite\n\nbad line\n"
    )
    load_dotenv(tmp_path / ".env")
    import os

    assert os.environ["NEW_ONE"] == "value"
    assert os.environ["QUOTED"] == "with spaces"
    assert os.environ["ALREADY_SET"] == "keep"


def test_require_env_lists_missing_names_only(monkeypatch):
    monkeypatch.setenv("PRESENT", "s3cret-value")
    monkeypatch.delenv("ABSENT_ONE", raising=False)
    with pytest.raises(ConnectorError, match=r"\['ABSENT_ONE'\]") as err:
        require_env(["PRESENT", "ABSENT_ONE"], "Test")
    assert "s3cret-value" not in str(err.value)


def test_redact():
    assert redact("token=abcdef123 ok", ["abcdef123"]) == "token=*** ok"


def test_http_retries_rate_limits_then_succeeds():
    replies = iter(
        [response(429, headers={"Retry-After": "3"}), response(503), response(200, {"ok": 1})]
    )
    waits = []
    transport = FakeTransport(lambda *a: next(replies))
    http = Http(transport=transport, sleep=waits.append)
    assert http.request("GET", "https://x").json() == {"ok": 1}
    assert waits == [3.0, 2]  # Retry-After honoured, then exponential backoff


def test_http_gives_up_after_max_retries():
    transport = FakeTransport(lambda *a: response(429))
    http = Http(transport=transport, sleep=lambda s: None)
    assert http.request("GET", "https://x").status_code == 429
    assert len(transport.calls) == MAX_RETRIES


def test_http_network_errors_are_redacted():
    def boom(*a, **k):
        raise requests.ConnectionError("failed for https://x?access_token=SECRETVALUE1")

    http = Http(secrets=["SECRETVALUE1"], transport=boom, sleep=lambda s: None)
    with pytest.raises(ConnectorError) as err:
        http.request("GET", "https://x")
    assert "SECRETVALUE1" not in str(err.value)


def test_to_weekly_sums_and_fills_gaps():
    daily = pd.DataFrame(
        [
            {"date": "2025-01-06", "channel": "meta", "spend": 10.0, "impressions": 100},
            {"date": "2025-01-08", "channel": "meta", "spend": 5.5, "impressions": 50},
            {"date": "2025-01-20", "channel": "youtube", "spend": 7.0, "impressions": 70},
        ]
    )
    weekly = to_weekly(daily, date(2025, 1, 6), date(2025, 1, 26), "monday")
    assert weekly["week"].dt.strftime("%Y-%m-%d").tolist() == [
        "2025-01-06",
        "2025-01-13",
        "2025-01-20",
    ]
    assert weekly["meta_spend"].tolist() == [15.5, 0, 0]
    assert weekly["youtube_impressions"].tolist() == [0, 0, 70]


def test_to_weekly_respects_week_start():
    daily = pd.DataFrame(
        [{"date": "2025-01-06", "channel": "meta", "spend": 1.0, "impressions": 1}]
    )
    weekly = to_weekly(daily, date(2025, 1, 5), date(2025, 1, 11), "sunday")
    assert weekly["week"].iloc[0] == pd.Timestamp(
        "2025-01-05"
    )  # Monday 6th belongs to week of Sunday 5th


def test_last_complete_week_end():
    assert last_complete_week_end(date(2025, 1, 15), "monday") == date(
        2025, 1, 12
    )  # Wed -> prior Sunday
    assert last_complete_week_end(date(2025, 1, 13), "monday") == date(
        2025, 1, 12
    )  # Monday -> yesterday


@pytest.mark.parametrize(
    "raw, message",
    [
        ("x", "must be a list"),
        ([{"name": "a"}], "exactly 'name' and 'contains'"),
        ([{"name": "Bad Name", "contains": "x"}], "lowercase"),
        ([{"name": "ok", "contains": []}], "must be text"),
    ],
)
def test_parse_rules_validation(raw, message):
    with pytest.raises(ValueError, match=message):
        parse_rules(raw, "sources[0]")


# ---------------------------------------------------------------------------
# Meta
# ---------------------------------------------------------------------------


def meta_row(day: str, campaign: str, spend: str, impressions: str) -> dict:
    return {"date_start": day, "date_stop": day, "campaign_id": "1", "campaign_name": campaign,
            "spend": spend, "impressions": impressions}  # fmt: skip


def test_meta_daily_pagination_rules_and_auth_header(meta_env):
    page2_url = "https://graph.facebook.com/v27.0/act_42/insights?after=CURSOR&limit=500"

    def handler(method, url, kwargs):
        if url == page2_url:
            return response(
                200, {"data": [meta_row("2025-01-07", "Retargeting | RTG", "4.50", "40")]}
            )
        if url.endswith("/act_42/insights"):
            return response(
                200,
                {
                    "data": [meta_row("2025-01-06", "Prospecting Q1", "10.25", "1000")],
                    "paging": {"next": page2_url},
                },
            )
        raise AssertionError(url)

    http, transport = http_with(handler)
    source = MetaSource(account_id="42", channel="meta_prospecting",
                        campaign_rules=parse_rules([{"name": "meta_retargeting", "contains": "rtg"}], "s"))  # fmt: skip
    daily = MetaConnector(source, http=http).daily(date(2025, 1, 6), date(2025, 1, 12))

    assert daily.to_dict("records") == [
        {"date": "2025-01-06", "channel": "meta_prospecting", "spend": 10.25, "impressions": 1000},
        {"date": "2025-01-07", "channel": "meta_retargeting", "spend": 4.5, "impressions": 40},
    ]
    first_method, first_url, first_kwargs = transport.calls[0]
    assert first_kwargs["headers"]["Authorization"] == f"Bearer {META_TOKEN}"
    assert META_TOKEN not in first_url and META_TOKEN not in json.dumps(first_kwargs["params"])
    assert json.loads(first_kwargs["params"]["time_range"]) == {
        "since": "2025-01-06",
        "until": "2025-01-12",
    }
    assert first_kwargs["params"]["time_increment"] == 1
    assert transport.calls[1][2]["params"] is None  # next-page URL used as-is


def test_meta_splits_long_ranges_into_chunks(meta_env):
    http, transport = http_with(lambda *a: response(200, {"data": []}))
    MetaConnector(MetaSource(account_id="act_42"), http=http).daily(
        date(2025, 1, 1), date(2025, 3, 31)
    )
    ranges = [json.loads(c[2]["params"]["time_range"]) for c in transport.calls]
    assert ranges[0] == {"since": "2025-01-01", "until": "2025-01-30"}
    assert ranges[-1]["until"] == "2025-03-31" and len(ranges) == 3


def test_meta_retries_rate_limit_code(meta_env):
    replies = iter(
        [
            response(400, {"error": {"code": 17, "message": "User request limit reached"}}),
            response(200, {"data": [meta_row("2025-01-06", "c", "1", "1")]}),
        ]
    )
    http, transport = http_with(lambda *a: next(replies))
    daily = MetaConnector(MetaSource(account_id="1"), http=http).daily(
        date(2025, 1, 6), date(2025, 1, 6)
    )
    assert len(daily) == 1 and len(transport.calls) == 2


def test_meta_expired_token_message_is_helpful_and_redacted(meta_env):
    body = {"error": {"code": 190, "message": f"Error validating access token {META_TOKEN}"}}
    http, _ = http_with(lambda *a: response(400, body))
    with pytest.raises(ConnectorError, match="invalid or expired") as err:
        MetaConnector(MetaSource(account_id="1"), http=http).daily(
            date(2025, 1, 6), date(2025, 1, 6)
        )
    assert META_TOKEN not in str(err.value)


def test_meta_currency(meta_env):
    http, transport = http_with(lambda *a: response(200, {"currency": "INR", "name": "Shop"}))
    assert MetaConnector(MetaSource(account_id="1"), http=http).account_currency() == "INR"
    assert transport.calls[0][1].endswith("/v27.0/act_1")


def test_meta_requires_token(monkeypatch):
    monkeypatch.delenv("META_ACCESS_TOKEN", raising=False)
    with pytest.raises(ConnectorError, match="META_ACCESS_TOKEN"):
        MetaConnector(MetaSource(account_id="1"))


# ---------------------------------------------------------------------------
# Google Ads
# ---------------------------------------------------------------------------


def gads_result(day, channel_type, name, cost_micros, impressions):
    return {
        "campaign": {"resourceName": "customers/1/campaigns/2", "id": "2", "name": name,
                     "advertisingChannelType": channel_type},
        "metrics": {"costMicros": str(cost_micros), "impressions": str(impressions)},
        "segments": {"date": day},
    }  # fmt: skip


def google_handler(stream_batches, token_status=200):
    def handler(method, url, kwargs):
        if url == "https://oauth2.googleapis.com/token":
            if token_status != 200:
                return response(token_status, {"error": "invalid_grant", "error_description": "Token has been expired or revoked."})  # fmt: skip
            return response(200, {"access_token": "ya29.access-token-xyz", "expires_in": 3599})
        if url.endswith("googleAds:searchStream"):
            return response(200, stream_batches)
        raise AssertionError(url)

    return handler


def test_google_daily_maps_channel_types_and_converts_micros(google_env):
    batches = [
        {"results": [gads_result("2025-01-06", "SEARCH", "Generic search", 12_500_000, 300),
                     gads_result("2025-01-06", "SEARCH", "Brand | exact", 2_000_000, 100)]},
        {"results": [gads_result("2025-01-07", "VIDEO", "YT awareness", 30_000_000, 9000),
                     gads_result("2025-01-07", "SHOPPING", "Shopping all", 5_000_000, 50),
                     gads_result("2025-01-07", "HOTEL", "Hotels", 1_000_000, 5)],
         "fieldMask": "segments.date,campaign.id", "requestId": "abc"},
    ]  # fmt: skip
    http, transport = http_with(google_handler(batches))
    source = GoogleAdsSource(
        customer_id="123-456-7890",
        login_customer_id="9876543210",
        channel_map={"SHOPPING": "google_pmax"},
        campaign_rules=parse_rules([{"name": "google_brand_search", "contains": "brand"}], "s"),
    )
    daily = GoogleAdsConnector(source, http=http).daily(date(2025, 1, 6), date(2025, 1, 12))

    assert daily["channel"].tolist() == ["google_search", "google_brand_search", "youtube", "google_pmax", "google_other"]  # fmt: skip
    assert daily["spend"].tolist() == [12.5, 2.0, 30.0, 5.0, 1.0]
    assert daily["impressions"].tolist() == [300, 100, 9000, 50, 5]

    method, url, kwargs = transport.calls[1]
    assert url == "https://googleads.googleapis.com/v26/customers/1234567890/googleAds:searchStream"
    assert kwargs["headers"]["developer-token"] == GOOGLE_ENV["GOOGLE_ADS_DEVELOPER_TOKEN"]
    assert kwargs["headers"]["login-customer-id"] == "9876543210"
    assert kwargs["headers"]["Authorization"] == "Bearer ya29.access-token-xyz"
    assert "BETWEEN '2025-01-06' AND '2025-01-12'" in kwargs["json"]["query"]


def test_google_refreshes_token_once(google_env):
    http, transport = http_with(google_handler([{"results": []}]))
    connector = GoogleAdsConnector(GoogleAdsSource(customer_id="1234567890"), http=http)
    connector.daily(date(2024, 1, 1), date(2025, 6, 30))  # two yearly chunks
    urls = [c[1] for c in transport.calls]
    assert urls.count("https://oauth2.googleapis.com/token") == 1
    assert sum(u.endswith("searchStream") for u in urls) == 2
    token_call = transport.calls[0][2]["data"]
    assert token_call["grant_type"] == "refresh_token"


def test_google_permission_error_is_explained_and_redacted(google_env):
    error = [{"error": {"code": 403, "status": "PERMISSION_DENIED",
                        "message": "The caller does not have permission",
                        "details": [{"@type": "type.googleapis.com/google.ads.googleads.v26.errors.GoogleAdsFailure",
                                     "errors": [{"errorCode": {"authorizationError": "USER_PERMISSION_DENIED"},
                                                 "message": "User doesn't have permission to access customer."}]}]}}]  # fmt: skip

    def handler(method, url, kwargs):
        if "oauth2" in url:
            return response(200, {"access_token": "ya29.access-token-xyz"})
        return response(403, error)

    http, _ = http_with(handler)
    with pytest.raises(ConnectorError, match="login_customer_id") as err:
        GoogleAdsConnector(GoogleAdsSource(customer_id="1234567890"), http=http).account_currency()
    text = str(err.value)
    assert "USER_PERMISSION_DENIED" in text
    assert all(secret not in text for secret in [*GOOGLE_ENV.values(), "ya29.access-token-xyz"])


def test_google_revoked_refresh_token(google_env):
    http, _ = http_with(google_handler([], token_status=400))
    with pytest.raises(ConnectorError, match="invalid_grant") as err:
        GoogleAdsConnector(GoogleAdsSource(customer_id="1234567890"), http=http).account_currency()
    assert GOOGLE_ENV["GOOGLE_ADS_REFRESH_TOKEN"] not in str(err.value)


def test_google_currency(google_env):
    http, _ = http_with(google_handler([{"results": [{"customer": {"currencyCode": "INR"}}]}]))
    assert (
        GoogleAdsConnector(GoogleAdsSource(customer_id="1234567890"), http=http).account_currency()
        == "INR"
    )


def test_google_requires_all_credentials(monkeypatch):
    for k in GOOGLE_ENV:
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(ConnectorError, match="GOOGLE_ADS_DEVELOPER_TOKEN"):
        GoogleAdsConnector(GoogleAdsSource(customer_id="1234567890"))


def test_google_customer_id_validation(google_env):
    with pytest.raises(ValueError, match="10 digits"):
        GoogleAdsConnector(GoogleAdsSource(customer_id="12345"))


# ---------------------------------------------------------------------------
# Sources config and pull
# ---------------------------------------------------------------------------


def write_sources(tmp_path, overrides: dict | None = None):
    cfg = {
        "start_date": "2025-01-06",
        "end_date": "2025-02-02",
        "output": "media.csv",
        "sources": [
            {"type": "meta", "account_id": "act_1"},
            {"type": "google_ads", "customer_id": "123-456-7890"},
        ],
    }
    cfg.update(overrides or {})
    path = tmp_path / "sources.yaml"
    path.write_text(yaml.safe_dump(cfg))
    return path


def test_example_sources_config_loads():
    from .conftest import ROOT

    config = load_sources_config(ROOT / "configs" / "sources_example.yaml")
    assert [type(s).__name__ for s in config.sources] == ["MetaSource", "GoogleAdsSource"]
    assert config.sources[1].channel_map == {"SHOPPING": "google_pmax"}
    assert config.model_config.name == "from_sources.yaml"


@pytest.mark.parametrize(
    "overrides, message",
    [
        (
            {"sources": [{"type": "meta", "account_id": "1", "access_token": "x"}]},
            "looks like a credential",
        ),
        ({"google_ads_client_secret": "x"}, "looks like a credential"),
        ({"sources": [{"type": "tiktok"}]}, "must be 'meta' or 'google_ads'"),
        ({"sources": [{"type": "meta"}]}, "needs account_id"),
        ({"sources": [{"type": "google_ads", "customer_id": "12"}]}, "10 digits"),
        ({"sources": [{"type": "meta", "account_id": "1", "colour": "red"}]}, "unknown keys"),
        ({"week_start": "funday"}, "weekday"),
        ({"end_date": "2024-01-01"}, "before start_date"),
        ({"model_config": "m.yaml"}, "needs a 'sales' section"),
    ],
)
def test_invalid_sources_config(tmp_path, overrides, message):
    with pytest.raises(SourcesConfigError, match=message):
        load_sources_config(write_sources(tmp_path, overrides))


def test_aligned_range_snaps_to_full_weeks(tmp_path):
    config = load_sources_config(
        write_sources(tmp_path, {"start_date": "2025-01-08", "end_date": "2025-02-05"})
    )
    start, end, notes = aligned_range(config, today=date(2025, 6, 1))
    assert (start, end) == (date(2025, 1, 13), date(2025, 2, 2))
    assert len(notes) == 2


def test_aligned_range_stops_at_last_complete_week(tmp_path):
    config = load_sources_config(write_sources(tmp_path, {"end_date": None}))
    _, end, _ = aligned_range(config, today=date(2025, 1, 29))  # a Wednesday
    assert end == date(2025, 1, 26)


class FakeConnector:
    def __init__(self, currency, rows):
        self.currency, self.rows = currency, rows

    def account_currency(self):
        return self.currency

    def daily(self, start, end):
        return pd.DataFrame(self.rows, columns=["date", "channel", "spend", "impressions"])


def fake_factory(meta_rows, google_rows, meta_currency="INR", google_currency="INR"):
    def factory(source):
        if isinstance(source, MetaSource):
            return FakeConnector(meta_currency, meta_rows)
        return FakeConnector(google_currency, google_rows)

    return factory


def daily_rows(channel, spend_per_day, days=28, start="2025-01-06"):
    dates = pd.date_range(start, periods=days)
    return [{"date": d.strftime("%Y-%m-%d"), "channel": channel, "spend": spend_per_day * (1 + i % 3),
             "impressions": 100 * (1 + i % 5)} for i, d in enumerate(dates)]  # fmt: skip


def test_pull_end_to_end_writes_model_ready_data(tmp_path):
    """Pull -> weekly CSV + sales -> generated model config passes the tool's own checks."""
    from mmm_tool.config import load_config
    from mmm_tool.data import check_data, load_data

    sales_days = pd.date_range("2025-01-06", periods=28)
    pd.DataFrame(
        {"date": sales_days, "revenue": [1000.0 + i for i in range(28)], "avg_price": 9.5}
    ).to_csv(tmp_path / "sales.csv", index=False)
    path = write_sources(
        tmp_path,
        {
            "currency": "inr",
            "sales": {"path": "sales.csv", "date_column": "date", "target_column": "revenue",
                      "control_columns": ["avg_price"]},
            "model_config": "model.yaml",
        },
    )  # fmt: skip
    factory = fake_factory(
        daily_rows("meta", 10.0),
        daily_rows("google_search", 20.0) + daily_rows("youtube", 0.0),  # youtube never spent
    )
    result = pull(load_sources_config(path), today=date(2025, 6, 1), factory=factory)

    assert result.channels == ["google_search", "meta"]
    assert any("youtube" in w for w in result.warnings)
    out = pd.read_csv(tmp_path / "media.csv")
    assert list(out["week"]) == ["2025-01-06", "2025-01-13", "2025-01-20", "2025-01-27"]
    assert out["revenue"].iloc[0] == sum(1000.0 + i for i in range(7))  # summed per week
    assert out["avg_price"].iloc[0] == 9.5  # averaged per week

    model = yaml.safe_load((tmp_path / "model.yaml").read_text())
    assert model["spend_columns"] == ["google_search_spend", "meta_spend"]
    assert model["media_columns"] == ["google_search_impressions", "meta_impressions"]
    config = load_config(tmp_path / "model.yaml")
    report = check_data(load_data(config), config)  # the tool accepts what pull produced
    assert report.n_periods == 4


def test_pull_rejects_mixed_currencies(tmp_path):
    factory = fake_factory(daily_rows("meta", 1.0), daily_rows("google_search", 1.0), "INR", "USD")
    with pytest.raises(ConnectorError, match="different currencies"):
        pull(load_sources_config(write_sources(tmp_path)), today=date(2025, 6, 1), factory=factory)


def test_pull_rejects_unexpected_currency(tmp_path):
    factory = fake_factory(daily_rows("meta", 1.0), daily_rows("google_search", 1.0), "USD", "USD")
    with pytest.raises(ConnectorError, match="expects INR"):
        pull(load_sources_config(write_sources(tmp_path, {"currency": "INR"})), today=date(2025, 6, 1), factory=factory)  # fmt: skip


def test_pull_cli_reports_missing_credentials(tmp_path, monkeypatch, capsys):
    from mmm_tool.cli import main

    monkeypatch.chdir(tmp_path)  # no .env here
    monkeypatch.delenv("META_ACCESS_TOKEN", raising=False)
    path = write_sources(tmp_path, {"sources": [{"type": "meta", "account_id": "act_1"}]})
    assert main(["pull", str(path)]) == 1
    assert "META_ACCESS_TOKEN" in capsys.readouterr().err


def test_pull_cli_uses_dotenv_and_succeeds(tmp_path, monkeypatch, capsys):
    from mmm_tool.cli import main
    from mmm_tool.connectors import sources

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("META_ACCESS_TOKEN", raising=False)
    (tmp_path / ".env").write_text(f"META_ACCESS_TOKEN={META_TOKEN}\n")
    seen = {}

    def factory(source):
        import os

        seen["token_loaded"] = os.environ.get("META_ACCESS_TOKEN") == META_TOKEN
        return FakeConnector("INR", daily_rows("meta", 5.0))

    monkeypatch.setattr(sources, "default_factory", factory)
    path = write_sources(tmp_path, {"sources": [{"type": "meta", "account_id": "act_1"}]})
    assert main(["pull", str(path)]) == 0
    assert seen["token_loaded"]
    out = capsys.readouterr().out
    assert "Pulled 4 weeks" in out and META_TOKEN not in out
