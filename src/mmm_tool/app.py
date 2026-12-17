"""Streamlit web interface. Start with ``uv run mmm-tool ui`` from the project folder.

Pages:
- Fit a model: from a config file, or upload a CSV and pick columns.
- Results: model fit, channel ROI and diagnostics for any past run.
- Budget optimiser: re-split the budget using a fitted run.

Safety: the UI only loads ``model.pkl`` files from run folders listed under ``outputs/`` (ones this tool wrote). It never unpickles uploaded files.

Access: if the ``MMM_APP_PASSWORD`` environment variable is set, every page asks for that password first. This is a simple shared-password gate for small teams; for real team use, put the app behind your company's SSO / reverse proxy over HTTPS (see "Deploying for a team" in the README).
"""

from __future__ import annotations

import contextlib
import hmac
import io
import json
import math
import os
import re
from datetime import datetime
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st
import yaml

from mmm_tool.calibration import CalibrationError, load_lift_tests
from mmm_tool.cli import quiet_warnings
from mmm_tool.config import ADSTOCK_TYPES, ConfigError, load_config
from mmm_tool.data import DataError, check_data, load_data

quiet_warnings()

ROOT = Path.cwd()
CONFIG_DIR = ROOT / "configs"
OUTPUT_DIR = ROOT / "outputs"
UPLOAD_DIR = ROOT / "data" / "uploads"  # git-ignored with the rest of data/
ALL_CHANNELS = "All Channels"
COLORS = {"actual": "#f58518", "predicted": "#1f77b4", "baseline": "#2ca02c", "optimal": "#1f77b4", "current": "#9e9e9e"}  # fmt: skip

PASSWORD_ENV = "MMM_APP_PASSWORD"

st.set_page_config(page_title="mmm-tool", page_icon="📈", layout="wide")


def require_password() -> None:
    """Stop the script until the user enters ``$MMM_APP_PASSWORD``. Does nothing if it is unset.

    The password is compared in constant time and is never logged or echoed back.
    """
    expected = os.environ.get(PASSWORD_ENV, "")
    if not expected or st.session_state.get("authenticated"):
        return
    st.title("📈 mmm-tool")
    with st.form("login"):
        entered = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Sign in")
    if submitted:
        if hmac.compare_digest(entered.encode(), expected.encode()):
            st.session_state.authenticated = True
            st.rerun()
        st.error("Incorrect password.")
    st.stop()


require_password()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def money(x: float) -> str:
    return f"{x:,.0f}"


def list_runs() -> list[Path]:
    if not OUTPUT_DIR.exists():
        return []
    runs = [p for p in OUTPUT_DIR.glob("run_*") if (p / "run_info.json").exists()]
    return sorted(runs, reverse=True)


def run_info(run: Path) -> dict:
    return json.loads((run / "run_info.json").read_text())


def run_label(run: Path) -> str:
    info = run_info(run)
    when = datetime.strptime(run.name[4:19], "%Y%m%d_%H%M%S").strftime("%d %b %Y %H:%M")
    status = "✅" if info["converged"] else "⚠️"
    quick = " · quick" if info.get("quick_mode") else ""
    data = Path(info["data_path"]).name
    return f"{status} {when} · {data} · {len(info['channels'])} channels{quick}"


def pick_run(key: str) -> Path | None:
    runs = list_runs()
    if not runs:
        st.info("No fitted runs yet. Fit a model first on the **Fit a model** page.")
        return None
    default = st.session_state.get("last_run")
    index = runs.index(default) if default in runs else 0
    return st.selectbox("Run", runs, index=index, format_func=run_label, key=key)


@st.cache_resource(max_entries=3, show_spinner="Loading fitted model…")
def cached_model(run_dir: str):
    # Only reached with folders from list_runs(), i.e. created by this tool under outputs/.
    from mmm_tool.optimize import load_model

    return load_model(run_dir)


def show_check(config, df) -> bool:
    """Run data checks and render them. Returns False if the data cannot be used."""
    try:
        report = check_data(df, config)
    except DataError as err:
        st.error(f"**Data problem:** {err}")
        return False
    geos = f"{report.n_geos} geos" if report.n_geos > 1 else "national"
    st.success(
        f"Data OK: {report.n_periods} periods ({geos}), {report.start.date()} to "
        f"{report.end.date()}, {len(config.channels)} channels."
    )
    for w in report.warnings:
        st.warning(w)
    return True


# ---------------------------------------------------------------------------
# Page: Fit a model
# ---------------------------------------------------------------------------


