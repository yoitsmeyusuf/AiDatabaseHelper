from pg_ai_agent.config import AgentConfig
from pg_ai_agent.engine import run_agent


def test_agent_smoke():
    cfg = AgentConfig()
    cfg.llm.enabled = False
    cfg.execution.apply_safe_actions = False

    report = run_agent("data/logs/sample_postgres.log", cfg)

    assert len(report.findings) >= 1
    assert any(a.risk.value == "HAZARDOUS" for a in report.action_plans) or len(report.action_plans) >= 1
