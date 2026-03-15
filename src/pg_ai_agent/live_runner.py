from __future__ import annotations

import argparse
import json
import random
import time
from datetime import datetime, timezone
from pathlib import Path

import psycopg

from pg_ai_agent.config import load_config
from pg_ai_agent.engine import run_agent
from pg_ai_agent.observability import append_jsonl, write_json
from pg_ai_agent.reporter import write_json_report, write_markdown_report


def _ts() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _append_line(log_file: Path, line: str) -> None:
    log_file.parent.mkdir(parents=True, exist_ok=True)
    with log_file.open("a", encoding="utf-8") as fh:
        fh.write(line.rstrip() + "\n")


def _rotate_log_if_needed(log_file: Path, rotate_bytes: int) -> None:
    if rotate_bytes <= 0 or not log_file.exists():
        return
    if log_file.stat().st_size < rotate_bytes:
        return

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    rotated = log_file.with_name(f"{log_file.stem}_{stamp}.log")
    log_file.rename(rotated)


def _build_analysis_window(log_file: Path, report_dir: Path, max_lines: int) -> Path:
    window_path = report_dir / "analysis_window.log"
    if not log_file.exists():
        window_path.write_text("", encoding="utf-8")
        return window_path

    if max_lines <= 0:
        content = log_file.read_text(encoding="utf-8", errors="ignore")
        window_path.write_text(content, encoding="utf-8")
        return window_path

    lines = log_file.read_text(encoding="utf-8", errors="ignore").splitlines()
    window_path.write_text("\n".join(lines[-max_lines:]) + ("\n" if lines else ""), encoding="utf-8")
    return window_path


def _write_trend_report(trend_rows: list[dict], report_dir: Path) -> None:
    json_path = report_dir / "analysis_trend.json"
    md_path = report_dir / "analysis_trend.md"

    payload = {"points": trend_rows}
    json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    lines = [
        "# Live Trend Report",
        "",
        "| Cycle | Findings | Actions | Hazardous Blocked | Categories |",
        "|---:|---:|---:|---:|---|",
    ]

    for row in trend_rows:
        categories = ", ".join(row["categories"])
        lines.append(
            f"| {row['cycle']} | {row['findings']} | {row['actions']} | {row['hazardous_blocked']} | {categories} |"
        )

    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_heartbeat(path: Path, cycle: int, state: str, detail: str = "") -> None:
    write_json(
        path,
        {
            "ts": _ts(),
            "cycle": cycle,
            "state": state,
            "detail": detail,
        },
    )


def _run_agent_with_retry(log_path: str, config, retries: int, backoff_sec: float):
    last_error = ""
    for attempt in range(max(0, retries) + 1):
        try:
            return run_agent(log_path, config)
        except Exception as exc:  # pragma: no cover - runtime dependent
            last_error = str(exc)
            if attempt < retries:
                time.sleep(max(0.0, backoff_sec))
    raise RuntimeError(last_error)


def _log_statement(log_file: Path, pid: int, sql: str, elapsed_ms: float) -> None:
    _append_line(log_file, f"{_ts()} UTC [{pid}] LOG:  duration: {elapsed_ms:.3f} ms  statement: {sql}")


def _log_error(log_file: Path, pid: int, error_text: str) -> None:
    first_line = error_text.splitlines()[0].strip()
    _append_line(log_file, f"{_ts()} UTC [{pid}] ERROR: {first_line}")


def _setup_schema(conn: psycopg.Connection) -> None:
    ddl = """
    CREATE TABLE IF NOT EXISTS public.agent_test_orders (
        id bigserial PRIMARY KEY,
        customer_id bigint NOT NULL,
        note text NOT NULL DEFAULT '',
        amount numeric(12,2) NOT NULL DEFAULT 0,
        created_at timestamptz NOT NULL DEFAULT now()
    );
    """
    with conn.cursor() as cur:
        cur.execute(ddl)


def _seed_data(conn: psycopg.Connection, rows: int = 2000) -> None:
    sql = """
    INSERT INTO public.agent_test_orders (customer_id, note, amount)
    SELECT (random() * 5000)::bigint, 'seed', (random() * 1000)::numeric(12,2)
    FROM generate_series(1, %s);
    """
    with conn.cursor() as cur:
        cur.execute(sql, (rows,))


