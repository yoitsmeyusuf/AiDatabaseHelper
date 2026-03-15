from __future__ import annotations

import json
from collections import Counter
from typing import Any

from pg_ai_agent.analyzers import analyze_events
from pg_ai_agent.config import AgentConfig
from pg_ai_agent.db_schema import fetch_schema_snapshot, has_single_column_index, render_schema_for_prompt
from pg_ai_agent.executor import execute_actions
from pg_ai_agent.llm import LocalHuggingFaceAdvisor
from pg_ai_agent.log_parser import parse_log_file
from pg_ai_agent.models import AgentReport
from pg_ai_agent.planner import build_action_plan
from pg_ai_agent.sql_hints import extract_index_target


def _build_summary(findings_count: int, actions_count: int, llm_note: str) -> str:
    return f"Generated {findings_count} findings and {actions_count} action plans from PostgreSQL logs. {llm_note}"


def _extract_first_json_object(raw_text: str) -> str:
    text = (raw_text or "").strip()
    if not text:
        return ""

    start = text.find("{")
    if start < 0:
        return ""

    depth = 0
    in_string = False
    escaped = False
    for idx, ch in enumerate(text[start:], start=start):
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue

        if ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start : idx + 1]

    return ""


def _as_list_of_strings(value: Any, limit: int = 3) -> list[str]:
    if not isinstance(value, list):
        return []

    out: list[str] = []
    seen: set[str] = set()
    for item in value:
        text = str(item).strip()
        if not text:
            continue
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(text)
        if len(out) >= limit:
            break
    return out


def _fallback_llm_note(findings, actions_count: int) -> str:
    if not findings and actions_count == 0:
        return "No major issues were detected in the analyzed window."

    top_categories = ", ".join(
        [
            cat
            for cat, _ in Counter(f.category.value for f in findings).most_common(3)
        ]
    )
    if top_categories:
        return f"Top categories: {top_categories}. Prioritize non-hazardous fixes first and validate in staging before rollout."

    return "Prioritize high-severity items first, then validate SQL changes in staging before production rollout."


def _parse_llm_summary(raw_text: str, findings_count: int, actions_count: int, fallback_note: str) -> str:
    try:
        payload = _extract_first_json_object(raw_text) or raw_text
        data = json.loads(payload)

        executive = str(data.get("executive_summary", "")).strip()
        top_risks = _as_list_of_strings(data.get("top_risks", []), limit=3)
        immediate = _as_list_of_strings(data.get("immediate_actions", []), limit=3)

        top_risks_line = ", ".join(top_risks)
        immediate_line = ", ".join(immediate)

        details = [x for x in [executive, f"Top risks: {top_risks_line}" if top_risks_line else "", f"Immediate actions: {immediate_line}" if immediate_line else ""] if x]
        if details:
            return " ".join(details)
    except Exception:
        pass

    if fallback_note:
        return fallback_note

    return f"Generated analysis with {findings_count} findings and {actions_count} actions."


def _build_llm_prompt(findings, plans, schema_snapshot, events_count: int) -> str:
    finding_lines = [
        f"- [{f.severity.value}/{f.category.value}] {f.title} | recommendation: {f.recommendation}"
        for f in findings[:12]
    ]
    plan_lines = [
        f"- [{p.risk.value}/{p.category.value}] {p.id} {p.title}"
        + (f" | sql: {p.sql}" if p.sql else "")
        for p in plans[:12]
    ]

    return (
        "You are a senior PostgreSQL reliability and performance advisor. "
        "Return STRICT JSON only with keys: executive_summary (string), top_risks (array of strings), immediate_actions (array of strings). "
        "No markdown, no explanations outside JSON.\n\n"
        f"Context: events={events_count}, findings={len(findings)}, action_plans={len(plans)}\n"
        "Top findings:\n"
        + ("\n".join(finding_lines) if finding_lines else "- none")
        + "\n\nPlanned actions:\n"
        + ("\n".join(plan_lines) if plan_lines else "- none")
        + "\n\nSchema snapshot:\n"
        + render_schema_for_prompt(schema_snapshot)
    )


def _drop_existing_index_actions(plans, dsn: str):
    filtered = []
    for plan in plans:
        if plan.category.value != "index" or not plan.sql:
            filtered.append(plan)
            continue

        table_name, column_name = extract_index_target(plan.sql)
        if not table_name or not column_name:
            filtered.append(plan)
            continue

        try:
            if has_single_column_index(dsn, table_name, column_name):
                continue
        except Exception:
            # If check fails, keep recommendation rather than dropping silently.
            filtered.append(plan)
            continue

        filtered.append(plan)

    return filtered


def run_agent(log_file: str, config: AgentConfig) -> AgentReport:
    events = parse_log_file(log_file)
    schema_snapshot = []
    if config.database.enabled and config.database.dsn:
        try:
            schema_snapshot = fetch_schema_snapshot(config.database.dsn)
        except Exception:
            schema_snapshot = []

    findings, signals = analyze_events(events, config.thresholds, schema_snapshot=schema_snapshot)
    plans = build_action_plan(signals)

    if config.database.enabled and config.database.dsn:
        plans = _drop_existing_index_actions(plans, config.database.dsn)

    fallback_note = _fallback_llm_note(findings, len(plans))
    if config.llm.enabled:
        llm = LocalHuggingFaceAdvisor(config.llm)
        prompt = _build_llm_prompt(findings, plans, schema_snapshot, events_count=len(events))
        llm_note = _parse_llm_summary(llm.suggest(prompt), len(findings), len(plans), fallback_note=fallback_note)
    else:
        llm_note = fallback_note

    execution = execute_actions(config, plans)
    report = AgentReport(
        summary=_build_summary(len(findings), len(plans), llm_note[:350]),
        findings=findings,
        action_plans=plans,
        safe_actions_executed=execution.safe_applied,
        hazardous_actions_blocked=execution.hazardous_blocked,
    )
    return report
