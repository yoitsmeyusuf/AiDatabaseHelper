from __future__ import annotations

import argparse
import json
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description="Fail build if deep eval quality gate is not met")
    parser.add_argument("--report", default="reports/deep_eval.json")
    parser.add_argument("--min-score", type=float, default=90.0)
    parser.add_argument("--allow-incomplete", action="store_true")
    args = parser.parse_args()

    payload = json.loads(Path(args.report).read_text(encoding="utf-8"))
    score = float(payload.get("overall_score", 0.0))
    status = str(payload.get("evaluation_status", "complete"))

    if score < args.min_score:
        raise SystemExit(f"Deep eval gate failed: overall_score={score} < {args.min_score}")

    if status == "incomplete" and not args.allow_incomplete:
        raise SystemExit("Deep eval gate failed: evaluation_status=incomplete")

    print(f"Deep eval gate passed: score={score}, status={status}")


if __name__ == "__main__":
    main()
