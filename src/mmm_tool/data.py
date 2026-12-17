"""Load the dataset and check it is fit for an MMM before spending minutes on a fit.

Errors stop the run (the model would fail or be meaningless). Warnings are printed and the run continues, because they reduce reliability rather than break the model. Most warnings become more likely as you add channels.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations

import pandas as pd

from mmm_tool.config import ModelConfig

MIN_ROWS = 52  # below one year of weekly data, seasonality and carryover are guesswork
ROWS_PER_CHANNEL = 15  # rough rule of thumb for how much history each channel needs
HIGH_CORRELATION = 0.85  # channels this correlated are hard to tell apart
MIN_SPEND_VARIATION = 0.10  # coefficient of variation; flatter spend carries little signal


class DataError(ValueError):
    """Raised when the data cannot be used to fit a model."""


@dataclass
class DataReport:
    n_rows: int
    start: pd.Timestamp
    end: pd.Timestamp
    warnings: list[str] = field(default_factory=list)

    def print(self) -> None:
        print(f"Data: {self.n_rows} rows, {self.start.date()} to {self.end.date()}")
        if self.warnings:
            print(f"\n{len(self.warnings)} data warning(s):")
            for w in self.warnings:
                print(f"  - {w}")
        else:
            print("Data checks passed.")


def load_data(config: ModelConfig) -> pd.DataFrame:
    """Read the CSV, parse dates, sort by date and keep only the configured columns."""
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
    return df.sort_values(config.date_column).reset_index(drop=True)


def check_data(df: pd.DataFrame, config: ModelConfig) -> DataReport:
    """Validate the dataset. Raises ``DataError`` for blocking problems, returns warnings otherwise."""
    numeric = [config.target_column, *config.channel_columns, *config.control_columns]

    non_numeric = [c for c in numeric if not pd.api.types.is_numeric_dtype(df[c])]
    if non_numeric:
        raise DataError(f"Columns must be numeric: {non_numeric}")

    nulls = {c: int(n) for c, n in df[numeric].isna().sum().items() if n}
    if nulls:
        raise DataError(f"Missing values (fill or drop them first): {nulls}")

    dupes = int(df[config.date_column].duplicated().sum())
    if dupes:
        raise DataError(f"{dupes} duplicate dates. Aggregate to one row per period first.")

    negative = [c for c in config.channel_columns if (df[c] < 0).any()]
    if negative:
        raise DataError(f"Channel spend cannot be negative: {negative}")

    never_spent = [c for c in config.channel_columns if df[c].sum() == 0]
    if never_spent:
        raise DataError(f"Channels with zero total spend (remove them): {never_spent}")

    report = DataReport(
        n_rows=len(df), start=df[config.date_column].min(), end=df[config.date_column].max()
    )
    w = report.warnings
    n_channels = len(config.channel_columns)

    gaps = df[config.date_column].diff().dropna().dt.days.value_counts()
    if len(gaps) > 1:
        w.append(
            f"Dates are not evenly spaced (gaps in days: {sorted(gaps.index.tolist())}). "
            "Check for missing weeks."
        )

    if len(df) < MIN_ROWS:
        w.append(f"Only {len(df)} rows. Aim for at least {MIN_ROWS} (one year of weekly data).")
    elif len(df) < ROWS_PER_CHANNEL * n_channels:
        w.append(
            f"{len(df)} rows for {n_channels} channels. Aim for about "
            f"{ROWS_PER_CHANNEL * n_channels}+ rows, or merge small channels."
        )

    for c in config.channel_columns:
        spend = df[c]
        cv = spend.std() / spend.mean()
        if cv < MIN_SPEND_VARIATION:
            w.append(
                f"'{c}' spend barely varies (CV {cv:.2f}); its effect will be poorly identified."
            )
        active = (spend > 0).mean()
        if active < 0.10:
            w.append(f"'{c}' is active in only {active:.0%} of periods; estimates will be wide.")

    share = df[config.channel_columns].sum() / df[config.channel_columns].sum().sum()
    tiny = share[share < 0.02].index.tolist()
    if tiny and n_channels > 3:
        w.append(f"Channels under 2% of spend: {tiny}. Consider grouping them into one channel.")

    corr = df[config.channel_columns].corr()
    for a, b in combinations(config.channel_columns, 2):
        r = corr.loc[a, b]
        if abs(r) >= HIGH_CORRELATION:
            w.append(
                f"'{a}' and '{b}' are highly correlated (r={r:.2f}); the model may not separate "
                "them. Merge them or calibrate with lift tests."
            )

    if (df[config.target_column] <= 0).any():
        w.append(f"'{config.target_column}' has zero or negative values.")

    return report