def build_config_from_upload() -> Path | None:
    upload = st.file_uploader("Weekly data (CSV)", type="csv")
    if upload is None:
        st.caption(
            "One row per week (or per region per week): a date column, the outcome (e.g. revenue), "
            "spend per channel in the same currency, and optional controls such as promotions."
        )
        return None
    df = pd.read_csv(upload)
    st.dataframe(df.head(8), use_container_width=True, hide_index=True)
    cols = list(df.columns)
    numeric = [c for c in cols if pd.api.types.is_numeric_dtype(df[c])]

    def guess(options: list[str], *names: str) -> int:
        """Index of the first option whose name contains any of ``names`` (0 if none)."""
        for i, c in enumerate(options):
            if any(n in c.lower() for n in names):
                return i
        return 0

    if not numeric:
        st.error("The CSV has no numeric columns.")
        return None
    c1, c2, c3 = st.columns(3)
    date_col = c1.selectbox("Date column", cols, index=guess(cols, "date", "week", "time"))
    target = c2.selectbox(
        "Outcome (KPI)", numeric, index=guess(numeric, "revenue", "sales", "kpi", "conversions")
    )
    kpi_type = c3.selectbox("Outcome type", ["revenue", "non_revenue"],
                            help="revenue: ROI is in currency. non_revenue: e.g. units or sign-ups.")  # fmt: skip
    rest = [c for c in numeric if c != target]
    spend = st.multiselect("Spend columns (one per channel)", rest,
                           default=[c for c in rest if "spend" in c.lower()])  # fmt: skip
    controls = st.multiselect("Control columns (optional)", [c for c in rest if c not in spend])
    g1, g2 = st.columns(2)
    geo = g1.selectbox("Region column (optional)", ["(national data)", *cols])
    population = None
    if geo != "(national data)":
        population = g2.selectbox("Population column", [c for c in numeric if c not in spend])

    with st.expander("Model settings"):
        a1, a2, a3 = st.columns(3)
        adstock = a1.selectbox("Carryover shape", ADSTOCK_TYPES)
        lag = a2.number_input("Max carryover (weeks)", 1, 52, 8)
        knots_auto = a3.checkbox("Automatic baseline knots", True)
        knots = "auto" if knots_auto else int(a3.number_input("Knots", 1, 200, 12))
        lift_upload = st.file_uploader(
            "Lift tests (optional CSV)",
            type="csv",
            key="lift_upload",
            help="One row per experiment: channel, start_date, end_date, and roi + roi_se "
            "or incremental_outcome + incremental_outcome_se. Optional: spend, kpi_type.",
        )
        use_prior = st.checkbox("Set an ROI prior (e.g. from benchmarks)")
        roi_prior = None
        if use_prior:
            p1, p2 = st.columns(2)
            median = p1.number_input("Expected median ROI", 0.1, 100.0, 2.0, step=0.1)
            sigma = p2.number_input("Uncertainty (log-scale sigma)", 0.05, 3.0, 0.5, step=0.05)
            roi_prior = {"mu": round(math.log(median), 4), "sigma": sigma}

    if not spend:
        st.info("Pick at least one spend column.")
        return None
    name = re.sub(r"[^A-Za-z0-9_-]+", "_", Path(upload.name).stem)
    saved = st.session_state.get("ui_config")
    if not st.button("Use these settings", type="primary"):
        # Keep using settings saved earlier, but only for this same file.
        return saved if saved is not None and saved.stem == name else None

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    (UPLOAD_DIR / f"{name}.csv").write_bytes(upload.getvalue())
    cfg = {
        "data_path": f"{name}.csv",
        "date_column": date_col,
        "target_column": target,
        "kpi_type": kpi_type,
        "spend_columns": spend,
        "control_columns": controls,
        "adstock": adstock,
        "adstock_max_lag": int(lag),
        "knots": knots,
        "output_dir": "../../outputs",
    }
    if geo != "(national data)":
        cfg.update(geo_column=geo, population_column=population)
    if lift_upload is not None:
        (UPLOAD_DIR / f"{name}_lift_tests.csv").write_bytes(lift_upload.getvalue())
        cfg["lift_tests"] = f"{name}_lift_tests.csv"
    if roi_prior:
        cfg["roi_prior"] = roi_prior
    path = UPLOAD_DIR / f"{name}.yaml"
    path.write_text(yaml.safe_dump(cfg, sort_keys=False))
    st.session_state["ui_config"] = path
    return path


