from __future__ import annotations

import re
from pathlib import Path

from pg_ai_agent.models import LogEvent

DURATION_RE = re.compile(r"duration:\s+(?P<duration>[\d.]+)\s+ms")
STATEMENT_RE = re.compile(r"statement:\s+(?P<sql>.+)$")
DEADLOCK_RE = re.compile(r"deadlock detected", re.IGNORECASE)
ERROR_RE = re.compile(r"ERROR:\s+(?P<error>.+)$")


def parse_log_file(log_file: str | Path) -> list[LogEvent]:
    events: list[LogEvent] = []
    for raw in Path(log_file).read_text(encoding="utf-8", errors="ignore").splitlines():
        raw = raw.strip()
        if not raw:
            continue

        duration_match = DURATION_RE.search(raw)
        stmt_match = STATEMENT_RE.search(raw)
        err_match = ERROR_RE.search(raw)

        message = raw
        if err_match:
            message = err_match.group("error")
            if DEADLOCK_RE.search(message):
                message = "deadlock detected"

        events.append(
            LogEvent(
                raw_line=raw,
                message=message,
                duration_ms=float(duration_match.group("duration")) if duration_match else None,
                sql_text=stmt_match.group("sql") if stmt_match else None,
            )
        )

    return events
