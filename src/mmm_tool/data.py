"""Load the dataset and check it is fit for an MMM before spending minutes on a fit.

Errors stop the run (the model would fail or be meaningless). Warnings are printed and the run continues, because they reduce reliability rather than break the model. Most warnings become more likely as you add channels.

Data is either national (one row per period) or geo-level (one row per geo per period, with ``geo_column`` and ``population_column`` set).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations

import pandas as pd

from mmm_tool.config import ModelConfig

MIN_PERIODS = 52  # below one year of weekly data, seasonality and carryover are guesswork
PERIODS_PER_CHANNEL = 15  # rough rule of thumb for how much history each channel needs
HIGH_CORRELATION = 0.85  # channels this correlated are hard to tell apart
MIN_SPEND_VARIATION = 0.10  # coefficient of variation; flatter spend carries little signal
MAX_PLAUSIBLE_RATIO = 50  # total target / total spend; above this spend is probably not currency


class DataError(ValueError):
    """Raised when the data cannot be used to fit a model."""


@dataclass
class DataReport:
    n_periods: int
    n_geos: int
    start: pd.Timestamp
    end: pd.Timestamp
    warnings: list[str] = field(default_factory=list)

    def print(self) -> None:
        geos = f", {self.n_geos} geos" if self.n_geos > 1 else " (national)"
        print(f"Data: {self.n_periods} periods{geos}, {self.start.date()} to {self.end.date()}")
        if self.warnings:
            print(f"\n{len(self.warnings)} data warning(s):")
            for w in self.warnings:
                print(f"  - {w}")
        else:
            print("Data checks passed.")


def load_data(config: ModelConfig) -> pd.DataFrame:
    """Read the CSV, parse dates, sort, and keep only the configured columns."""
    if not config.data_path.exists():
        raise DataError(f"Data file not found: {config.data_path}")
    df = pd.read_csv(config.data_path)

    missing = [c for c in config.all_columns if c not in df.columns]
    if missing:
        raise DataError(
            f"Columns missing from {config.data_path.name}: {missing}. "
            f"Available columns: {list(df.columns)}"
        )
    df = df[config.all_columns].copy()
    try:
        df[config.date_column] = pd.to_datetime(df[config.date_column])
    except (ValueError, TypeError) as err:
        raise DataError(f"Could not parse '{config.date_column}' as dates: {err}") from err
    sort_by = [config.geo_column, config.date_column] if config.geo_column else [config.date_column]
    return df.sort_values(sort_by).reset_index(drop=True)


def _national(df: pd.DataFrame, config: ModelConfig, cols: list[str]) -> pd.DataFrame:
    """Sum geo-level rows to one row per period (no-op for national data)."""
    if not config.geo_column:
        return df.set_index(config.date_column)[cols]
    return df.groupby(config.date_column)[cols].sum()


def check_data(df: pd.DataFrame, config: ModelConfig) -> DataReport:
    """Validate the dataset. Raises ``DataError`` for blocking problems, returns warnings otherwise."""
    spend, date, geo = config.spend_columns, config.date_column, config.geo_column
    numeric = [config.target_column, *spend, *config.media_columns, *config.control_columns]
    numeric += [c for c in (config.population_column, config.revenue_per_kpi_column) if c]
    numeric = list(dict.fromkeys(numeric))

    non_numeric = [c for c in numeric if not pd.api.types.is_numeric_dtype(df[c])]
    if non_numeric:
        raise DataError(f"Columns must be numeric: {non_numeric}")

    nulls = {
        c: int(n) for c, n in df[[*numeric, *([geo] if geo else [])]].isna().sum().items() if n
    }
    if nulls:
        raise DataError(f"Missing values (fill or drop them first): {nulls}")

    key = [geo, date] if geo else [date]
    dupes = int(df.duplicated(subset=key).sum())
    if dupes:
        what = "geo/date pairs" if geo else "dates"
        raise DataError(f"{dupes} duplicate {what}. Aggregate to one row per period first.")

    if geo:
        periods_per_geo = df.groupby(geo)[date].nunique()
        if periods_per_geo.nunique() > 1:
            raise DataError(
                f"Every geo must cover the same periods; counts differ: {periods_per_geo.to_dict()}"
            )
        if (df[config.population_column] <= 0).any():
            raise DataError(f"'{config.population_column}' must be positive")

    negative = [c for c in dict.fromkeys([*spend, *config.media_columns]) if (df[c] < 0).any()]
    if negative:
        raise DataError(f"Media and spend columns cannot be negative: {negative}")

    never_spent = [c for c in spend if df[c].sum() == 0]
    if never_spent:
        raise DataError(f"Channels with zero total spend (remove them): {never_spent}")

    dates = df[date].drop_duplicates().sort_values()
    report = DataReport(
        n_periods=len(dates),
        n_geos=df[geo].nunique() if geo else 1,
        start=dates.iloc[0],
        end=dates.iloc[-1],
    )
    w = report.warnings
    n = report.n_periods
    n_channels = len(spend)

    gaps = dates.diff().dropna().dt.days.value_counts()
    if len(gaps) > 1:
        w.append(
            f"Dates are not evenly spaced (gaps in days: {sorted(gaps.index.tolist())}). "
            "Check for missing weeks."
        )

    if n < MIN_PERIODS:
        w.append(f"Only {n} periods. Aim for at least {MIN_PERIODS} (one year of weekly data).")
    elif n * report.n_geos < PERIODS_PER_CHANNEL * n_channels:
        w.append(
            f"{n} periods for {n_channels} channels. Aim for about "
            f"{PERIODS_PER_CHANNEL * n_channels}+ periods, add geo-level data, or merge small channels."
        )

    national = _national(df, config, [config.target_column, *spend])
    for c in spend:
        s = national[c]
        cv = s.std() / s.mean()
        if cv < MIN_SPEND_VARIATION:
            w.append(
                f"'{c}' spend barely varies (CV {cv:.2f}); its effect will be poorly identified."
            )
        active = (s > 0).mean()
        if active < 0.10:
            w.append(f"'{c}' is active in only {active:.0%} of periods; estimates will be wide.")

    share = national[spend].sum() / national[spend].sum().sum()
    tiny = share[share < 0.02].index.tolist()
    if tiny and n_channels > 3:
        w.append(f"Channels under 2% of spend: {tiny}. Consider grouping them into one channel.")

    corr = national[spend].corr()
    for a, b in combinations(spend, 2):
        r = corr.loc[a, b]
        if abs(r) >= HIGH_CORRELATION:
            w.append(
                f"'{a}' and '{b}' are highly correlated (r={r:.2f}); the model may not separate "
                "them. Merge them or calibrate with lift tests."
            )

    if config.kpi_type == "revenue":
        ratio = national[config.target_column].sum() / national[spend].sum().sum()
        if ratio > MAX_PLAUSIBLE_RATIO:
            w.append(
                f"Target is {ratio:,.0f}x total spend. Spend should be in the same currency as "
                "revenue; if it is scaled (e.g. thousands), the default ROI prior (median ~1.2) "
                "will be badly off. Rescale spend or set roi_prior."
            )

    if (df[config.target_column] <= 0).any():
        w.append(f"'{config.target_column}' has zero or negative values.")

    return report
