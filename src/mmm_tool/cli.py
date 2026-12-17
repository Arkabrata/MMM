"""Command line entry point: ``mmm-tool check CONFIG`` and ``mmm-tool fit CONFIG``."""

from __future__ import annotations

import argparse
import sys
import warnings

from mmm_tool.config import ConfigError, load_config
from mmm_tool.data import DataError, check_data, load_data


def _load(config_path: str):
    config = load_config(config_path)
    df = load_data(config)
    report = check_data(df, config)
    print(f"Config: {config_path}")
    print(f"Channels ({len(config.channels)}): {', '.join(config.channels)}")
    print(f"Controls ({len(config.control_columns)}): {', '.join(config.control_columns) or '-'}")
    report.print()
    return config, df


def cmd_check(args: argparse.Namespace) -> int:
    _load(args.config)
    return 0


def cmd_fit(args: argparse.Namespace) -> int:
    config, df = _load(args.config)

    # Imported here so `check` stays fast: Meridian (TensorFlow/JAX) takes several seconds to import.
    from mmm_tool.model import diagnose, fit
    from mmm_tool.report import write_outputs

    mmm = fit(config, df, quick=args.quick)
    diagnostics = diagnose(mmm)
    diagnostics.print()
    run_dir = write_outputs(mmm, df, config, diagnostics, quick=args.quick)
    print(f"\nOutputs written to {run_dir}")
    if args.quick:
        print("Quick mode: results are for checking the pipeline only, not for decisions.")
    return 0 if diagnostics.converged or args.quick else 2


def main(argv: list[str] | None = None) -> int:
    warnings.filterwarnings("ignore", category=FutureWarning)
    warnings.filterwarnings("ignore", category=SyntaxWarning)
    # Meridian emits informational UserWarnings (e.g. arguments ignored for national models).
    warnings.filterwarnings("ignore", category=UserWarning, module=r"meridian\.")
    warnings.filterwarnings("ignore", message="invalid value encountered", category=RuntimeWarning)
    warnings.filterwarnings("ignore", message="trace group is not defined", category=UserWarning)

    parser = argparse.ArgumentParser(prog="mmm-tool", description="Marketing Mix Modelling tool.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_check = sub.add_parser("check", help="validate the config and data without fitting")
    p_check.add_argument("config", help="path to a YAML config file")
    p_check.set_defaults(func=cmd_check)

    p_fit = sub.add_parser("fit", help="fit the model and write results")
    p_fit.add_argument("config", help="path to a YAML config file")
    p_fit.add_argument("--quick", action="store_true", help="few samples, to test the pipeline")
    p_fit.set_defaults(func=cmd_fit)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (ConfigError, DataError) as err:
        print(f"Error: {err}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
