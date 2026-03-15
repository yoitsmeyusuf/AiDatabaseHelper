from __future__ import annotations

import argparse

from pg_ai_agent.config import load_config
from pg_ai_agent.engine import run_agent
from pg_ai_agent.reporter import write_json_report, write_markdown_report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="PostgreSQL AI optimization agent")
    parser.add_argument("--log-file", required=True, help="Path to PostgreSQL log file")
    parser.add_argument("--config", required=True, help="Path to YAML config")
    parser.add_argument("--profile", default="", help="Optional deployment profile name (dev/stage/prod)")
    parser.add_argument("--output", default="reports/analysis.md", help="Markdown report output path")
    parser.add_argument("--json-output", default="reports/analysis.json", help="JSON report output path")
    parser.add_argument(
        "--apply-safe",
        action="store_true",
        help="Apply non-hazardous actions (still dry-run if configured)",
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    config = load_config(args.config, profile=args.profile or None)
    if args.apply_safe:
        config.execution.apply_safe_actions = True

    report = run_agent(args.log_file, config)
    write_markdown_report(report, args.output)
    write_json_report(report, args.json_output)
    print(f"Analysis complete. Reports: {args.output}, {args.json_output}")


if __name__ == "__main__":
    main()