def page_fit() -> None:
    st.header("Fit a model")
    source = st.radio("Data source", ["Config file", "Upload a CSV"], horizontal=True)

    if source == "Config file":
        configs = sorted(CONFIG_DIR.glob("*.yaml"))
        if not configs:
            st.warning(f"No configs in {CONFIG_DIR}")
            return
        config_path = st.selectbox("Config", configs, format_func=lambda p: p.name)
        with st.expander("View config"):
            st.code(config_path.read_text(), language="yaml")
    else:
        config_path = build_config_from_upload()
        if config_path is None:
            return
        st.caption(f"Saved settings to `{config_path.relative_to(ROOT)}` (git-ignored).")

    try:
        config = load_config(config_path)
        df = load_data(config)
    except (ConfigError, DataError) as err:
        st.error(str(err))
        return

    st.subheader("Data checks")
    if not show_check(config, df):
        return

    lift_tests = None
    if config.lift_tests:
        st.subheader("Lift-test calibration")
        try:
            lift_tests = load_lift_tests(config.lift_tests, config, df)
        except CalibrationError as err:
            st.error(f"**Lift-test problem:** {err}")
            return
        st.caption(
            f"{len(lift_tests.table)} experiment(s) will calibrate the ROI of "
            f"{', '.join(lift_tests.channels)}. Meridian adjusts each result for spend level, "
            "recency and carryover outside the test window."
        )
        st.dataframe(
            lift_tests.table.assign(
                start_date=lift_tests.table["start_date"].dt.date,
                end_date=lift_tests.table["end_date"].dt.date,
            ).style.format({"roi": "{:.2f}", "roi_se": "{:.2f}", "spend": "{:,.0f}"}),
            hide_index=True,
            use_container_width=True,
        )

    st.subheader("Fit")
    quick = st.toggle("Quick test run (about 15 s, not for decisions)", value=False)
    if st.button("Fit model", type="primary"):
        from mmm_tool.pipeline import run_fit

        log = io.StringIO()
        with st.status("Fitting Meridian model… (full fit: about a minute per few channels)", expanded=False) as status:  # fmt: skip
            with contextlib.redirect_stdout(log):
                result = run_fit(config, df, quick=quick, lift_tests=lift_tests)
            st.code(log.getvalue()[-6000:])
            status.update(label="Fit finished", state="complete")
        st.session_state["last_run"] = result.run_dir
        if result.converged:
            st.success(f"Converged: {result.summary}. Open **Results** or **Budget optimiser**.")
        else:
            st.warning(
                f"Not converged: {result.summary}. Treat results with caution; try more samples "
                "or fewer channels."
            )


# ---------------------------------------------------------------------------
# Page: Results
# ---------------------------------------------------------------------------


def fit_chart(fit: pd.DataFrame) -> alt.Chart:
    base = alt.Chart(fit).encode(x=alt.X("date:T", title=None))
    band = base.mark_area(opacity=0.2, color=COLORS["predicted"]).encode(
        y=alt.Y("predicted_ci_lower:Q", title="Outcome"), y2="predicted_ci_upper:Q"
    )
    long = fit.melt(
        "date", ["actual", "predicted", "baseline"], var_name="series", value_name="value"
    )
    lines = (
        alt.Chart(long)
        .mark_line()
        .encode(
            x="date:T",
            y="value:Q",
            color=alt.Color(
                "series:N",
                scale=alt.Scale(
                    domain=["actual", "predicted", "baseline"],
                    range=[COLORS["actual"], COLORS["predicted"], COLORS["baseline"]],
                ),  # fmt: skip
                legend=alt.Legend(title=None, orient="top"),
            ),
            strokeDash=alt.condition(
                alt.datum.series == "baseline", alt.value([5, 4]), alt.value([0])
            ),
            tooltip=[alt.Tooltip("date:T"), "series:N", alt.Tooltip("value:Q", format=",.0f")],
        )
    )
    return (band + lines).properties(height=340)


