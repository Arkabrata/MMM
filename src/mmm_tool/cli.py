"""Command line entry point.

mmm-tool check CONFIG        validate config and data
mmm-tool fit CONFIG          fit the model, write a run folder
mmm-tool optimize RUN_DIR    budget optimisation on a fitted run
mmm-tool ui                  open the web interface
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import warnings
from datetime import datetime
from pathlib import Path

from mmm_tool.calibration import CalibrationError, load_lift_tests
from mmm_tool.config import ConfigError, load_config
from mmm_tool.data import DataError, check_data, load_data


def quiet_warnings() -> None:
    warnings.filterwarnings("ignore", category=FutureWarning)
    warnings.filterwarnings("ignore", category=SyntaxWarning)
    # Meridian emits informational UserWarnings (e.g. arguments ignored for national models).
    warnings.filterwarnings("ignore", category=UserWarning, module=r"meridian\.")
    warnings.filterwarnings("ignore", message="invalid value encountered", category=RuntimeWarning)
    warnings.filterwarnings("ignore", message="trace group is not defined", category=UserWarning)


def _load(config_path: str):
    config = load_config(config_path)
    df = load_data(config)
    report = check_data(df, config)
    print(f"Config: {config_path}")
    print(f"Channels ({len(config.channels)}): {', '.join(config.channels)}")
    print(f"Controls ({len(config.control_columns)}): {', '.join(config.control_columns) or '-'}")
    report.print()
    lift_tests = None
    if config.lift_tests:
        lift_tests = load_lift_tests(config.lift_tests, config, df)
        print()
        lift_tests.print()
    return config, df, lift_tests


def cmd_check(args: argparse.Namespace) -> int:
    _load(args.config)
    return 0


def cmd_fit(args: argparse.Namespace) -> int:
    from mmm_tool.pipeline import run_fit

    config, df, lift_tests = _load(args.config)
    result = run_fit(config, df, quick=args.quick, lift_tests=lift_tests)
    print(f"\nOutputs written to {result.run_dir}")
    if args.quick:
        print("Quick mode: results are for checking the pipeline only, not for decisions.")
    return 0 if result.converged or args.quick else 2


def _parse_channel_bound(text: str):
    from mmm_tool.optimize import Bounds

    try:
        channel, rng = text.split("=", 1)
        low, high = rng.split(":", 1)
        return channel, Bounds(lower=float(low), upper=float(high))
    except ValueError as err:
        raise argparse.ArgumentTypeError(
            f"expected CHANNEL=MAX_DECREASE:MAX_INCREASE, e.g. tv=0.5:0.2, got '{text}'"
        ) from err


def cmd_optimize(args: argparse.Namespace) -> int:
    from mmm_tool.optimize import Bounds, load_model, optimize, save_plan

    run_dir = Path(args.run_dir)
    mmm = load_model(run_dir)
    plan = optimize(
        mmm,
        budget=args.budget,
        bounds=Bounds(lower=args.max_decrease, upper=args.max_increase),
        channel_bounds=dict(args.channel_bound or []),
        target_roi=args.target_roi,
        target_mroi=args.target_mroi,
    )
    plan.print()
    out = save_plan(plan, run_dir, datetime.now().strftime("opt_%Y%m%d_%H%M%S"))
    print(f"\nOptimisation written to {out}")
    return 0


def cmd_ui(args: argparse.Namespace) -> int:
    app = Path(__file__).with_name("app.py")
    cmd = [sys.executable, "-m", "streamlit", "run", str(app), "--server.port", str(args.port)]
    cmd += ["--browser.gatherUsageStats", "false"]
    if args.headless:
        cmd += ["--server.headless", "true"]
    return subprocess.call(cmd)


def main(argv: list[str] | None = None) -> int:
    quiet_warnings()
    parser = argparse.ArgumentParser(prog="mmm-tool", description="Marketing Mix Modelling tool.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_check = sub.add_parser("check", help="validate the config and data without fitting")
    p_check.add_argument("config", help="path to a YAML config file")
    p_check.set_defaults(func=cmd_check)

    p_fit = sub.add_parser("fit", help="fit the model and write results")
    p_fit.add_argument("config", help="path to a YAML config file")
    p_fit.add_argument("--quick", action="store_true", help="few samples, to test the pipeline")
    p_fit.set_defaults(func=cmd_fit)

    p_opt = sub.add_parser("optimize", help="optimise the budget split using a fitted run")
    p_opt.add_argument("run_dir", help="a run folder created by `mmm-tool fit`")
    group = p_opt.add_mutually_exclusive_group()
    group.add_argument("--budget", type=float, help="total budget (default: historical spend)")
    group.add_argument("--target-roi", type=float, help="flexible budget: keep total ROI >= this")
    group.add_argument(
        "--target-mroi", type=float, help="flexible budget: keep marginal ROI >= this"
    )
    p_opt.add_argument("--max-decrease", type=float, default=0.3,
                       help="max spend cut per channel as a fraction, 0..1 (default 0.3)")  # fmt: skip
    p_opt.add_argument("--max-increase", type=float, default=0.3,
                       help="max spend rise per channel as a fraction (default 0.3)")  # fmt: skip
    p_opt.add_argument("--channel-bound", action="append", type=_parse_channel_bound,
                       metavar="CH=DEC:INC", help="per-channel bounds, e.g. tv=0.5:0.2 (repeatable)")  # fmt: skip
    p_opt.set_defaults(func=cmd_optimize)

    p_ui = sub.add_parser("ui", help="open the web interface")
    p_ui.add_argument("--port", type=int, default=8501)
    p_ui.add_argument("--headless", action="store_true", help="do not open a browser")
    p_ui.set_defaults(func=cmd_ui)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (ConfigError, DataError, CalibrationError) as err:
        print(f"Error: {err}", file=sys.stderr)
        return 1
    except ValueError as err:  # includes OptimizeError
        if type(err).__name__ == "OptimizeError":
            print(f"Error: {err}", file=sys.stderr)
            return 1
        raise


if __name__ == "__main__":
    sys.exit(main())
