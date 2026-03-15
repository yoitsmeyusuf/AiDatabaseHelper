from __future__ import annotations

import time
import uuid
from dataclasses import dataclass

from pg_ai_agent.config import AgentConfig
from pg_ai_agent.models import ActionPlan, ActionType
from pg_ai_agent.observability import append_jsonl, utc_now_iso, write_json
from pg_ai_agent.policy import can_auto_apply


@dataclass
class ExecutionResult:
    safe_applied: list[str]
    hazardous_blocked: list[str]


def _audit(config: AgentConfig, action: ActionPlan, status: str, detail: str) -> None:
    append_jsonl(
        config.execution.audit_log_path,
        {
            "ts": utc_now_iso(),
            "action_id": action.id,
            "category": action.category.value,
            "type": action.action_type.value,
            "risk": action.risk.value,
            "status": status,
            "detail": detail,
        },
    )


def _is_allowed_sql(config: AgentConfig, sql: str) -> bool:
    norm = sql.strip().lower()
    return any(norm.startswith(prefix.lower()) for prefix in config.execution.safe_sql_prefixes)


def _needs_human_approval(config: AgentConfig, safe_actions: list[ActionPlan]) -> bool:
    if not config.execution.require_human_approval:
        return False

    if len(safe_actions) > max(0, config.execution.max_safe_actions_without_approval):
        return True

    if config.execution.require_approval_for_index_sql:
        for action in safe_actions:
            if action.action_type == ActionType.sql and action.sql and action.sql.strip().lower().startswith("create index"):
                return True

    return False


def _request_approval(config: AgentConfig, safe_actions: list[ActionPlan]) -> str:
    approval_id = str(uuid.uuid4())
    write_json(
        config.execution.approval_request_path,
        {
            "approval_id": approval_id,
            "status": "pending",
            "requested_at": utc_now_iso(),
            "actions": [
                {
                    "id": a.id,
                    "category": a.category.value,
                    "type": a.action_type.value,
                    "sql": a.sql,
                }
                for a in safe_actions
            ],
        },
    )
    return approval_id


def _is_approved(config: AgentConfig) -> bool:
    from pathlib import Path
    import json
    import os

    request_path = Path(config.execution.approval_request_path)
    if not request_path.exists():
        return False

    payload = json.loads(request_path.read_text(encoding="utf-8"))
    approval_id = str(payload.get("approval_id", "")).strip()
    if not approval_id:
        return False

    token = os.getenv(config.execution.approval_token_env, "").strip()
    if token != approval_id:
        return False

    payload["status"] = "approved"
    payload["approved_at"] = utc_now_iso()
    request_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return True


def execute_actions(config: AgentConfig, action_plans: list[ActionPlan]) -> ExecutionResult:
    safe_applied: list[str] = []
    hazardous_blocked: list[str] = []

    conn = None
    if config.database.enabled and config.execution.apply_safe_actions and not config.execution.dry_run:
        import psycopg

        conn = psycopg.connect(config.database.dsn)
        conn.autocommit = True

    safe_candidates = [a for a in action_plans if can_auto_apply(a)]
    if config.execution.apply_safe_actions and _needs_human_approval(config, safe_candidates):
        if not _is_approved(config):
            approval_id = _request_approval(config, safe_candidates)
            for action in safe_candidates:
                _audit(config, action, "pending_human_approval", f"approval_id={approval_id}")
            return ExecutionResult(safe_applied=safe_applied, hazardous_blocked=[a.id for a in action_plans if not can_auto_apply(a)])

    try:
        for action in action_plans:
            if not can_auto_apply(action):
                hazardous_blocked.append(action.id)
                _audit(config, action, "blocked_hazardous", "hazardous action blocked by policy")
                continue

            if not config.execution.apply_safe_actions:
                _audit(config, action, "skipped_apply_disabled", "safe actions disabled by config")
                continue

            if action.action_type != ActionType.sql or not action.sql:
                safe_applied.append(action.id)
                _audit(config, action, "applied_guidance", "non-sql safe guidance marked as applied")
                continue

            if not _is_allowed_sql(config, action.sql):
                _audit(config, action, "blocked_sql_not_allowlisted", "safe sql not in allowlist")
                continue

            if config.execution.dry_run:
                safe_applied.append(f"{action.id} (dry-run)")
                _audit(config, action, "dry_run", "safe sql execution simulated")
                continue

            if conn is None:
                _audit(config, action, "skipped_no_connection", "database connection unavailable")
                continue

            last_error = ""
            retries = max(0, config.execution.safe_action_max_retries)
            for attempt in range(retries + 1):
                try:
                    with conn.cursor() as cur:
                        cur.execute(action.sql)
                    safe_applied.append(action.id)
                    _audit(config, action, "applied_sql", f"executed on attempt {attempt + 1}")
                    last_error = ""
                    break
                except Exception as exc:  # pragma: no cover - runtime DB dependent
                    last_error = str(exc)
                    if attempt < retries:
                        time.sleep(max(0.0, config.execution.safe_action_retry_backoff_sec))
                    else:
                        _audit(config, action, "failed_sql", f"failed after retries: {last_error}")
    finally:
        if conn is not None:
            conn.close()

    return ExecutionResult(safe_applied=safe_applied, hazardous_blocked=hazardous_blocked)