def roi_chart(channels: pd.DataFrame) -> alt.Chart:
    data = channels.drop(index=ALL_CHANNELS).reset_index()
    base = alt.Chart(data).encode(y=alt.Y("channel:N", sort="-x", title=None))
    bars = base.mark_bar(color=COLORS["predicted"], opacity=0.85).encode(
        x=alt.X("roi_mean:Q", title="ROI (return per unit of spend)"),
        tooltip=[
            "channel",
            alt.Tooltip("roi_mean:Q", format=".2f", title="ROI"),
            alt.Tooltip("roi_ci_lower:Q", format=".2f", title="94% low"),
            alt.Tooltip("roi_ci_upper:Q", format=".2f", title="94% high"),
        ],  # fmt: skip
    )
    rules = base.mark_rule(color="#9e9e9e", strokeWidth=2).encode(
        x="roi_ci_lower:Q", x2="roi_ci_upper:Q"
    )
    breakeven = (
        alt.Chart(pd.DataFrame({"x": [1]}))
        .mark_rule(strokeDash=[3, 3], color="grey")
        .encode(x="x:Q")
    )
    return (bars + rules + breakeven).properties(height=max(120, 45 * len(data)))


def page_results() -> None:
    st.header("Results")
    run = pick_run("results_run")
    if run is None:
        return
    info = run_info(run)
    channels = pd.read_csv(run / "channels.csv", index_col="channel")
    total = channels.loc[ALL_CHANNELS]

    if info.get("quick_mode"):
        st.warning("Quick test run: too few samples for decisions.")
    if not info["converged"]:
        st.warning("This model did not converge. Treat its numbers with caution.")
    calibrated = info.get("calibrated_channels") or []
    if calibrated:
        st.info(f"🧪 Calibrated with lift tests for: {', '.join(calibrated)}")

    m = st.columns(5)
    m[0].metric("Media ROI", f"{total['roi_mean']:.2f}")
    m[1].metric(
        "Media share",
        f"{total['share_of_total_outcome']:.0%}",
        help="Share of the outcome driven by media; the rest is baseline and controls.",
    )
    m[2].metric("R²", f"{info['r_squared']:.3f}")
    m[3].metric("MAPE", f"{info['mape']:.1%}")
    m[4].metric(
        "Worst r-hat", f"{info['max_rhat']:.3f}", help="Below 1.2 means the sampler converged."
    )

    st.subheader("Model fit")
    fit_path = run / "fit.csv"
    if fit_path.exists():
        st.altair_chart(
            fit_chart(pd.read_csv(fit_path, parse_dates=["date"])), use_container_width=True
        )
    else:
        st.image(str(run / "model_fit.png"))

    left, right = st.columns([3, 2])
    with left:
        st.subheader("Channels")
        show = channels.rename(columns={
            "spend": "Spend", "share_of_spend": "Share of spend",
            "incremental_outcome": "Incremental outcome", "share_of_media_outcome": "Share of media outcome",
            "roi_mean": "ROI", "roi_ci_lower": "ROI low", "roi_ci_upper": "ROI high",
            "marginal_roi": "Marginal ROI", "cost_per_incremental_kpi": "Cost per incremental KPI",
        }).drop(columns=["share_of_total_outcome"])  # fmt: skip
        st.dataframe(
            show.style.format(
                {
                    "Spend": "{:,.0f}",
                    "Incremental outcome": "{:,.0f}",
                    "Share of spend": "{:.0%}",
                    "Share of media outcome": "{:.0%}",
                    "ROI": "{:.2f}",
                    "ROI low": "{:.2f}",
                    "ROI high": "{:.2f}",
                    "Marginal ROI": "{:.2f}",
                    "Cost per incremental KPI": "{:.3f}",
                },
                na_rep="–",
            ),  # fmt: skip
            use_container_width=True,
        )
    with right:
        st.subheader("ROI by channel")
        st.altair_chart(roi_chart(channels), use_container_width=True)
        st.caption("Bars: mean ROI. Lines: 94% credible interval. Dashed: break-even.")

    calibration_path = run / "calibration.csv"
    if calibration_path.exists():
        with st.expander("Lift tests used for calibration"):
            st.dataframe(
                pd.read_csv(calibration_path).rename(
                    columns={
                        "test_roi": "Test ROI",
                        "test_roi_se": "Test SE",
                        "adjusted_roi": "Adjusted ROI",
                        "adjusted_roi_se": "Adjusted SE",
                    }
                ),
                hide_index=True,
                use_container_width=True,
            )
            st.caption(
                "Adjusted values are what entered the model as ROI priors, after Meridian's "
                "corrections for spend level, recency and test duration."
            )

    with st.expander("Run details and downloads"):
        st.json(info)
        d = st.columns(3)
        d[0].download_button("channels.csv", (run / "channels.csv").read_bytes(), "channels.csv")
        report = run / "meridian_report.html"
        if report.exists():
            d[1].download_button(
                "Meridian HTML report", report.read_bytes(), "meridian_report.html"
            )
        d[2].download_button("posterior.nc", (run / "posterior.nc").read_bytes(), "posterior.nc")


