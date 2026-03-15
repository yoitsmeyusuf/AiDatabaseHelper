from __future__ import annotations

from pg_ai_agent.config import ThresholdConfig
from pg_ai_agent.db_schema import find_table_columns, TableSchema
from pg_ai_agent.models import AnalyzerSignal, Category, Finding, LogEvent, RiskLevel, Severity
from pg_ai_agent.sql_hints import extract_table_and_filter_column


def analyze_events(
    events: list[LogEvent],
    thresholds: ThresholdConfig,
    schema_snapshot: list[TableSchema] | None = None,
) -> tuple[list[Finding], list[AnalyzerSignal]]:
    findings: list[Finding] = []
    signals: list[AnalyzerSignal] = []

    slow_queries = [e for e in events if e.duration_ms and e.duration_ms >= thresholds.slow_query_ms]
    indexable_slow_queries = []
    for event in slow_queries:
        if not event.sql_text:
            continue
        table_name, filter_col = extract_table_and_filter_column(event.sql_text)
        if table_name and filter_col:
            indexable_slow_queries.append(event)

    if indexable_slow_queries:
        evidence = [f"{e.duration_ms}ms | {e.sql_text or e.raw_line}" for e in indexable_slow_queries[:5]]
        findings.append(
            Finding(
                category=Category.index,
                severity=Severity.high,
                title="Repeated slow queries detected",
                evidence=evidence,
                recommendation="Create selective indexes for repeated filters and joins.",
                risk=RiskLevel.non_hazardous,
            )
        )
        sample_sql = next((e.sql_text for e in indexable_slow_queries if e.sql_text), None)
        if sample_sql:
            table_name, filter_col = extract_table_and_filter_column(sample_sql)
            sql_candidate = None
            if table_name and filter_col:
                idx_target = table_name
                col_target = filter_col
                if schema_snapshot:
                    table_data = find_table_columns(schema_snapshot, table_name)
                    if table_data is not None:
                        idx_target = table_data[0]
                        if filter_col not in table_data[1]:
                            col_target = table_data[1][0]
                sanitized_table = idx_target.replace('.', '_').replace(chr(34), "")
                normalized_idx_name = f"idx_auto_{sanitized_table}_{col_target}"
                sql_candidate = (
                    f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {normalized_idx_name} "
                    f"ON {idx_target} ({col_target});"
                )

            signals.append(
                AnalyzerSignal(
                    category=Category.index,
                    title="Potential missing index",
                    details="Slow WHERE query pattern suggests index opportunity.",
                    sql_candidate=sql_candidate,
                )
            )

    orm_patterns = [e for e in events if e.sql_text and "select *" in e.sql_text.lower()]
    if orm_patterns:
        findings.append(
            Finding(
                category=Category.query_rewrite,
                severity=Severity.medium,
                title="ORM-generated broad queries found",
                evidence=[e.sql_text or e.raw_line for e in orm_patterns[:5]],
                recommendation="Rewrite to fetch explicit columns, add pagination, and avoid N+1 patterns.",
                risk=RiskLevel.non_hazardous,
            )
        )
        signals.append(
            AnalyzerSignal(
                category=Category.query_rewrite,
                title="Rewrite SELECT * patterns",
                details="Use explicit columns and narrower predicates.",
            )
        )

    deadlocks = [
        e
        for e in events
        if "error:" in e.raw_line.lower() and "deadlock detected" in e.message.lower()
    ]
    if deadlocks:
        findings.append(
            Finding(
                category=Category.deadlock,
                severity=Severity.critical,
                title="Deadlocks observed",
                evidence=[e.raw_line for e in deadlocks[:5]],
                recommendation="Enforce consistent transaction lock ordering and reduce lock scope.",
                risk=RiskLevel.hazardous,
            )
        )
        signals.append(
            AnalyzerSignal(
                category=Category.deadlock,
                title="Deadlock mitigation required",
                details="Investigate conflicting transactions and isolation levels.",
            )
        )

    bloat_hits = [
        e
        for e in events
        if any(keyword.lower() in e.raw_line.lower() for keyword in thresholds.bloat_indicator_keywords)
    ]
    if bloat_hits:
        findings.append(
            Finding(
                category=Category.bloat_vacuum,
                severity=Severity.high,
                title="Bloat/autovacuum signals found",
                evidence=[e.raw_line for e in bloat_hits[:5]],
                recommendation="Tune autovacuum thresholds and schedule maintenance VACUUM/REINDEX.",
                risk=RiskLevel.non_hazardous,
            )
        )
        signals.append(
            AnalyzerSignal(
                category=Category.bloat_vacuum,
                title="Vacuum tuning hint",
                details="Adjust autovacuum scale factors for high-churn tables.",
                sql_candidate="VACUUM (ANALYZE);",
            )
        )

    schema_error_signatures = (
        "invalid input syntax",
        "column",
        "relation",
        "does not exist",
        "cannot cast",
        "is of type",
    )
    schema_errors = [
        e
        for e in events
        if "error:" in e.raw_line.lower() and any(sig in e.message.lower() for sig in schema_error_signatures)
    ]
    if schema_errors:
        findings.append(
            Finding(
                category=Category.schema_type,
                severity=Severity.high,
                title="Schema/type errors detected",
                evidence=[e.raw_line for e in schema_errors[:5]],
                recommendation="Align ORM/entity types with DB schema and add explicit casts where needed.",
                risk=RiskLevel.hazardous,
            )
        )
        signals.append(
            AnalyzerSignal(
                category=Category.schema_type,
                title="Schema alignment needed",
                details="Potential unsafe ALTER operations required; manual review mandatory.",
                sql_candidate="-- Manual review required: generate ALTER based on exact schema and migration plan.",
            )
        )

    # Configuration tuning hint based on overall slow query pressure.
    if len(slow_queries) >= 3:
        percentile_ms = sorted([e.duration_ms for e in slow_queries if e.duration_ms])[-1]
        findings.append(
            Finding(
                category=Category.tuning,
                severity=Severity.medium,
                title="Instance tuning opportunity",
                evidence=[f"Slow-query count: {len(slow_queries)}", f"Worst observed: {percentile_ms}ms"],
                recommendation="Tune work_mem/shared_buffers/effective_cache_size and validate with pg_stat_statements.",
                risk=RiskLevel.hazardous,
            )
        )
        signals.append(
            AnalyzerSignal(
                category=Category.tuning,
                title="PostgreSQL config tuning suggestion",
                details="Workload indicates memory and planner tuning opportunities.",
                config_candidate={
                    "work_mem": "16MB",
                    "effective_cache_size": "4GB",
                    "shared_buffers": "1GB",
                },
            )
        )

    # If nothing found, still return a low-severity summary.
    if not findings:
        findings.append(
            Finding(
                category=Category.query_rewrite,
                severity=Severity.low,
                title="No major anomalies detected",
                evidence=["Input log did not include recognizable optimization errors."],
                recommendation="Enable log_min_duration_statement and deadlock logging for richer analysis.",
                risk=RiskLevel.non_hazardous,
            )
        )

    # Deduplicate same title/category signals.
    dedup: dict[tuple[str, str], AnalyzerSignal] = {}
    for signal in signals:
        dedup[(signal.category.value, signal.title)] = signal

    return findings, list(dedup.values())
