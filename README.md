# mmm-tool

In-house Marketing Mix Modelling (MMM) tool. It uses [pymc-marketing](https://github.com/pymc-labs/pymc-marketing) (Apache 2.0) as a library and adds config files, data checks, diagnostics and standard reports on top.

## Setup

Needs [uv](https://docs.astral.sh/uv/). From this folder:

```bash
uv sync
```

## Usage

Check a config and its data without fitting (takes seconds):

```bash
uv run mmm-tool check configs/example.yaml
```

Test the whole pipeline quickly (about a minute, results not reliable):

```bash
uv run mmm-tool fit configs/example.yaml --quick
```

Full fit (a few minutes; longer with many channels):

```bash
uv run mmm-tool fit configs/example.yaml
```

Each fit writes a timestamped folder in `outputs/` containing:

| File | Contents |
|---|---|
| `channels.csv` | Spend, contribution, shares and ROAS (with 94% interval) per channel |
| `parameters.csv` | Posterior summary of adstock/saturation parameters |
| `model_fit.png` | Predicted vs observed target |
| `contributions_over_time.png` | Baseline, channels, controls and seasonality over time |
| `model.nc` | Fitted model; reload with `MMM.load("model.nc")` |
| `run_info.json` | Settings used and convergence results |

`fit` exits with code 2 if the model did not converge, so scripts and schedulers can detect it.

## Using your own data

1. Put a CSV in `data/` with one row per week: a date column, the target (e.g. revenue), one spend column per channel, and any controls (promos, holidays, price).
2. Copy `configs/template_many_channels.yaml` and fill in your column names.
3. Run `check`, fix any errors, read the warnings, then `fit`.

Data and outputs are git-ignored by default so business data is not committed by accident. Only `data/example_weekly.csv` is tracked.

### Adding channels

Add columns to `channel_columns`; there is no fixed limit. The data checks warn about the usual problems with many channels: too little history for the number of channels, channels whose spend barely varies, very small channels, and pairs of channels that move together (the model cannot separate those; merge them or calibrate with lift tests).

## Project layout

```
src/mmm_tool/
  config.py   load + validate YAML configs (plain data only; configs cannot run code)
  data.py     load CSV + data quality checks
  model.py    build, fit and diagnose the pymc-marketing model
  report.py   tables, plots, saved model
  cli.py      `mmm-tool` command
configs/      one YAML per model
data/         input CSVs
outputs/      run results
tests/        `uv run pytest` (fast) / `uv run pytest -m slow` (fits a model)
```

## Upgrading pymc-marketing

The dependency is pinned to `>=1.6.0,<1.7` because its API changes between minor releases. To upgrade, raise the pin in `pyproject.toml`, run `uv sync`, then `uv run pytest -m "slow or not slow"`.

## License

pymc-marketing is licensed under Apache 2.0. If this tool is ever distributed outside the company, include its license notice and do not use the PyMC name or branding.
