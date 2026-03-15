from __future__ import annotations

from pg_ai_agent.models import ActionPlan, ActionType, AnalyzerSignal, Category
from pg_ai_agent.policy import classify_risk_for_sql


def build_action_plan(signals: list[AnalyzerSignal]) -> list[ActionPlan]:
    plans: list[ActionPlan] = []
    for idx, signal in enumerate(signals, start=1):
        action_type = ActionType.sql if signal.sql_candidate else ActionType.config if signal.config_candidate else ActionType.guidance
        risk = classify_risk_for_sql(signal.sql_candidate, signal.category)

        plans.append(
            ActionPlan(
                id=f"A{idx:03d}",
                category=signal.category,
                title=signal.title,
                action_type=action_type,
                risk=risk,
                sql=signal.sql_candidate,
                config_patch=signal.config_candidate,
                rationale=signal.details,
                rollback="Review migration rollback strategy before production deployment.",
            )
        )
    return plans
