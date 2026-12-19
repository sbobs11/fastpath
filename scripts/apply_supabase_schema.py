#!/usr/bin/env python3
"""Idempotently apply docs/supabase_schema.sql via SQLAlchemy + psycopg."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from urllib.parse import urlsplit

from sqlalchemy import create_engine

from backend.db.session import normalize_database_url

_DEFAULT_SCHEMA_PATH = Path(__file__).resolve().parents[1] / "docs" / "supabase_schema.sql"


def split_sql_statements(sql_text: str) -> list[str]:
    """Strip single-line SQL comments and split a schema file into executable DDL statements."""
    cleaned_lines = [
        line for line in sql_text.splitlines() if not line.lstrip().startswith("--")
    ]
    joined = "\n".join(cleaned_lines)
    return [stmt.strip() for stmt in joined.split(";") if stmt.strip()]


def _redact_db_target(db_url: str) -> str:
    parsed = urlsplit(db_url)
    if parsed.scheme.startswith("sqlite"):
        return f"{parsed.scheme}://{parsed.path or ':memory:'}"
    host = parsed.hostname or "unknown-host"
    port = f":{parsed.port}" if parsed.port else ""
    db_name = parsed.path or ""
    return f"{parsed.scheme}://{host}{port}{db_name}"


def apply_schema(db_url: str, schema_path: Path | None = None) -> int:
    """Execute all idempotent DDL statements from schema_path and return statement count."""
    target_path = schema_path or _DEFAULT_SCHEMA_PATH
    sql_text = target_path.read_text(encoding="utf-8")
    statements = split_sql_statements(sql_text)
    if not statements:
        raise ValueError(f"No SQL statements found in {target_path}.")

    normalized = normalize_database_url(db_url)
    engine = create_engine(normalized, future=True)
    try:
        with engine.begin() as conn:
            for statement in statements:
                conn.exec_driver_sql(statement)
    finally:
        engine.dispose()
    return len(statements)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for applying FastPath's idempotent Supabase PostgreSQL schema."""
    parser = argparse.ArgumentParser(
        description="Apply docs/supabase_schema.sql idempotently to Supabase/PostgreSQL."
    )
    parser.add_argument(
        "--schema",
        type=Path,
        default=_DEFAULT_SCHEMA_PATH,
        help="Path to the SQL schema file (default: docs/supabase_schema.sql).",
    )
    parser.add_argument(
        "--db-url",
        type=str,
        default=None,
        help="Database connection URL (defaults to SUPABASE_DB_URL, then FASTPATH_DB_URL).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Parse and count statements without connecting to the database.",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    schema_path: Path = args.schema
    if not schema_path.exists():
        print(f"Schema file not found: {schema_path}", file=sys.stderr)
        return 1

    statements = split_sql_statements(schema_path.read_text(encoding="utf-8"))
    if args.dry_run:
        print(f"Dry run: parsed {len(statements)} statements from {schema_path.name}.")
        return 0

    raw_url: str = (
        args.db_url
        or os.getenv("SUPABASE_DB_URL")
        or os.getenv("FASTPATH_DB_URL")
        or ""
    ).strip()
    if not raw_url:
        print(
            "Missing database URL: pass --db-url or set SUPABASE_DB_URL / FASTPATH_DB_URL.",
            file=sys.stderr,
        )
        return 1

    count = apply_schema(raw_url, schema_path=schema_path)
    redacted = _redact_db_target(normalize_database_url(raw_url))
    print(f"Applied {count} statements from {schema_path.name} to {redacted}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
