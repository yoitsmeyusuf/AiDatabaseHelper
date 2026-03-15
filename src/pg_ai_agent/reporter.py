from __future__ import annotations

import json
from pathlib import Path

from pg_ai_agent.models import AgentReport


def write_markdown_report(report: AgentReport, output_path: str | Path) -> None:
    lines: list[str] = [
        "# PostgreSQL AI Agent Analysis",
        "",
        f"## Summary\n{report.summary}",
        "",
        "## Findings",
    ]
    for f in report.findings:
        lines.extend(
            [
                f"### {f.title}",
                f"- Category: `{f.category.value}`",
                f"- Severity: `{f.severity.value}`",
                f"- Risk: `{f.risk.value}`",
                f"- Recommendation: {f.recommendation}",
                "- Evidence:",
            ]
        )
        for e in f.evidence:
            lines.append(f"  - {e}")
        lines.append("")

    lines.append("## Action Plans")
    for a in report.action_plans:
        lines.extend(
            [
                f"### {a.id} - {a.title}",
                f"- Category: `{a.category.value}`",
                f"- Type: `{a.action_type.value}`",
                f"- Risk: `{a.risk.value}`",
                f"- Rationale: {a.rationale}",
            ]
        )
        if a.sql:
            lines.append("```sql")
            lines.append(a.sql)
            lines.append("```")
        if a.config_patch:
            lines.append("```json")
            lines.append(json.dumps(a.config_patch, indent=2))
            lines.append("```")

    lines.extend(
        [
            "## Execution",
            f"- Safe actions executed: {', '.join(report.safe_actions_executed) if report.safe_actions_executed else 'none'}",
            f"- Hazardous actions blocked: {', '.join(report.hazardous_actions_blocked) if report.hazardous_actions_blocked else 'none'}",
            "",
        ]
    )

    Path(output_path).write_text("\n".join(lines), encoding="utf-8")


def write_json_report(report: AgentReport, output_path: str | Path) -> None:
    Path(output_path).write_text(report.model_dump_json(indent=2), encoding="utf-8")
