# Data

`example_weekly.csv` is derived from the synthetic demo dataset in [pymc-marketing](https://github.com/pymc-labs/pymc-marketing) (`data/mmm_example.csv`), © The PyMC Labs Developers, licensed under the [Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0).

**Modification:** the spend columns `x1` and `x2` are multiplied by 1,000 (and rounded to 2 decimals) so spend is in the same currency units as the target `y`. Meridian's ROI prior assumes this; with the original scaled spend, implied ROI would be in the thousands. All other columns are unchanged.

The data was simulated with known carryover rates (0.4 for `x1`, 0.2 for `x2`), which makes it useful for checking that the model recovers the truth.

Put your own CSVs in this folder. Everything here except this README and the example file is git-ignored.
