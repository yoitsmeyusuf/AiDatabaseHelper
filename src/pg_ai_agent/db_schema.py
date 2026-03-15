from __future__ import annotations

from dataclasses import dataclass


@dataclass
class TableSchema:
    schema_name: str
    table_name: str
    columns: list[str]


def fetch_schema_snapshot(dsn: str, limit_tables: int = 30) -> list[TableSchema]:
    import psycopg

    query = """
    SELECT table_schema, table_name, column_name
    FROM information_schema.columns
    WHERE table_schema NOT IN ('pg_catalog', 'information_schema')
    ORDER BY table_schema, table_name, ordinal_position
    """

    table_map: dict[tuple[str, str], list[str]] = {}
    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute(query)
            for schema_name, table_name, column_name in cur.fetchall():
                key = (schema_name, table_name)
                table_map.setdefault(key, []).append(column_name)

    out: list[TableSchema] = []
    for (schema_name, table_name), columns in table_map.items():
        out.append(TableSchema(schema_name=schema_name, table_name=table_name, columns=columns))

    return out[:limit_tables]


def find_table_columns(snapshot: list[TableSchema], table_expr: str) -> tuple[str, list[str]] | None:
    target = table_expr.strip().strip('"').lower()
    for table in snapshot:
        full_name = f"{table.schema_name}.{table.table_name}".lower()
        if target == table.table_name.lower() or target == full_name:
            return full_name, table.columns
    return None


def render_schema_for_prompt(snapshot: list[TableSchema], max_tables: int = 10) -> str:
    lines: list[str] = []
    for table in snapshot[:max_tables]:
        cols = ", ".join(table.columns[:12])
        lines.append(f"- {table.schema_name}.{table.table_name}({cols})")
    return "\n".join(lines) if lines else "(no schema snapshot available)"


def has_single_column_index(dsn: str, table_expr: str, column_name: str) -> bool:
    import psycopg

    table = table_expr.strip().strip('"')
    if "." in table:
        schema_name, table_name = table.split(".", 1)
    else:
        schema_name, table_name = "public", table

    query = """
    SELECT 1
    FROM pg_index i
    JOIN pg_class t ON t.oid = i.indrelid
    JOIN pg_namespace ns ON ns.oid = t.relnamespace
    JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = ANY(i.indkey)
    WHERE ns.nspname = %s
      AND t.relname = %s
      AND i.indnatts = 1
      AND a.attname = %s
    LIMIT 1
    """

    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute(query, (schema_name, table_name, column_name))
            return cur.fetchone() is not None