# ---------------------------------------------------------------------------
# Page: Budget optimiser
# ---------------------------------------------------------------------------


def allocation_chart(allocation: pd.DataFrame) -> alt.Chart:
    data = allocation.reset_index().melt(
        "channel", ["current_spend", "optimal_spend"], var_name="plan", value_name="spend"
    )
    data["plan"] = data["plan"].map({"current_spend": "Current", "optimal_spend": "Optimised"})
    return (
        alt.Chart(data)
        .mark_bar()
        .encode(
            x=alt.X("channel:N", title=None, axis=alt.Axis(labelAngle=0)),
            xOffset=alt.XOffset("plan:N", sort=["Current", "Optimised"]),
            y=alt.Y("spend:Q", title="Spend"),
            color=alt.Color(
                "plan:N",
                sort=["Current", "Optimised"],
                scale=alt.Scale(range=[COLORS["current"], COLORS["optimal"]]),
                legend=alt.Legend(title=None, orient="top"),
            ),
            tooltip=["channel", "plan", alt.Tooltip("spend:Q", format=",.0f")],
        )
        .properties(height=380)
    )


def response_chart(curves: pd.DataFrame, allocation: pd.DataFrame) -> alt.Chart:
    channel_color = alt.Color(
        "channel:N",
        scale=alt.Scale(scheme="tableau10"),
        legend=alt.Legend(orient="top", title=None),
    )
    band = alt.Chart(curves).mark_area(opacity=0.18).encode(
        x=alt.X("spend:Q", title="Spend"), y=alt.Y("ci_lo:Q", title="Incremental outcome"),
        y2="ci_hi:Q", color=channel_color,
    )  # fmt: skip
    line = (
        alt.Chart(curves)
        .mark_line(strokeWidth=2.5)
        .encode(x="spend:Q", y="outcome:Q", color=channel_color)
    )
    points = allocation.reset_index()
    pts = pd.concat([
        points.assign(plan="Current", spend=points["current_spend"], outcome=points["current_outcome"]),
        points.assign(plan="Optimised", spend=points["optimal_spend"], outcome=points["optimal_outcome"]),
    ])[["channel", "plan", "spend", "outcome"]]  # fmt: skip
    marks = alt.Chart(pts).mark_point(size=140, filled=True, stroke="white", strokeWidth=1.5, opacity=1).encode(
        x="spend:Q", y="outcome:Q", color=channel_color,
        shape=alt.Shape("plan:N", scale=alt.Scale(range=["circle", "diamond"]), legend=alt.Legend(title=None, orient="top")),
        tooltip=["channel", "plan", alt.Tooltip("spend:Q", format=",.0f"), alt.Tooltip("outcome:Q", format=",.0f")],
    )  # fmt: skip
    return (band + line + marks).properties(height=380)


