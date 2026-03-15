from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class Severity(str, Enum):
    low = "low"
    medium = "medium"
    high = "high"
    critical = "critical"


class Category(str, Enum):
    index = "index"
    query_rewrite = "query_rewrite"
    tuning = "tuning"
    deadlock = "deadlock"
    bloat_vacuum = "bloat_vacuum"
    schema_type = "schema_type"


class RiskLevel(str, Enum):
    non_hazardous = "NON_HAZARDOUS"
    hazardous = "HAZARDOUS"


class ActionType(str, Enum):
    sql = "sql"
    config = "config"
    guidance = "guidance"


class LogEvent(BaseModel):
    raw_line: str
    timestamp: str | None = None
    message: str
    duration_ms: float | None = None
    sql_text: str | None = None


class Finding(BaseModel):
    category: Category
    severity: Severity
    title: str
    evidence: list[str] = Field(default_factory=list)
    recommendation: str
    risk: RiskLevel


class AnalyzerSignal(BaseModel):
    category: Category
    title: str
    details: str
    sql_candidate: str | None = None
    config_candidate: dict[str, Any] | None = None


class ActionPlan(BaseModel):
    id: str
    category: Category
    title: str
    action_type: ActionType
    risk: RiskLevel
    sql: str | None = None
    config_patch: dict[str, Any] | None = None
    rationale: str
    rollback: str | None = None


class AgentReport(BaseModel):
    summary: str
    findings: list[Finding]
    action_plans: list[ActionPlan]
    safe_actions_executed: list[str] = Field(default_factory=list)
    hazardous_actions_blocked: list[str] = Field(default_factory=list)
