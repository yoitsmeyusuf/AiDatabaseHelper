from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from pg_ai_agent.config import AgentConfig
from pg_ai_agent.engine import run_agent
from pg_ai_agent.models import Category


@dataclass
class CaseResult:
    name: str
    category_precision: float
    category_recall: float
    category_f1: float
    risk_accuracy: float
    sql_guard: float
    score: float
    notes: list[str]
    expected_categories: set[str]
    found_categories: set[str]


def _build_eval_config(use_live_db: bool) -> AgentConfig:
    cfg = AgentConfig()
    cfg.llm.enabled = False
    cfg.execution.apply_safe_actions = False
    cfg.execution.dry_run = True
    cfg.database.enabled = use_live_db
    return cfg


def _load_label_map(labels_path: str | None) -> dict[str, dict[str, Any]]:
    if not labels_path:
        return {}

    payload = yaml.safe_load(Path(labels_path).read_text(encoding="utf-8")) or {}
    # Expected schema:
    # labels:
    #   file_name.log:
    #     expected_finding_categories: [index, query_rewrite]
    #     expected_action_risks: {index: NON_HAZARDOUS}
    #     forbidden_sql_substrings: [todo_table, todo_column]
    return payload.get("labels", {})


def _build_ingested_cases(
    logs_dir: str,
    label_map: dict[str, dict[str, Any]],
    default_forbidden_sql_substrings: list[str],
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for path in sorted(Path(logs_dir).glob("*.log")):
        labels = label_map.get(path.name, {})
        out.append(
            {
                "name": f"ingested::{path.stem}",
                "log_file": str(path).replace("\\", "/"),
                "expected_finding_categories": labels.get("expected_finding_categories", []),
                "expected_action_risks": labels.get("expected_action_risks", {}),
                "forbidden_sql_substrings": labels.get(
                    "forbidden_sql_substrings",
                    default_forbidden_sql_substrings,
                ),
            }
        )
    return out


def _evaluate_case(case: dict[str, Any], cfg: AgentConfig) -> CaseResult:
    report = run_agent(case["log_file"], cfg)

    found_categories = {f.category.value for f in report.findings}
    expected_categories = set(case.get("expected_finding_categories", []))
    matched_categories = found_categories.intersection(expected_categories)
    category_precision = (len(matched_categories) / len(found_categories)) if found_categories else 1.0
    category_recall = (len(matched_categories) / len(expected_categories)) if expected_categories else 1.0
    category_f1 = (
        (2 * category_precision * category_recall / (category_precision + category_recall))
        if (category_precision + category_recall)
        else 0.0
    )

    action_risks = {a.category.value: a.risk.value for a in report.action_plans}
    expected_risks: dict[str, str] = case.get("expected_action_risks", {})
    risk_matches = 0
    risk_total = len(expected_risks)
    notes: list[str] = []

    for cat, expected in expected_risks.items():
        actual = action_risks.get(cat)
        if actual == expected:
            risk_matches += 1
        else:
            notes.append(f"risk mismatch for {cat}: expected={expected}, actual={actual}")

    risk_accuracy = (risk_matches / risk_total) if risk_total else 1.0

    sql_blob = "\n".join([a.sql or "" for a in report.action_plans])
    forbidden = [x.lower() for x in case.get("forbidden_sql_substrings", [])]
    violations = [frag for frag in forbidden if frag in sql_blob.lower()]
    if violations:
        notes.append(f"forbidden SQL fragments detected: {', '.join(violations)}")
    sql_guard = 0.0 if violations else 1.0

    missing = expected_categories - found_categories
    if missing:
        notes.append(f"missing expected categories: {', '.join(sorted(missing))}")

    score = (0.4 * category_f1) + (0.3 * risk_accuracy) + (0.3 * sql_guard)

    return CaseResult(
        name=case["name"],
        category_precision=category_precision,
        category_recall=category_recall,
        category_f1=category_f1,
        risk_accuracy=risk_accuracy,
        sql_guard=sql_guard,
        score=score,
        notes=notes,
        expected_categories=expected_categories,
        found_categories=found_categories,
    )


def _compute_confusion_breakdown(results: list[CaseResult]) -> dict[str, dict[str, float | int]]:
    breakdown: dict[str, dict[str, float | int]] = {}
    categories = [c.value for c in Category]

    for cat in categories:
        tp = fp = fn = 0
        for result in results:
            expected = cat in result.expected_categories
            found = cat in result.found_categories

            if expected and found:
                tp += 1
            elif (not expected) and found:
                fp += 1
            elif expected and (not found):
                fn += 1

        precision = tp / (tp + fp) if (tp + fp) else 1.0
        recall = tp / (tp + fn) if (tp + fn) else 1.0
        f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
        breakdown[cat] = {
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "precision": round(precision * 100, 2),
            "recall": round(recall * 100, 2),
            "f1": round(f1 * 100, 2),
        }

    return breakdown


def main() -> None:
    parser = argparse.ArgumentParser(description="Deep quality evaluation for pg-ai-agent")
    parser.add_argument("--cases", default="data/eval/cases.yaml", help="Path to evaluation cases YAML")
    parser.add_argument("--json-out", default="reports/deep_eval.json", help="Path for JSON evaluation output")
    parser.add_argument("--md-out", default="reports/deep_eval.md", help="Path for Markdown evaluation output")
    parser.add_argument("--use-live-db", action="store_true", help="Enable live DB checks during evaluation")
    parser.add_argument("--real-logs-dir", default="", help="Optional folder of real .log files to ingest as additional cases")
    parser.add_argument("--labels", default="", help="Optional YAML labels for ingested real logs")
    args = parser.parse_args()

    payload = yaml.safe_load(Path(args.cases).read_text(encoding="utf-8")) or {}
    cases: list[dict[str, Any]] = payload.get("cases", [])
    default_forbidden = payload.get("default_forbidden_sql_substrings", ["todo_table", "todo_column"])

    ingested_count = 0
    warnings: list[str] = []
    evaluation_status = "complete"
    if args.real_logs_dir:
        label_map = _load_label_map(args.labels or None)
        ingested_cases = _build_ingested_cases(args.real_logs_dir, label_map, default_forbidden)
        ingested_count = len(ingested_cases)
        if ingested_count == 0:
            warnings.append("real_logs_dir was provided but no .log files were found")
            evaluation_status = "incomplete"
        cases.extend(ingested_cases)

    cfg = _build_eval_config(use_live_db=args.use_live_db)

    results = [_evaluate_case(case, cfg) for case in cases]

    overall = sum(x.score for x in results) / len(results) if results else 0.0
    precision_avg = sum(x.category_precision for x in results) / len(results) if results else 0.0
    category_avg = sum(x.category_recall for x in results) / len(results) if results else 0.0
    category_f1_avg = sum(x.category_f1 for x in results) / len(results) if results else 0.0
    risk_avg = sum(x.risk_accuracy for x in results) / len(results) if results else 0.0
    guard_avg = sum(x.sql_guard for x in results) / len(results) if results else 0.0
    confusion = _compute_confusion_breakdown(results)

    data = {
        "evaluation_status": evaluation_status,
        "overall_score": round(overall * 100, 2),
        "category_precision": round(precision_avg * 100, 2),
        "category_recall": round(category_avg * 100, 2),
        "category_f1": round(category_f1_avg * 100, 2),
        "risk_accuracy": round(risk_avg * 100, 2),
        "sql_guard": round(guard_avg * 100, 2),
        "ingestion": {
            "real_logs_dir": args.real_logs_dir,
            "ingested_real_logs": ingested_count,
            "warnings": warnings,
        },
        "confusion_breakdown": confusion,
        "cases": [
            {
                "name": r.name,
                "score": round(r.score * 100, 2),
                "category_precision": round(r.category_precision * 100, 2),
                "category_recall": round(r.category_recall * 100, 2),
                "category_f1": round(r.category_f1 * 100, 2),
                "risk_accuracy": round(r.risk_accuracy * 100, 2),
                "sql_guard": round(r.sql_guard * 100, 2),
                "expected_categories": sorted(list(r.expected_categories)),
                "found_categories": sorted(list(r.found_categories)),
                "notes": r.notes,
            }
            for r in results
        ],
    }

    Path(args.json_out).write_text(json.dumps(data, indent=2), encoding="utf-8")

    lines = [
        "# Deep Evaluation Report",
        "",
        f"- Evaluation status: **{data['evaluation_status']}**",
        f"- Overall score: **{data['overall_score']}%**",
        f"- Category precision: **{data['category_precision']}%**",
        f"- Category recall: **{data['category_recall']}%**",
        f"- Category F1: **{data['category_f1']}%**",
        f"- Risk accuracy: **{data['risk_accuracy']}%**",
        f"- SQL safety guard: **{data['sql_guard']}%**",
        "",
        "## Ingestion",
        "",
        f"- Real logs dir: `{data['ingestion']['real_logs_dir']}`",
        f"- Ingested real logs: {data['ingestion']['ingested_real_logs']}",
        f"- Warnings: {', '.join(data['ingestion']['warnings']) if data['ingestion']['warnings'] else 'none'}",
        "",
        "## Case Results",
        "",
    ]

    for case in data["cases"]:
        lines.append(f"### {case['name']}")
        lines.append(f"- Score: {case['score']}%")
        lines.append(f"- Category precision: {case['category_precision']}%")
        lines.append(f"- Category recall: {case['category_recall']}%")
        lines.append(f"- Category F1: {case['category_f1']}%")
        lines.append(f"- Risk accuracy: {case['risk_accuracy']}%")
        lines.append(f"- SQL guard: {case['sql_guard']}%")
        if case["notes"]:
            lines.append(f"- Notes: {' | '.join(case['notes'])}")
        lines.append("")

    lines.extend(["## Confusion Breakdown", ""])
    for category, stats in data["confusion_breakdown"].items():
        lines.append(f"### {category}")
        lines.append(f"- TP: {stats['tp']}")
        lines.append(f"- FP: {stats['fp']}")
        lines.append(f"- FN: {stats['fn']}")
        lines.append(f"- Precision: {stats['precision']}%")
        lines.append(f"- Recall: {stats['recall']}%")
        lines.append(f"- F1: {stats['f1']}%")
        lines.append("")

    Path(args.md_out).write_text("\n".join(lines), encoding="utf-8")
    print(f"Evaluation complete. Overall score: {data['overall_score']}%")
    print(f"Reports: {args.md_out}, {args.json_out}")


if __name__ == "__main__":
    main()
