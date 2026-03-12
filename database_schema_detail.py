from __future__ import annotations

import os
import time

from dotenv import load_dotenv
from sqlalchemy import create_engine, inspect, text


def get_database_url_from_env() -> str:
    """
    Reads connection info from .env / environment.
    Supports either DATABASE_URL or DB_* parts.
    """
    load_dotenv()

    db_url = os.getenv("DATABASE_URL")
    if db_url:
        return db_url

    db_user = os.getenv("DB_USER", "postgres")
    db_password = os.getenv("DB_PASSWORD", "")
    db_host = os.getenv("DB_HOST", "localhost")
    db_port = os.getenv("DB_PORT", "5432")
    db_name = os.getenv("DB_NAME")
    if not db_name:
        raise ValueError("Missing DB_NAME (or set DATABASE_URL) in environment/.env")

    return f"postgresql+psycopg://{db_user}:{db_password}@{db_host}:{db_port}/{db_name}"


def load_schema_info(schema: str = "public") -> str:
    """
    Fast schema representation: tables + columns only (no example rows).
    Format matches: public.table(col type, ...)
    """
    db_url = get_database_url_from_env()
    engine = create_engine(db_url)
    insp = inspect(engine)

    tables = insp.get_table_names(schema=schema)
    schema_lines: list[str] = []
    for t in tables:
        cols = insp.get_columns(t, schema=schema)
        col_defs = ", ".join(f"{c['name']} {c['type']}" for c in cols)
        schema_lines.append(f"{schema}.{t}({col_defs})")
    return "\n".join(schema_lines)


def get_schema_with_examples(schema: str = "public") -> str:
    """
    Slower, richer schema: includes 1 example row per table.
    """
    db_url = get_database_url_from_env()
    engine = create_engine(db_url)
    insp = inspect(engine)

    output_lines: list[str] = []
    with engine.connect() as connection:
        tables = insp.get_table_names(schema=schema)
        for table_name in tables:
            cols = insp.get_columns(table_name, schema=schema)
            col_defs = ", ".join([f"{c['name']} ({c['type']})" for c in cols])

            try:
                result = connection.execute(text(f"SELECT * FROM {schema}.{table_name} LIMIT 1"))
                row = result.fetchone()
                example_row = f"Example Row: {list(row._mapping.values())}" if row else "Example Row: [Empty Table]"
            except Exception as e:
                example_row = f"Example Row: [Could not fetch - {str(e)}]"

            table_info = f"Table: {schema}.{table_name}\nColumns: {col_defs}\n{example_row}\n"
            output_lines.append(table_info)

    return "\n---\n".join(output_lines)


def load_schema_info_cached(
    *,
    schema: str = "public",
    cache_path: str | None = None,
    ttl_seconds: int = 24 * 60 * 60,
    force_refresh: bool = False,
) -> str:
    """
    Persistent cache on disk to avoid reconnecting/introspecting every run.
    - Default cache file: .schema_cache_<schema>.txt in current working directory.
    - Refresh if missing/expired or force_refresh=True.
    """
    if cache_path is None:
        cache_path = f".schema_cache_{schema}.txt"

    if not force_refresh and os.path.exists(cache_path):
        age = time.time() - os.path.getmtime(cache_path)
        if age <= ttl_seconds:
            with open(cache_path, "r", encoding="utf-8") as f:
                cached = f.read().strip()
            if cached:
                return cached

    schema_info = load_schema_info(schema=schema)
    with open(cache_path, "w", encoding="utf-8") as f:
        f.write(schema_info)
    return schema_info


def load_schema_with_examples_cached(
    *,
    schema: str = "public",
    cache_path: str | None = None,
    ttl_seconds: int = 24 * 60 * 60,
    force_refresh: bool = False,
) -> str:
    """
    Persistent cache for the richer schema that includes 1 example row per table.
    Slower only on first build / refresh; subsequent runs load from disk.
    """
    if cache_path is None:
        cache_path = f".schema_cache_{schema}_with_examples.txt"

    if not force_refresh and os.path.exists(cache_path):
        age = time.time() - os.path.getmtime(cache_path)
        if age <= ttl_seconds:
            with open(cache_path, "r", encoding="utf-8") as f:
                cached = f.read().strip()
            if cached:
                return cached

    schema_info = get_schema_with_examples(schema=schema)
    with open(cache_path, "w", encoding="utf-8") as f:
        f.write(schema_info)
    return schema_info


if __name__ == "__main__":
    # Prints a fast cached schema by default when run directly.
    print(load_schema_info_cached(schema=os.getenv("DB_SCHEMA", "public")))