# Data connectors: Meta and Google Ads

`mmm-tool pull` reads daily spend and impressions per campaign from the ad platforms, maps campaigns to channels and writes one row per week. It can also join your sales data and write a model config ready for `check` and `fit`.

```bash
cp .env.example .env               # fill in credentials (git-ignored, never committed)
cp configs/sources_example.yaml configs/sources.yaml   # set accounts, dates, channel rules
uv run mmm-tool pull configs/sources.yaml
uv run mmm-tool check configs/from_sources.yaml
```

The same is available on the **Data sources** page of the web UI, which shows which credentials are set (names only) and pulls with one click.

## Credentials

Credentials are read from environment variables, or from a `.env` file in the project folder (git-ignored and excluded from the Docker image). The sources config refuses keys that look like credentials, so they can't be committed by accident. Tokens are sent in request headers, not URLs, and are removed from any error message.

Use read-only access: the connectors only read reporting data.

### Meta (Facebook, Instagram)

| Variable | What it is |
|---|---|
| `META_ACCESS_TOKEN` | Access token with the `ads_read` permission on the ad accounts you pull |

Recommended setup for scheduled pulls (a System User token does not expire):

1. In [Meta for Developers](https://developers.facebook.com/), create an app (type *Business*) and add the **Marketing API** product.
2. In **Business Settings → Users → System users**, add a system user and assign it the ad account(s) with *View performance* access.
3. **Generate new token** for the system user, choose your app and the `ads_read` permission.

A user token from the Graph API Explorer also works for a quick test, but expires after about 60 days. New apps start with limited Marketing API access, which is enough for reading your own accounts at modest volume.

The account ID is in Ads Manager (`act_` prefix optional in the config).

### Google Ads (Search, YouTube, Display, Performance Max, Shopping, Demand Gen)

| Variable | What it is |
|---|---|
| `GOOGLE_ADS_DEVELOPER_TOKEN` | From **Tools → API Center** of a Google Ads *manager* account |
| `GOOGLE_ADS_CLIENT_ID` / `GOOGLE_ADS_CLIENT_SECRET` | OAuth client from a Google Cloud project with the Google Ads API enabled |
| `GOOGLE_ADS_REFRESH_TOKEN` | Refresh token for a Google user with access to the account, scope `https://www.googleapis.com/auth/adwords` |
| `GOOGLE_ADS_LOGIN_CUSTOMER_ID` | Optional: the manager account ID, when you reach client accounts through it |

1. **Developer token:** in a manager account, open API Center and apply. A new token has *Test* access, which only works with test accounts; apply for **Basic access** to read real accounts (Google reviews the application).
2. **OAuth client:** in Google Cloud Console, enable the *Google Ads API*, configure the consent screen, and create an OAuth client ID (type *Desktop app*).
3. **Refresh token:** run an OAuth flow once with that client and the `adwords` scope, signed in as a user with access to the Google Ads account. Google's client libraries include a `generate_user_credentials` example for this, and the OAuth 2.0 Playground works if you enter your own client ID and secret.

YouTube ads are Google Ads campaigns (type *VIDEO*, and *DEMAND_GEN*), so they come through this connector. Default channel mapping, which `channel_map` can override:

| Campaign type | Channel |
|---|---|
| SEARCH | `google_search` |
| VIDEO | `youtube` |
| DISPLAY | `google_display` |
| PERFORMANCE_MAX | `google_pmax` |
| SHOPPING | `google_shopping` |
| DEMAND_GEN, DISCOVERY | `google_demand_gen` |
| MULTI_CHANNEL (app) | `google_app` |
| anything else | `google_other` |

`campaign_rules` (name contains text) are applied before the type mapping, e.g. to split brand from generic search.

## What the pull does

- **Whole weeks only:** the start moves forward to the first full week and the end back to the last full week, so no week is partly missing. Weeks are labelled by their first day (`week_start`, default Monday).
- **Every week appears**, with zeros for channels that didn't run. Channels with no spend at all in the period are dropped (with a warning).
- **One currency:** every account's currency is checked; the pull stops if they differ or don't match `currency` in the config. Convert spend to one currency before modelling.
- **Several accounts** can feed the same channel name; their spend is added up.
- **Sales join (optional):** your sales CSV can be daily or weekly. The target is summed per week and controls are averaged; weeks without sales data are dropped (with a warning).
- **Model config (optional):** uses impressions as the media variable and spend for ROI, with the tool's default model settings. Review it before fitting.
- **Retries:** rate limits (HTTP 429/5xx and Meta's throttling codes) are retried with backoff. Long ranges are split into chunks (30 days for Meta, a year for Google Ads).

## API versions

Defaults are Meta Marketing API **v27.0** and Google Ads API **v26** (current as of December 2026). Both platforms retire old versions regularly; when one is retired, set `api_version` on the source (e.g. `api_version: v28.0`) or update the default in the connector module.

## Limits

- National data only: no per-region breakdown yet (Meta `region` / Google `geographic_view` would be needed for geo models).
- Spend and impressions only; reach and frequency are not pulled.
- The connectors are tested against recorded response formats from the platforms' documentation, not against live accounts. Run a first pull for a short date range and compare totals with Ads Manager / the Google Ads UI before relying on it.