def page_optimise() -> None:
    from mmm_tool.optimize import Bounds, OptimizeError, optimize, save_plan

    st.header("Budget optimiser")
    run = pick_run("opt_run")
    if run is None:
        return
    info = run_info(run)
    if not info["converged"] or info.get("quick_mode"):
        st.warning(
            "This run is a quick test or did not converge; recommendations may be unreliable."
        )
    channels = pd.read_csv(run / "channels.csv", index_col="channel").drop(index=ALL_CHANNELS)
    historical = float(channels["spend"].sum())

    c1, c2 = st.columns([2, 3])
    with c1:
        scenario = st.radio(
            "Goal",
            [
                "Best split of a fixed budget",
                "Spend while ROI stays above a target",
                "Spend while marginal ROI stays above a target",
            ],  # fmt: skip
        )
        budget = target_roi = target_mroi = None
        if scenario.startswith("Best"):
            budget = st.number_input("Total budget", min_value=1.0, value=historical, step=historical / 20,
                                     format="%.0f", help=f"Historical spend: {money(historical)}")  # fmt: skip
        elif "marginal" in scenario:
            target_mroi = st.number_input("Minimum marginal ROI", 0.1, 50.0, 1.0, step=0.1,
                                          help="1.0 = keep spending while the next unit still pays for itself.")  # fmt: skip
        else:
            target_roi = st.number_input("Minimum overall ROI", 0.1, 50.0, 2.0, step=0.1)
        dec = st.slider("Max cut per channel", 0, 100, 30, format="%d%%")
        inc = st.slider("Max increase per channel", 0, 300, 30, format="%d%%")
    with c2:
        st.markdown("**Per-channel limits** (edit to override)")
        limits = pd.DataFrame({
            "channel": channels.index, "current spend": channels["spend"].round(0),
            "max cut %": dec, "max increase %": inc,
        })  # fmt: skip
        edited = st.data_editor(
            limits, hide_index=True, use_container_width=True, disabled=["channel", "current spend"],
            column_config={
                "current spend": st.column_config.NumberColumn(format="%,.0f"),
                "max cut %": st.column_config.NumberColumn(min_value=0, max_value=100, step=5),
                "max increase %": st.column_config.NumberColumn(min_value=0, max_value=1000, step=5),
            },
            key=f"limits_{run.name}_{dec}_{inc}",
        )  # fmt: skip

    if st.button("Optimise", type="primary"):
        channel_bounds = {
            r["channel"]: Bounds(lower=r["max cut %"] / 100, upper=r["max increase %"] / 100)
            for _, r in edited.iterrows()
        }
        try:
            with st.spinner("Optimising…"):
                plan = optimize(cached_model(str(run)), budget=budget, channel_bounds=channel_bounds,
                                target_roi=target_roi, target_mroi=target_mroi)  # fmt: skip
        except OptimizeError as err:
            st.error(str(err))
            return
        st.session_state["plan"] = (run, plan)

    stored = st.session_state.get("plan")
    if not stored or stored[0] != run:
        return
    plan = stored[1]
    t = plan.totals

    st.divider()
    m = st.columns(4)
    m[0].metric(
        "Budget", money(t["optimal_budget"]), f"{t['optimal_budget'] - t['current_budget']:+,.0f}"
    )
    m[1].metric(
        "Incremental outcome", money(t["optimal_outcome"]), f"{t['outcome_change_pct']:+.1%}"
    )
    m[2].metric(
        "Media ROI", f"{t['optimal_roi']:.2f}", f"{t['optimal_roi'] - t['current_roi']:+.2f}"
    )
    m[3].metric(
        "Profit (outcome − spend)",
        money(t["optimal_outcome"] - t["optimal_budget"]),
        f"{(t['optimal_outcome'] - t['optimal_budget']) - (t['current_outcome'] - t['current_budget']):+,.0f}",
    )
    st.caption(f"Evaluated over {t['start_date']} to {t['end_date']} ({t['scenario']}).")

    left, right = st.columns(2)
    with left:
        st.subheader("Current vs optimised spend")
        st.altair_chart(allocation_chart(plan.allocation), use_container_width=True)
    with right:
        st.subheader("Response curves")
        st.altair_chart(
            response_chart(plan.response_curves, plan.allocation), use_container_width=True
        )
        st.caption("Circles: current spend. Diamonds: optimised. Shaded: 94% interval.")

    a = plan.allocation
    st.dataframe(
        a[["current_spend", "optimal_spend", "spend_change", "spend_change_pct", "current_roi",
           "optimal_roi", "optimal_marginal_roi"]].rename(columns=lambda c: c.replace("_", " ").capitalize())
        .style.format({"Current spend": "{:,.0f}", "Optimal spend": "{:,.0f}", "Spend change": "{:+,.0f}",
                       "Spend change pct": "{:+.0%}", "Current roi": "{:.2f}", "Optimal roi": "{:.2f}",
                       "Optimal marginal roi": "{:.2f}"}),
        use_container_width=True,
    )  # fmt: skip
    st.caption(
        "Each channel keeps its historical weekly pattern and cost per unit; only its total changes. "
        "Recommendations are only as good as the model: check its fit on the Results page first."
    )
    s1, s2 = st.columns(2)
    s1.download_button("Download allocation (CSV)", a.to_csv().encode(), "allocation.csv")
    if s2.button("Save to run folder"):
        out = save_plan(plan, run, datetime.now().strftime("opt_%Y%m%d_%H%M%S"))
        st.success(f"Saved to `{out.relative_to(ROOT) if out.is_relative_to(ROOT) else out}`")


# ---------------------------------------------------------------------------

PAGES = {"Fit a model": page_fit, "Results": page_results, "Budget optimiser": page_optimise}

with st.sidebar:
    st.title("📈 mmm-tool")
    st.caption("Bayesian Marketing Mix Modelling on Google Meridian")
    page = st.radio("Page", list(PAGES), label_visibility="collapsed")
    st.divider()
    st.caption(f"Project: `{ROOT.name}`")
    st.caption(f"{len(list_runs())} fitted run(s) in `outputs/`")

PAGES[page]()
