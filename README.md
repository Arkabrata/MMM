# mmm-tool

A **Bayesian Marketing Mix Modelling (MMM)** tool built on Google's [Meridian](https://developers.google.com/meridian), with a **budget optimiser** and a **web interface**. Give it a weekly CSV of sales and media spend (national or by region), and it estimates each channel's incremental contribution, its ROI with credible intervals, and its marginal ROI. It then recommends how to re-split the budget to get more out of the same spend.

Meridian provides the model. This project adds what's needed to use it repeatably on real data: validated configs, data-quality checks before any fitting, convergence gating, standard reports, scenario planning, and a UI for people who don't use the command line.

![Budget optimiser](docs/images/ui_optimiser.png)

## What it does

```
weekly CSV + YAML config          (or upload a CSV in the web UI)
        │
        ▼
  check ──── config validation + data-quality checks (seconds, no fitting)
        │
        ▼
  fit ────── Meridian model: adstock + Hill saturation + controls + time-varying baseline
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

Every step is available from the command line (`mmm-tool check | fit | optimize`) and from the web UI (`mmm-tool ui`).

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

## Web interface

`uv run mmm-tool ui` opens a local Streamlit app with three pages:

- **Fit a model**: pick a config, or upload a CSV and choose the date, outcome, spend and control columns (guessed from column names). Data checks run straight away; then fit with one click.
- **Results**: headline metrics, an interactive model-fit chart, and a channel table and ROI chart with credible intervals for any past run, plus downloads.
- **Budget optimiser**: choose a goal (fixed budget, target ROI or target marginal ROI), set global or per-channel limits in an editable table, and see the new allocation, response curves and profit impact. Results can be downloaded or saved to the run folder.

![Results page](docs/images/ui_results.png)

## Design decisions

- **Configs are data, not code.** Each model is a YAML file of paths, column names and settings, read with `yaml.safe_load` and checked against an allowlist of keys. A config cannot execute code; a test asserts this.
- **Fail fast on bad data.** `check` runs in seconds and blocks on missing values, duplicate dates (or geo/date pairs), geos with different date ranges, negative media, zero-spend channels and unknown columns. It warns about what makes MMM unreliable as channels are added: too little history per channel, near-constant spend, channels under 2% of budget, and highly correlated channels the model cannot separate.
- **Catch unit mistakes before they bias ROI.** Meridian's default ROI prior has a median around 1.2. If spend is recorded in thousands while revenue is in units, every channel's ROI is pulled down by that prior. `check` flags a target-to-spend ratio above 50x as a likely unit mismatch. I found this by prototyping on the original demo data, where it cut R² to 0.03.
- **Automatic baseline flexibility.** Meridian models seasonality and trend through "knots" in a time-varying baseline. One knot (Meridian's national default) underfits (R² 0.75 on the demo data); 60 knots starts to hurt convergence. `knots: auto` uses one knot per ~9 weeks, which gave R² 0.95 with clean convergence.
- **Convergence gates the result.** `fit` exits with code 2 if there are divergences or any r-hat ≥ 1.2 (Meridian's threshold), so a scheduled job cannot silently publish an unconverged model. The UI warns before optimising on a quick or unconverged run.
- **Optimise within realistic limits.** Recommendations are bounded per channel (default ±30% of current spend), because response curves are least reliable far from the spend levels the model has seen. Each channel keeps its historical weekly pattern and cost per unit; only its total changes.
- **Safe model loading.** Meridian saves models as pickles, which can run code when loaded. The UI only loads `model.pkl` from run folders this tool created under `outputs/` and never unpickles uploaded files. `posterior.nc` holds the samples in a safe format.
- **One pipeline, two front ends.** The CLI and UI call the same `run_fit` and `optimize` functions; the UI renders charts from each run's CSVs, so browsing results never needs the model in memory.

## Quick start

Requires [uv](https://docs.astral.sh/uv/). Python 3.13; Meridian pulls in TensorFlow and JAX (about 1 GB).

```bash
git clone https://github.com/Arkabrata/MMM.git && cd MMM
uv sync
uv run mmm-tool ui                                  # web interface at http://localhost:8501
```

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

## Project layout

```
src/mmm_tool/
  config.py     load + validate YAML configs
  data.py       load CSV + data-quality checks (national and geo)
  model.py      build Meridian input data and model spec, fit, diagnose
  report.py     tables, plots, HTML report, saved model, run metadata
  pipeline.py   fit → diagnose → write outputs (shared by CLI and UI)
  optimize.py   budget scenarios, bounds, response curves, plots
  app.py        Streamlit web interface
  cli.py        `mmm-tool check | fit | optimize | ui`
configs/        example and many-channel template
data/           input CSVs (demo dataset included)
tests/          unit, UI and end-to-end tests
```

## Tests

```bash
uv run pytest            # 63 fast tests: configs, data checks, Meridian inputs, optimiser rules, UI pages (~6 s)
uv run pytest -m slow    # 5 end-to-end tests: national and geo fits, three optimisation scenarios (~40 s)
uv run ruff check .
```

UI tests use Streamlit's headless `AppTest` runner, including a CSV upload that checks column guessing, config generation and data checks.

## Roadmap

- ROI calibration from lift tests and experiments
- Reach and frequency inputs for video channels
- Holdout validation for out-of-sample accuracy
- Forward-looking planning: optimise a future period with a planned flighting pattern

## Credits and license

MIT licensed, see [LICENSE](LICENSE).

Modelling and optimisation are done by [Google Meridian](https://github.com/google/meridian) (Apache 2.0). The UI uses [Streamlit](https://streamlit.io) and [Altair](https://altair-viz.github.io). This project is independent and not affiliated with or endorsed by Google. The demo dataset is derived from [pymc-marketing](https://github.com/pymc-labs/pymc-marketing) (Apache 2.0); see [data/README.md](data/README.md).
