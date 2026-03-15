from __future__ import annotations

from pg_ai_agent.models import ActionPlan, Category, RiskLevel


HAZARDOUS_SQL_KEYWORDS = (
    "drop table",
    "truncate",
    "delete from",
    "alter table",
    "drop index",
)


def classify_risk_for_sql(sql: str | None, category: Category) -> RiskLevel:
    if not sql:
        # Operational guidance for tuning/schema/deadlock should require manual review.
        return (
            RiskLevel.hazardous
            if category in {Category.tuning, Category.schema_type, Category.deadlock}
            else RiskLevel.non_hazardous
        )

    sql_l = sql.lower()
    if any(keyword in sql_l for keyword in HAZARDOUS_SQL_KEYWORDS):
        return RiskLevel.hazardous

    if category in {Category.index, Category.query_rewrite, Category.bloat_vacuum}:
        return RiskLevel.non_hazardous

    return RiskLevel.hazardous


def can_auto_apply(action: ActionPlan) -> bool:
    return action.risk == RiskLevel.non_hazardous