def _ensure_deadlock_rows(conn: psycopg.Connection) -> None:
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM public.agent_test_orders WHERE id IN (1, 2)")
        count = int(cur.fetchone()[0])
        if count < 2:
            cur.execute(
                """
                INSERT INTO public.agent_test_orders (id, customer_id, note, amount)
                VALUES (1, 1, 'lock-a', 10.0), (2, 2, 'lock-b', 20.0)
                ON CONFLICT (id) DO NOTHING;
                """
            )


def _run_workload_cycle(conn: psycopg.Connection, log_file: Path, requests_per_cycle: int, inject_errors: bool) -> None:
    pid = 0
    with conn.cursor() as cur:
        cur.execute("SELECT pg_backend_pid()")
        pid = int(cur.fetchone()[0])

    # Periodic maintenance signal to exercise bloat/vacuum remediation path.
    _append_line(
        log_file,
        f"{_ts()} UTC [{pid}] LOG: autovacuum: processing table \"public.agent_test_orders\"",
    )

    # Frequent ORM-like broad reads.
    for _ in range(requests_per_cycle):
        customer_id = random.randint(1, 4000)
        sql = f"SELECT * FROM public.agent_test_orders WHERE customer_id = {customer_id};"
        t0 = time.perf_counter()
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM public.agent_test_orders WHERE customer_id = %s", (customer_id,))
            cur.fetchall()
        _log_statement(log_file, pid, sql, (time.perf_counter() - t0) * 1000)

    # Simulated slow query pressure on an indexable filter predicate.
    slow_customer = random.randint(1, 4000)
    slow_sql = f"SELECT pg_sleep(0.9), * FROM public.agent_test_orders WHERE customer_id = {slow_customer};"
    t1 = time.perf_counter()
    with conn.cursor() as cur:
        cur.execute("SELECT pg_sleep(0.9), * FROM public.agent_test_orders WHERE customer_id = %s", (slow_customer,))
        cur.fetchall()
    _log_statement(log_file, pid, slow_sql, (time.perf_counter() - t1) * 1000)

    # Type/schema error injection.
    if inject_errors:
        bad_sql = "INSERT INTO public.agent_test_orders (customer_id, note, amount) VALUES ('abc', 'bad', 12.5);"
        t2 = time.perf_counter()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO public.agent_test_orders (customer_id, note, amount) VALUES (%s, %s, %s)",
                    ("abc", "bad", 12.5),
                )
        except Exception as exc:  # pragma: no cover - runtime DB behavior
            _log_statement(log_file, pid, bad_sql, (time.perf_counter() - t2) * 1000)
            _log_error(log_file, pid, str(exc))
            if not conn.autocommit:
                conn.rollback()


