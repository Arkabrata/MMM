# mmm-tool

A **Bayesian Marketing Mix Modelling (MMM)** tool built on Google's [Meridian](https://developers.google.com/meridian), with a **budget optimiser** and a **web interface**. Give it a weekly CSV of sales and media spend (national or by region), and it estimates each channel's incremental contribution, its ROI with credible intervals, and its marginal ROI. It can be calibrated with lift-test results, and then recommends how to re-split the budget to get more out of the same spend.

Meridian provides the model. This project adds what's needed to use it repeatably on real data: connectors for Meta and Google Ads, validated configs, data-quality checks before any fitting, lift-test calibration, convergence gating, standard reports, scenario planning, and a React web app for people who don't use the command line.

![Budget optimiser](docs/images/ui_optimiser.png)

## What it does

```
Meta / Google Ads APIs ── pull ──▶ weekly CSV + YAML config     (or upload a CSV in the web UI)
        │
        ▼
  check ──── config validation + data-quality checks (seconds, no fitting)
        │
        ▼
  fit ────── Meridian model: adstock + Hill saturation + controls + time-varying baseline
        │    optional lift-test calibration of channel ROI priors
        │    NUTS sampling on the full dataset; gated on divergences and r-hat
        ▼
  outputs/run_<timestamp>/
        channels.csv          spend, incremental outcome, shares, ROI (94% interval), mROI, CPIK
        fit.csv / *.png       predicted vs actual, ROI chart
        meridian_report.html  Meridian's interactive model summary
        posterior.nc          posterior samples (ArviZ / NetCDF)
        model.pkl             fitted model, used by the optimiser
        │
        ▼
  optimize ─ best split of a fixed budget, or how much to spend to keep ROI above a target
             per-channel min/max limits; response curves with uncertainty
             → optimisations/opt_<timestamp>/ (allocation, curves, Meridian HTML report)
```

Every step is available from the command line (`mmm-tool pull | check | fit | optimize`) and from the web UI (`mmm-tool ui`).

## Example results

On the [demo dataset](data/README.md) (179 weeks, 2 channels, simulated with known carryover rates), a full fit takes about 40 seconds on a laptop, converges cleanly (0 divergences, worst r-hat 1.002), explains 94.5% of weekly variation (MAPE 4.0%) and recovers the true carryover:

| Carryover rate | True | Estimated |
|---|---|---|
| Channel x1 | 0.40 | 0.41 |
| Channel x2 | 0.20 | 0.16 |

| Channel | Share of spend | Share of media-driven sales | ROI (94% interval) | Marginal ROI |
|---|---|---|---|---|
| x1 | 66% | 84% | 6.18 (5.12 – 7.40) | 3.72 |
| x2 | 34% | 16% | 2.32 (2.06 – 2.60) | 1.41 |

![Model fit](docs/images/model_fit.png)

### Budget optimisation

Keeping the same total budget and letting each channel move by at most ±30%, the optimiser shifts spend from x2 to x1:

| Channel | Current spend | Optimised spend | Change |
|---|---|---|---|
| x1 | 55,330 | 64,020 | +16% |
| x2 | 28,970 | 20,280 | −30% (at its limit) |
| **Incremental sales** | **408,823** | **425,839** | **+4.2% for the same spend** |

The response curves show why: x2 flattens out earlier, so its last units of spend return less than the next units put into x1.

<p>
  <img src="docs/images/allocation.png" width="49%" alt="Current vs optimised allocation">
  <img src="docs/images/response_curves.png" width="49%" alt="Response curves">
</p>

Other scenarios: a different total (`--budget 120000`), or a flexible budget that spends as long as ROI stays above a target (`--target-roi 4` raises spend to 140k for +37% incremental sales at ROI 4.0), or as long as marginal ROI stays above a target.

## Lift-test calibration

Observational data alone can't always separate channels that move together, or tell a channel that drives sales from one that just runs when sales are high anyway. Experiments can: geo holdouts, conversion lift studies (Meta, Google), matched-market tests. Add their results to calibrate the model:

```yaml
# in the config
lift_tests: ../data/lift_tests.csv
```

```csv
channel,start_date,end_date,roi,roi_se,incremental_outcome,incremental_outcome_se,spend
meta,2025-03-03,2025-04-27,2.4,0.5,,,
search,2025-06-02,2025-07-13,,,182000,41000,61500
```

