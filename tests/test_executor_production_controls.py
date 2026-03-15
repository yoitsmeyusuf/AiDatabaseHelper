from pathlib import Path

from pg_ai_agent.config import AgentConfig
from pg_ai_agent.executor import execute_actions
from pg_ai_agent.models import ActionPlan, ActionType, Category, RiskLevel


def _base_config(tmp_path: Path) -> AgentConfig:
    cfg = AgentConfig()
    cfg.database.enabled = False
    cfg.execution.apply_safe_actions = True
    cfg.execution.dry_run = True
    cfg.execution.safe_sql_prefixes = ["vacuum (analyze)"]
    cfg.execution.audit_log_path = str(tmp_path / "audit.jsonl")
    return cfg


def test_executor_blocks_non_allowlisted_sql(tmp_path: Path):
    cfg = _base_config(tmp_path)
    action = ActionPlan(
        id="A100",
        category=Category.index,
        title="index sql",
        action_type=ActionType.sql,
        risk=RiskLevel.non_hazardous,
        sql="CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_t ON public.t (c);",
        rationale="test",
    )

    result = execute_actions(cfg, [action])

    assert result.safe_applied == []
    log_text = Path(cfg.execution.audit_log_path).read_text(encoding="utf-8")
    assert "blocked_sql_not_allowlisted" in log_text


def test_executor_applies_allowlisted_sql_in_dry_run(tmp_path: Path):
    cfg = _base_config(tmp_path)
    action = ActionPlan(
        id="A101",
        category=Category.bloat_vacuum,
        title="vacuum sql",
        action_type=ActionType.sql,
        risk=RiskLevel.non_hazardous,
        sql="VACUUM (ANALYZE);",
        rationale="test",
    )

    result = execute_actions(cfg, [action])

    assert result.safe_applied == ["A101 (dry-run)"]
    log_text = Path(cfg.execution.audit_log_path).read_text(encoding="utf-8")
    assert "dry_run" in log_text