def _attempt_deadlock(dsn: str, log_file: Path) -> None:
    conn_a = psycopg.connect(dsn)
    conn_b = psycopg.connect(dsn)
    conn_a.autocommit = False
    conn_b.autocommit = False

    try:
        with conn_a.cursor() as ca, conn_b.cursor() as cb:
            ca.execute("SELECT pg_backend_pid()")
            pid_a = int(ca.fetchone()[0])
            cb.execute("SELECT pg_backend_pid()")
            pid_b = int(cb.fetchone()[0])

            ca.execute("UPDATE public.agent_test_orders SET note='A1' WHERE id=1")
            cb.execute("UPDATE public.agent_test_orders SET note='B1' WHERE id=2")

            # Introduce lock contention pattern.
            try:
                ca.execute("SET lock_timeout = '1200ms'")
                cb.execute("SET lock_timeout = '1200ms'")
                ca.execute("UPDATE public.agent_test_orders SET note='A2' WHERE id=2")
                cb.execute("UPDATE public.agent_test_orders SET note='B2' WHERE id=1")
            except Exception as exc:  # pragma: no cover - runtime DB behavior
                _log_error(log_file, pid_a, str(exc))
                _log_error(log_file, pid_b, str(exc))

            conn_a.rollback()
            conn_b.rollback()
    finally:
        conn_a.close()
        conn_b.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Continuous PostgreSQL live tester + AI agent analyzer")
    parser.add_argument("--config", default="agent_config.yaml", help="Path to agent config YAML")
    parser.add_argument("--profile", default="", help="Optional deployment profile name (dev/stage/prod)")
    parser.add_argument("--workload-log", default="reports/live/live_workload.log", help="Path to generated workload log")
    parser.add_argument("--report-dir", default="reports/live", help="Directory for rolling reports")
    parser.add_argument("--cycles", type=int, default=10, help="Number of cycles; use 0 for endless loop")
    parser.add_argument("--requests-per-cycle", type=int, default=6, help="DB requests per cycle")
    parser.add_argument("--analysis-every", type=int, default=1, help="Run agent analysis every N cycles")
    parser.add_argument("--analysis-window-lines", type=int, default=4000, help="Analyze only last N log lines; 0 means full log")
    parser.add_argument("--rotate-log-bytes", type=int, default=5000000, help="Rotate workload log when file size exceeds bytes; 0 disables")
    parser.add_argument("--sleep-sec", type=float, default=1.5, help="Pause between cycles")
    parser.add_argument("--inject-errors", action="store_true", help="Inject schema/type errors during workload")
    parser.add_argument("--inject-deadlock-every", type=int, default=4, help="Attempt deadlock every N cycles; 0 disables")
    parser.add_argument("--apply-safe-actions", action="store_true", help="Force apply non-hazardous actions")
    parser.add_argument("--no-dry-run", action="store_true", help="Execute safe SQL actions against DB")
    parser.add_argument("--agent-retries", type=int, default=2, help="Retries for run_agent on transient failures")
    parser.add_argument("--agent-retry-backoff-sec", type=float, default=1.0, help="Backoff seconds between run_agent retries")
    parser.add_argument("--heartbeat-file", default="reports/live/heartbeat.json", help="Heartbeat JSON file path")
    parser.add_argument("--alert-log", default="reports/live/alerts.jsonl", help="JSONL alert log path")
    parser.add_argument("--stop-on-error", action="store_true", help="Stop runner immediately on cycle error")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    config = load_config(args.config, profile=args.profile or None)

    if args.apply_safe_actions:
        config.execution.apply_safe_actions = True
    if args.no_dry_run:
        config.execution.dry_run = False

    if not config.database.enabled or not config.database.dsn:
        raise SystemExit("Database is not enabled or DSN is missing. Set PG_DSN and database.enabled=true.")

    if not config.llm.enabled:
        raise SystemExit("LLM is disabled in config. Set llm.enabled=true for live runner.")

    workload_log = Path(args.workload_log)
    report_dir = Path(args.report_dir)
    report_dir.mkdir(parents=True, exist_ok=True)
    trend_rows: list[dict] = []
    heartbeat_file = Path(args.heartbeat_file)

    conn = psycopg.connect(config.database.dsn)
    conn.autocommit = True
    try:
        _setup_schema(conn)
        _seed_data(conn)
        _ensure_deadlock_rows(conn)

        cycle = 0
        while True:
            cycle += 1
            _write_heartbeat(heartbeat_file, cycle, "running")
            try:
                _rotate_log_if_needed(workload_log, args.rotate_log_bytes)
                _run_workload_cycle(conn, workload_log, args.requests_per_cycle, args.inject_errors)

                if args.inject_deadlock_every > 0 and cycle % args.inject_deadlock_every == 0:
                    _attempt_deadlock(config.database.dsn, workload_log)

                if cycle % args.analysis_every == 0:
                    analysis_log = _build_analysis_window(workload_log, report_dir, args.analysis_window_lines)
                    report = _run_agent_with_retry(
                        str(analysis_log),
                        config,
                        retries=args.agent_retries,
                        backoff_sec=args.agent_retry_backoff_sec,
                    )
                    md_path = report_dir / f"analysis_cycle_{cycle:04d}.md"
                    json_path = report_dir / f"analysis_cycle_{cycle:04d}.json"
                    write_markdown_report(report, md_path)
                    write_json_report(report, json_path)

                    categories = sorted({f.category.value for f in report.findings})
                    trend_rows.append(
                        {
                            "cycle": cycle,
                            "findings": len(report.findings),
                            "actions": len(report.action_plans),
                            "hazardous_blocked": len(report.hazardous_actions_blocked),
                            "categories": categories,
                        }
                    )
                    _write_trend_report(trend_rows, report_dir)
                    print(f"[cycle {cycle}] analysis generated -> {md_path}, {json_path}")

                _write_heartbeat(heartbeat_file, cycle, "ok")
            except Exception as exc:  # pragma: no cover - runtime dependent
                append_jsonl(
                    args.alert_log,
                    {
                        "ts": _ts(),
                        "cycle": cycle,
                        "error": str(exc),
                    },
                )
                _write_heartbeat(heartbeat_file, cycle, "error", str(exc))
                if args.stop_on_error:
                    raise

            if args.cycles > 0 and cycle >= args.cycles:
                break

            time.sleep(args.sleep_sec)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