One row per experiment, with either the measured **ROI and its standard error**, or the **incremental outcome and its standard error** (converted using the test's spend). `spend` is optional when the test falls inside the modelled period: it is then summed from the data. Several tests per channel are allowed. Use `kpi_type: non_revenue` for tests measured in conversions (requires a `revenue_per_kpi_column` in the model).

Each result goes through Meridian's `CalibrationBuilder`, which turns it into an ROI prior for that channel. It corrects for the test being run at a different spend level, at a different time, and over a window too short to capture all carryover. Those corrections widen the uncertainty: on the demo data, a test reporting ROI 5.96 ± 1.19 enters the model as 6.00 ± 1.70. Uncalibrated channels keep the default (or configured) prior.

The model then weighs the experiment against the observational data rather than copying it. On the demo data, a hypothetical x2 test that agrees with the model (ROI 2.5 ± 0.3) leaves x2's ROI at 2.35. One that disagrees (ROI 4.0 ± 0.3) pulls it from 2.32 to 2.70, a large move but not all the way, because 3½ years of data point the other way. Calibrated runs are marked in the Results page, and `calibration.csv` in the run folder records each test before and after adjustment.

`check` validates the file before any fitting: unknown channels, bad dates, missing standard errors, tests outside the data without a spend, and significantly negative results (which can't be used as ROI priors) are all reported up front. Try it with `configs/example_calibrated.yaml`.

## Web interface

`uv run mmm-tool ui` serves a React web app (and the API behind it) at http://localhost:8501:

- **Runs**: every fitted model with status (converged, quick test, calibrated, geo), spend, media ROI and fit quality.
- **New model**: a three-step flow. Pick a config, or upload a CSV and map its columns (date, outcome, spend, controls, region; guessed from names), optionally with a lift-test CSV and an ROI prior. Data and lift-test checks run straight away, then the fit runs as a **background job** with a live log; you can leave the page and come back.
- **Run results**: headline metrics, an interactive predicted-vs-actual chart with the no-media baseline, a channel table with ROI intervals and marginal ROI, an ROI chart, lift-test calibration before and after adjustment, saved scenarios and downloads (including Meridian's HTML report).
- **Budget optimiser**: fixed budget, target ROI or target marginal ROI; global and per-channel limits; current vs optimised spend, response curves with uncertainty and the outcome, ROI and profit impact. Save to the run or download as CSV.
- **Data sources**: which Meta and Google Ads credentials are set (names only) and a one-click pull that previews the weekly data and links straight to fitting it.

![Runs dashboard](docs/images/ui_runs.png)

![Run results](docs/images/ui_results.png)

**How it's built.** A FastAPI backend (`src/mmm_tool/api/`) wraps the same functions the CLI uses; fits and data pulls run on a single background worker so requests never block, and the UI polls for progress. The frontend (`frontend/`) is React 19 + TypeScript, built with Vite, styled with Tailwind CSS, with Recharts for charts and TanStack Query for data fetching. `mmm-tool ui` serves the built app and the API from one process; the interactive API docs are at `/api/docs`.

## Design decisions

- **Configs are data, not code.** Each model is a YAML file of paths, column names and settings, read with `yaml.safe_load` and checked against an allowlist of keys. A config cannot execute code; a test asserts this.
- **Fail fast on bad data.** `check` runs in seconds and blocks on missing values, duplicate dates (or geo/date pairs), geos with different date ranges, negative media, zero-spend channels and unknown columns. It warns about what makes MMM unreliable as channels are added: too little history per channel, near-constant spend, channels under 2% of budget, and highly correlated channels the model cannot separate.
- **Catch unit mistakes before they bias ROI.** Meridian's default ROI prior has a median around 1.2. If spend is recorded in thousands while revenue is in units, every channel's ROI is pulled down by that prior. `check` flags a target-to-spend ratio above 50x as a likely unit mismatch. I found this by prototyping on the original demo data, where it cut R² to 0.03.
- **Automatic baseline flexibility.** Meridian models seasonality and trend through "knots" in a time-varying baseline. One knot (Meridian's national default) underfits (R² 0.75 on the demo data); 60 knots starts to hurt convergence. `knots: auto` uses one knot per ~9 weeks, which gave R² 0.95 with clean convergence.
- **Convergence gates the result.** `fit` exits with code 2 if there are divergences or any r-hat ≥ 1.2 (Meridian's threshold), so a scheduled job cannot silently publish an unconverged model. The UI warns before optimising on a quick or unconverged run.
- **Experiments calibrate, they don't override.** Lift tests become priors (after Meridian's spend, recency and duration adjustments) rather than fixed values, so a single noisy test can't dominate years of data, and conflicting evidence shows up as a wider interval instead of a silent overwrite.
- **Optimise within realistic limits.** Recommendations are bounded per channel (default ±30% of current spend), because response curves are least reliable far from the spend levels the model has seen. Each channel keeps its historical weekly pattern and cost per unit; only its total changes.
- **Safe model loading.** Meridian saves models as pickles, which can run code when loaded. The UI only loads `model.pkl` from run folders this tool created under `outputs/` and never unpickles uploaded files. `posterior.nc` holds the samples in a safe format.
- **One pipeline, two front ends.** The CLI and the web app call the same `run_fit`, `optimize` and `pull` functions. Long work runs as background jobs (one at a time, since a fit uses most of the CPU) with live logs, and the UI renders charts from each run's CSVs, so browsing results never loads a model.
- **The API only touches the project's own files.** Every config, run and file a request names is matched against a strict pattern and resolved inside `configs/`, `data/uploads/` or `outputs/`; downloads are allow-listed (never `model.pkl`), uploads are CSV only, and credentials are reported as set/unset, never returned.

## Quick start

Requires [uv](https://docs.astral.sh/uv/) and, for the web app, [Node.js](https://nodejs.org/) 20+. Python 3.13; Meridian pulls in TensorFlow and JAX (about 1 GB).

```bash
git clone https://github.com/Arkabrata/MMM.git && cd MMM
uv sync
npm --prefix frontend ci && npm --prefix frontend run build   # builds the web app into the package
uv run mmm-tool ui                                            # web app at http://localhost:8501
```

For frontend development, run `uv run mmm-tool ui --headless` and `npm --prefix frontend run dev` side by side; Vite serves the app with hot reload on port 5173 and forwards `/api` to the backend.

Or from the command line:

```bash
uv run mmm-tool check configs/example.yaml          # validate config and data
uv run mmm-tool fit configs/example.yaml            # full fit, ~40 s on the demo data
uv run mmm-tool optimize outputs/run_<timestamp>    # best split of the same budget, ±30% per channel
uv run mmm-tool optimize outputs/run_<timestamp> --budget 120000 --max-increase 0.5 --channel-bound x2=1:0
```

`--channel-bound CHANNEL=MAX_CUT:MAX_INCREASE` sets limits for one channel (as fractions), e.g. `x2=1:0` allows x2 to be cut completely but not increased. `fit --quick` runs a ~15 s pipeline test that is not for decisions.

## Using your own data

1. Put a CSV in `data/`. National data has one row per week; geo data has one row per region per week, plus a population column.
2. Include a date column, the target (revenue, or a non-revenue KPI such as units with `kpi_type: non_revenue`), **spend per channel in the same currency as revenue**, and optionally an exposure column per channel (impressions, GRPs, clicks) and controls (promotions, holidays, price).
3. Either upload it in the UI, or copy [`configs/template_many_channels.yaml`](configs/template_many_channels.yaml) and fill in your column names. There is no fixed limit on channels.
4. Run the checks, fix errors, read the warnings, then fit.

Config options: carryover shape (`geometric` or `binomial`), max carryover lag, baseline knots, an optional ROI prior (`LogNormal(mu, sigma)`, e.g. from past experiments), and sampler settings. See [`configs/example.yaml`](configs/example.yaml) for the annotated format.

Everything in `data/` (except the demo file) and `outputs/` is git-ignored, so real data is never committed by accident. Files uploaded through the UI are saved to `data/uploads/`.

### Getting data in

**Built-in connectors for Meta and Google Ads (including YouTube).** `mmm-tool pull` reads daily campaign spend and impressions through the Meta Marketing API and the Google Ads API, maps campaigns to channels (by campaign type and optional name rules, e.g. brand vs generic search, prospecting vs retargeting), and writes one row per week. It can join your sales CSV and write a model config ready to `check` and `fit`:

```bash
cp .env.example .env                                   # credentials, git-ignored
uv run mmm-tool pull configs/sources_example.yaml      # after editing accounts and dates
```

Credentials come only from environment variables or `.env`, never from config files, and are kept out of URLs, logs and the Docker image. The pull uses whole weeks, checks every account reports the same currency, and drops channels with no spend. See [docs/connectors.md](docs/connectors.md) for creating credentials and the channel mapping. The **Data sources** page in the UI does the same with one click.

For other platforms (TikTok, DV360, Amazon...), export weekly spend or load it through a pipeline tool (Fivetran, Airbyte, Supermetrics, Funnel) into a warehouse, then produce the same CSV shape: one row per week (and region, for geo models), spend in the same currency as revenue.

## Deploying for a team

The repo ships a `Dockerfile` and `docker-compose.yml`, so another team can run the web UI on their own server or cloud VM without installing Python. A Node stage builds the React app; the final image is Python 3.13 slim with dependencies installed from `uv.lock` (`uv sync --frozen --no-dev`), runs as a non-root user and serves the app and API on port 8501.

```bash
docker compose up -d --build        # build and start; UI at http://<host>:8501
docker compose logs -f              # fit progress and errors
```

Or with plain Docker:

```bash
docker build -t mmm-tool .
docker run -d --init -p 8501:8501 -e MMM_APP_PASSWORD='choose-a-password' \
  -v mmm-data:/app/data -v mmm-outputs:/app/outputs mmm-tool
```

**Volumes.** `/app/data` holds data files and CSVs uploaded in the UI (`data/uploads/`); `/app/outputs` holds fitted runs. Mount both so work survives container restarts and upgrades. A new named volume starts with the demo data from the image; a bind mount (`-v ./data:/app/data`) hides it, so copy in your own CSVs. To use your own configs, mount a folder over `/app/configs`. CLI commands run in the same container, e.g. `docker compose exec mmm-tool mmm-tool fit configs/example.yaml`.

**Access control.** The UI has no user accounts. Set `MMM_APP_PASSWORD` (e.g. in a `.env` file next to `docker-compose.yml`) and the app shows a sign-in screen first (the API rejects requests without a valid session cookie); leave it unset and the app opens straight away, as it does locally. The password is compared in constant time and never logged. This is a basic gate, not real authentication: for team use, also put the app behind your company's SSO or reverse proxy over HTTPS (for example oauth2-proxy, Cloudflare Access or Google Cloud IAP) and don't expose port 8501 directly to the internet.

**Resources.** Meridian pulls in TensorFlow and JAX, so the image is several GB. Fits run on CPU; give the container at least 2 CPUs and 4 GB RAM, and 8 GB or more for many channels or geo models (fits with many channels use several GB). If a fit dies with exit code 137, it ran out of memory: raise the limit in `docker-compose.yml`.

**Known limits.**

- **One fit at a time per instance.** Fits run on a background worker, so the app stays responsive, but they queue: a second fit waits for the first (about 40 s on the demo data, much longer for large models). Job history is kept in memory and lost on restart; finished runs are on disk. For heavy use, run several instances or run fits as batch jobs with the CLI.
- **Runs are stored on local disk** in `/app/outputs`. There is no database or object storage; back up the volume, and don't share one `outputs` volume between instances that fit at the same time.
- **`model.pkl` is a pickle**, which can run code when loaded. Only mount the app's own `outputs/` folder, never a folder other people can write files into.
- **No per-user isolation.** Everyone who can open the app sees and can use every run and upload. Use separate instances (and volumes) for teams that must not see each other's data.

## Project layout

```
src/mmm_tool/
  config.py     load + validate YAML configs
  calibration.py  lift-test loading, validation and Meridian calibrated priors
  data.py       load CSV + data-quality checks (national and geo)
  model.py      build Meridian input data and model spec, fit, diagnose
  report.py     tables, plots, HTML report, saved model, run metadata
  pipeline.py   fit → diagnose → write outputs (shared by CLI and UI)
  optimize.py   budget scenarios, bounds, response curves, plots
  api/          FastAPI backend for the web app + background job runner
  connectors/   Meta and Google Ads API connectors, sources config, weekly pull
  cli.py        `mmm-tool pull | check | fit | optimize | ui`
configs/        examples (plain and lift-test calibrated) and a many-channel template
data/           input CSVs (demo dataset included)
frontend/       React + TypeScript web app (Vite, Tailwind, Recharts, TanStack Query)
tests/          unit, API and end-to-end tests
Dockerfile, docker-compose.yml   container image and compose file for hosting the UI
```

## Tests

```bash
uv run pytest                     # 140 fast tests: configs, data checks, lift tests, connectors (mocked APIs), API endpoints, auth, path safety (~7 s)
uv run pytest -m slow             # 7 end-to-end tests: national, geo and calibrated fits, optimisation, a fit-optimise-save run through the API (~60 s)
uv run ruff check .
npm --prefix frontend test        # frontend unit tests (Vitest)
npm --prefix frontend run typecheck
```

## Roadmap

- More connectors (TikTok, DV360, a warehouse table) and region-level pulls for geo models
- Reach and frequency inputs for video channels
- Holdout validation for out-of-sample accuracy
- Forward-looking planning: optimise a future period with a planned flighting pattern

## Credits and license

MIT licensed, see [LICENSE](LICENSE).

Modelling and optimisation are done by [Google Meridian](https://github.com/google/meridian) (Apache 2.0). The web app uses [FastAPI](https://fastapi.tiangolo.com), [React](https://react.dev), [Vite](https://vite.dev), [Tailwind CSS](https://tailwindcss.com), [Recharts](https://recharts.org) and [TanStack Query](https://tanstack.com/query). This project is independent and not affiliated with or endorsed by Google. The demo dataset is derived from [pymc-marketing](https://github.com/pymc-labs/pymc-marketing) (Apache 2.0); see [data/README.md](data/README.md).
