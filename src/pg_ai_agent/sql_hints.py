from __future__ import annotations

import re

FROM_RE = re.compile(r"\bfrom\s+([\w.\"]+)", re.IGNORECASE)
WHERE_EQ_RE = re.compile(r"\bwhere\s+([\w.\"]+)\s*=", re.IGNORECASE)
CREATE_INDEX_RE = re.compile(r"\bon\s+([\w.\"]+)\s*\(\s*([\w\"]+)\s*\)", re.IGNORECASE)


def extract_table_and_filter_column(sql: str) -> tuple[str | None, str | None]:
    table_match = FROM_RE.search(sql)
    where_match = WHERE_EQ_RE.search(sql)

    table_name = table_match.group(1) if table_match else None
    column_name = None
    if where_match:
        col_expr = where_match.group(1)
        # Keep the right-most token in `alias.column` expressions.
        column_name = col_expr.split(".")[-1].strip('"')

    return table_name, column_name


def extract_index_target(sql: str) -> tuple[str | None, str | None]:
    match = CREATE_INDEX_RE.search(sql)
    if not match:
        return None, None

    table_name = match.group(1)
    column_name = match.group(2).strip('"')
    return table_name, column_name
