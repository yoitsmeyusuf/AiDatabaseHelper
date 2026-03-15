from __future__ import annotations

import argparse
import json
from pathlib import Path


def build_examples(report_json: dict) -> list[dict]:
    examples: list[dict] = []

    summary = str(report_json.get("summary", "")).strip()
    if summary:
        examples.append(
            {
                "instruction": "Summarize the PostgreSQL optimization situation in one concise paragraph.",
                "input": "Findings and action plans were generated from PostgreSQL logs.",
                "output": summary,
            }
        )

    for finding in report_json.get("findings", []):
        examples.append(
            {
                "instruction": "Generate a PostgreSQL remediation recommendation.",
                "input": f"Category: {finding['category']} | Severity: {finding['severity']} | Evidence: {finding.get('evidence', [])}",
                "output": finding["recommendation"],
            }
        )

    for action in report_json.get("action_plans", []):
        action_sql = action.get("sql") or "(no sql)"
        examples.append(
            {
                "instruction": "Propose a safe PostgreSQL action plan with rationale and rollback guidance.",
                "input": (
                    f"Category: {action.get('category')} | Risk: {action.get('risk')} | "
                    f"Action Type: {action.get('action_type')} | Candidate SQL: {action_sql}"
                ),
                "output": (
                    f"Plan: {action.get('title', '')}. "
                    f"Rationale: {action.get('rationale', '')}. "
                    f"Rollback: {action.get('rollback', 'Validate rollback before production deployment.')}."
                ).strip(),
            }
        )

    return examples


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-json", required=True)
    parser.add_argument("--output-jsonl", required=True)
    args = parser.parse_args()

    report = json.loads(Path(args.input_json).read_text(encoding="utf-8"))
    examples = build_examples(report)

    out = Path(args.output_jsonl)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as fh:
        for row in examples:
            fh.write(json.dumps(row) + "\n")

    print(f"Wrote {len(examples)} training examples to {out}")


if __name__ == "__main__":
    main()
