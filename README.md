# mmm-tool

A config-driven **Bayesian Marketing Mix Modelling (MMM)** tool built on Google's [Meridian](https://developers.google.com/meridian). Point it at a weekly CSV of sales and media spend (national or by region), and it estimates each marketing channel's incremental contribution, its ROI with credible intervals, its marginal ROI, and how long its effect lasts.

Meridian provides the model. This project adds what's needed to run it repeatably on real data: validated YAML configs, data-quality checks before any fitting, convergence gating, and a standard set of reports per run.

## What it does

```
weekly CSV + YAML config
        │
        ▼
  mmm-tool check ── config validation + data-quality checks (seconds, no fitting)
        │
        ▼
  mmm-tool fit ──── Meridian model: adstock + Hill saturation + controls + time-varying baseline
        │           NUTS sampling on the full dataset
        │           convergence + fit check: divergences, r-hat, R², MAPE
        ▼
  outputs/run_<timestamp>/
        channels.csv          spend, incremental outcome, shares, ROI (94% interval), mROI, CPIK
        convergence.csv       r-hat per parameter group
        model_fit.png         predicted vs actual, with baseline
        roi.png               ROI per channel with credible intervals
        meridian_report.html  Meridian's own interactive model summary
        posterior.nc          posterior samples (ArviZ / NetCDF)
        model.pkl             fitted Meridian model (pickle)
        run_info.json         settings used + convergence and fit metrics
```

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

x1 returns about 2.7× more per unit of spend than x2. Both channels still return more than they cost at the margin (marginal ROI > 1), so neither is saturated.

**Model fit:** predicted sales (blue, 94% band), actual sales (black), and the baseline without any media (green)

![Model fit](docs/images/model_fit.png)

**ROI by channel**, with 94% credible intervals (dotted line = break-even)

![ROI by channel](docs/images/roi.png)

## Design decisions

- **Configs are data, not code.** Each model is a YAML file of paths, column names and settings, read with `yaml.safe_load` and checked against an allowlist of keys. A config cannot execute code; a test asserts this.
- **Fail fast on bad data.** `check` runs in seconds and blocks on missing values, duplicate dates (or geo/date pairs), geos with different date ranges, negative media, zero-spend channels and unknown columns. It warns about what makes MMM unreliable as channels are added: too little history per channel, near-constant spend, channels under 2% of budget, and highly correlated channels the model cannot separate.
- **Catch unit mistakes before they bias ROI.** Meridian's default ROI prior has a median around 1.2. If spend is recorded in thousands while revenue is in units, every channel's ROI is pulled down by that prior. `check` flags a target-to-spend ratio above 50x as a likely unit mismatch. I found this by prototyping on the original demo data, where it cut R² to 0.03.
- **Automatic baseline flexibility.** Meridian models seasonality and trend through "knots" in a time-varying baseline. One knot (Meridian's national default) underfits (R² 0.75 on the demo data); 60 knots starts to hurt convergence. `knots: auto` uses one knot per ~9 weeks, which gave R² 0.95 with clean convergence. It can be overridden per config.
- **Convergence gates the result.** `fit` exits with code 2 if there are divergences or any r-hat ≥ 1.2 (Meridian's threshold), so a scheduled job cannot silently publish an unconverged model.
- **National or geo-level data.** Set `geo_column` and `population_column` to fit Meridian's hierarchical geo model, which gives far more signal per channel than one national series.
- **Thin layer over the library.** All Meridian calls live in `model.py` and `report.py`, and the dependency is pinned to a minor version (`>=2.3.0,<2.4`) so upgrades are deliberate.

## Quick start

Requires [uv](https://docs.astral.sh/uv/). Python 3.13; Meridian pulls in TensorFlow and JAX (about 1 GB).

```bash
git clone https://github.com/Arkabrata/MMM.git && cd MMM
uv sync
uv run mmm-tool check configs/example.yaml       # validate config and data
uv run mmm-tool fit configs/example.yaml --quick # ~15 s pipeline test, not for decisions
uv run mmm-tool fit configs/example.yaml         # full fit, ~40 s on the demo data
```

## Using your own data

1. Put a CSV in `data/`. National data has one row per week; geo data has one row per region per week, plus a population column.
2. Include a date column, the target (revenue, or a non-revenue KPI such as units with `kpi_type: non_revenue`), **spend per channel in the same currency as revenue**, and optionally an exposure column per channel (impressions, GRPs, clicks) and controls (promotions, holidays, price).
3. Copy [`configs/template_many_channels.yaml`](configs/template_many_channels.yaml) and fill in your column names. There is no fixed limit on channels.
4. Run `check`, fix errors, read the warnings, then `fit`.

Config options: carryover shape (`geometric` or `binomial`), max carryover lag, baseline knots, an optional ROI prior (`LogNormal(mu, sigma)`, e.g. from past experiments), and sampler settings. See [`configs/example.yaml`](configs/example.yaml) for the annotated format.

Everything in `data/` (except the demo file) and `outputs/` is git-ignored, so real data is never committed by accident.

> `model.pkl` is a Python pickle, which is how Meridian saves models. Loading a pickle can run code, so only load model files you created yourself. `posterior.nc` contains just the posterior samples and is safe to share and open with ArviZ.

## Project layout

```
src/mmm_tool/
  config.py   load + validate YAML configs
  data.py     load CSV + data-quality checks (national and geo)
  model.py    build Meridian input data and model spec, fit, diagnose
  report.py   tables, plots, HTML report, saved model, run metadata
  cli.py      `mmm-tool check` / `mmm-tool fit`
configs/      example and many-channel template
data/         input CSVs (demo dataset included)
tests/        unit tests + end-to-end fit tests
```

## Tests

```bash
uv run pytest            # 50 fast tests: configs, data checks, Meridian input building, CLI (~10 s)
uv run pytest -m slow    # end-to-end fits: national demo data and a 3-region geo model (~35 s)
uv run ruff check .
```

## Roadmap

- Budget optimisation with Meridian's optimizer: recommended spend split for a given total budget
- ROI calibration from lift tests and experiments
- Reach and frequency inputs for video channels
- Holdout validation for out-of-sample accuracy

## Credits and license

MIT licensed, see [LICENSE](LICENSE).

Modelling is done by [Google Meridian](https://github.com/google/meridian) (Apache 2.0). This project is independent and not affiliated with or endorsed by Google. The demo dataset is derived from [pymc-marketing](https://github.com/pymc-labs/pymc-marketing) (Apache 2.0); see [data/README.md](data/README.md).
