from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field


class DatabaseConfig(BaseModel):
    enabled: bool = False
    dsn: str = ""
    dsn_env: str = "PG_DSN"


class LLMConfig(BaseModel):
    enabled: bool = True
    model_id: str = "TinyLlama/TinyLlama-1.1B-Chat-v1.0"
    adapter_path: str = ""
    max_new_tokens: int = 256
    temperature: float = 0.2


class ExecutionConfig(BaseModel):
    apply_safe_actions: bool = False
    dry_run: bool = True
    safe_sql_prefixes: list[str] = Field(
        default_factory=lambda: [
            "create index concurrently",
            "vacuum (analyze)",
        ]
    )
    safe_action_max_retries: int = 2
    safe_action_retry_backoff_sec: float = 0.5
    audit_log_path: str = "reports/audit/action_audit.jsonl"
    require_human_approval: bool = False
    require_approval_for_index_sql: bool = False
    max_safe_actions_without_approval: int = 1
    approval_request_path: str = "reports/approvals/pending_actions.json"
    approval_token_env: str = "PG_AGENT_APPROVAL_TOKEN"


class ThresholdConfig(BaseModel):
    slow_query_ms: int = 800
    deadlock_window_minutes: int = 30
    bloat_indicator_keywords: list[str] = Field(default_factory=lambda: ["bloat", "autovacuum"])


class AgentConfig(BaseModel):
    database: DatabaseConfig = Field(default_factory=DatabaseConfig)
    llm: LLMConfig = Field(default_factory=LLMConfig)
    execution: ExecutionConfig = Field(default_factory=ExecutionConfig)
    thresholds: ThresholdConfig = Field(default_factory=ThresholdConfig)


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _read_yaml(path: str | Path) -> dict[str, Any]:
    file = Path(path)
    if not file.exists():
        return {}
    data = yaml.safe_load(file.read_text(encoding="utf-8"))
    return data or {}


def load_config(config_path: str | Path, profile: str | None = None, profiles_dir: str | Path = "config/profiles") -> AgentConfig:
    data = _read_yaml(config_path)

    if profile:
        profile_path = Path(profiles_dir) / f"{profile}.yaml"
        profile_data = _read_yaml(profile_path)
        data = _deep_merge(data, profile_data)

    config = AgentConfig.model_validate(data or {})

    # Prefer DSN from environment variable for secret safety.
    env_key = config.database.dsn_env.strip() if config.database.dsn_env else ""
    if env_key:
        env_dsn = os.getenv(env_key, "").strip()
        if env_dsn:
            config.database.dsn = env_dsn

    return config
