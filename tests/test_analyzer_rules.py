from pg_ai_agent.analyzers.rules import analyze_events
from pg_ai_agent.config import ThresholdConfig
from pg_ai_agent.models import LogEvent


def test_skips_index_finding_for_non_indexable_slow_query():
    events = [
        LogEvent(
            raw_line="LOG: duration: 905 ms statement: SELECT pg_sleep(0.9);",
            message="LOG",
            duration_ms=905.0,
            sql_text="SELECT pg_sleep(0.9);",
        )
    ]

    findings, plans = analyze_events(events, ThresholdConfig(slow_query_ms=800))

    categories = {f.category.value for f in findings}
    assert "index" not in categories

    plan_categories = {p.category.value for p in plans}
    assert "index" not in plan_categories


def test_generates_index_finding_for_indexable_slow_query():
    events = [
        LogEvent(
            raw_line="LOG: duration: 905 ms statement: SELECT * FROM public.orders WHERE customer_id = 42;",
            message="LOG",
            duration_ms=905.0,
            sql_text="SELECT * FROM public.orders WHERE customer_id = 42;",
        )
    ]

    findings, plans = analyze_events(events, ThresholdConfig(slow_query_ms=800))

    categories = {f.category.value for f in findings}
    assert "index" in categories

    index_sql = [p.sql_candidate for p in plans if p.category.value == "index"]
    assert index_sql and "CREATE INDEX CONCURRENTLY" in (index_sql[0] or "")
