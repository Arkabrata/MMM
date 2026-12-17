# mmm-tool

A config-driven **Bayesian Marketing Mix Modelling (MMM)** tool. Point it at a weekly CSV of sales and media spend, and it estimates how much each marketing channel contributed to sales, its return on ad spend (ROAS) with uncertainty, how long ads keep working, and where spend hits diminishing returns.

It is built on [pymc-marketing](https://github.com/pymc-labs/pymc-marketing) and adds the parts needed to run MMM repeatably on real data: validated configs, data-quality checks, convergence gating and standard reports.

## What it does

```
weekly CSV + YAML config
        │
        ▼
  mmm-tool check ── config validation + data-quality checks (seconds, no fitting)
        │
        ▼
  mmm-tool fit ──── Bayesian model (adstock + saturation + controls + seasonality)
        │           MCMC on the full dataset
        │           convergence check: divergences, r-hat, effective sample size
        ▼
  outputs/run_<timestamp>/
        channels.csv            spend, contribution, share, ROAS with 94% interval
        parameters.csv          posterior summary of media parameters
        model_fit.png           predicted vs observed
        contributions_over_time.png
        model.nc                fitted model, reloadable without refitting
        run_info.json           settings used + convergence results
```

## Example results

On the [demo dataset](data/README.md) (179 weeks, 2 channels, simulated with known parameters) the model converges cleanly (0 divergences, r-hat 1.001) and recovers the true values:

| Parameter | True | Estimated (mean) |
|---|---|---|
| Carryover, channel x1 | 0.40 | 0.40 |
| Carryover, channel x2 | 0.20 | 0.19 |
| Saturation, channel x1 | 4.0 | 4.07 |
| Saturation, channel x2 | 3.0 | 3.22 |

| Channel | Share of spend | Share of media contribution | ROAS (94% interval) |
|---|---|---|---|
| x1 | 66% | 80% | 5,028 (4,416 – 5,574) |
| x2 | 34% | 20% | 2,356 (2,164 – 2,552) |

x1 returns roughly twice as much per unit of spend as x2. (ROAS values are large because the demo's spend columns are in small scaled units.)

**Model fit**: predicted (blue, with 94% band) vs observed sales (black)

![Model fit](docs/images/model_fit.png)

**Decomposition**: baseline, each channel, controls and seasonality over time

![Contributions over time](docs/images/contributions_over_time.png)

## Design decisions

- **Configs are data, not code.** Each model is a YAML file of paths, column names and settings, read with `yaml.safe_load` and checked against an allowlist of keys. Unlike configs that name Python classes to import, a config file here cannot execute code; a test asserts this.
- **Fail fast on bad data.** `check` runs in seconds and blocks on missing values, duplicate dates, negative or zero spend and unknown columns. It warns about the issues that make MMM unreliable as channels are added: too little history per channel, near-constant spend, channels under 2% of budget, and highly correlated channels that the model cannot separate.
- **Informative priors from spend share.** Each channel's maximum-effect prior is scaled by its share of spend, following pymc-marketing's guidance. This avoids the divergences flat priors tend to cause.
- **Convergence gates the result.** `fit` exits with code 2 if any media parameter has divergences, r-hat > 1.01 or bulk ESS < 400, so a scheduled job cannot silently publish an unconverged model.
- **Fit on the full dataset.** MMM estimates are in-sample attribution; holding out recent weeks would discard the most relevant data.
- **Incremental ROAS.** Computed counterfactually with carryover included, rather than dividing contribution by spend week by week.
- **Thin layer over the library.** All pymc-marketing calls live in `model.py`, and the dependency is pinned to a minor version (`>=1.6.0,<1.7`) so upgrades are deliberate.

## Quick start

Requires [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/Arkabrata/MMM.git && cd MMM
uv sync
uv run mmm-tool check configs/example.yaml       # validate config and data
uv run mmm-tool fit configs/example.yaml --quick # ~1 min pipeline test, not for decisions
uv run mmm-tool fit configs/example.yaml         # full fit, a few minutes
```

## Using your own data

1. Put a CSV in `data/`, one row per week: a date column, the target (e.g. revenue), one spend column per channel, and any controls (promotions, holidays, price).
2. Copy [`configs/template_many_channels.yaml`](configs/template_many_channels.yaml) and fill in your column names. There is no fixed limit on channels.
3. Run `check`, address errors and read the warnings, then `fit`.

Config options: carryover shape (`geometric`, `delayed`, `weibull_pdf`, `weibull_cdf`), diminishing-returns curve (`logistic`, `hill`, `michaelis_menten`, `tanh`), max carryover lag, yearly seasonality terms and MCMC settings. See [`configs/example.yaml`](configs/example.yaml) for the annotated format.

Everything in `data/` (except the demo file) and `outputs/` is git-ignored, so real data is never committed by accident.

## Project layout

```
src/mmm_tool/
  config.py   load + validate YAML configs
  data.py     load CSV + data-quality checks
  model.py    build, fit and diagnose the pymc-marketing model
  report.py   tables, plots, saved model, run metadata
  cli.py      `mmm-tool check` / `mmm-tool fit`
configs/      example and many-channel template
data/         input CSVs (demo dataset included)
tests/        unit tests + an end-to-end fit test
```

## Tests

```bash
uv run pytest            # 28 fast tests: config validation, data checks, CLI (< 1 s)
uv run pytest -m slow    # end-to-end: fits a model and checks every output (~15 s)
uv run ruff check .
```

## Roadmap

- Budget optimisation: recommended spend split for a given total budget
- Lift-test calibration for channels that move together
- Time-slice cross-validation to check parameter stability
- HTML report combining tables and plots

## Credits and license

MIT licensed, see [LICENSE](LICENSE).

Modelling is done by [pymc-marketing](https://github.com/pymc-labs/pymc-marketing) (Apache 2.0, © The PyMC Labs Developers). This project is independent and not affiliated with or endorsed by PyMC Labs. The demo dataset comes from pymc-marketing; see [data/README.md](data/README.md).
