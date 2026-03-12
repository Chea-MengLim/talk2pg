from __future__ import annotations

from typing import Any, Dict, List, Optional
import re

from sqlalchemy import create_engine, text

from database_schema_detail import get_database_url_from_env


def _is_read_only_query(sql_query: str) -> tuple[bool, Optional[str]]:
    """
    Validate that SQL query is read-only (SELECT / WITH only).
    Returns (is_valid, error_message_if_any).
    """
    # Remove comments
    query_no_single_comments = re.sub(r"--.*$", "", sql_query, flags=re.MULTILINE)
    query_no_comments = re.sub(r"/\*.*?\*/", "", query_no_single_comments, flags=re.DOTALL)
    query_normalized = query_no_comments.strip()
    query_upper = query_normalized.upper()

    # Block obviously dangerous keywords
    dangerous_keywords = [
        r"\bINSERT\b",
        r"\bUPDATE\b",
        r"\bDELETE\b",
        r"\bDROP\b",
        r"\bTRUNCATE\b",
        r"\bALTER\b",
        r"\bCREATE\b",
        r"\bREPLACE\b",
        r"\bMERGE\b",
        r"\bGRANT\b",
        r"\bREVOKE\b",
        r"\bEXEC\b",
        r"\bEXECUTE\b",
        r"\bCALL\b",
    ]

    for pattern in dangerous_keywords:
        if re.search(pattern, query_upper):
            keyword = pattern.replace(r"\b", "").replace("\\", "")
            return False, (
                f"Query contains forbidden operation: {keyword}. "
                "Only read-only SELECT/WITH queries are allowed."
            )

    # Require SELECT or WITH at the start
    if not (query_upper.startswith("SELECT") or query_upper.startswith("WITH")):
        return False, "Only SELECT queries (starting with SELECT or WITH) are supported."

    # Forbid multiple statements separated by semicolons
    statements = [s.strip() for s in query_normalized.split(";") if s.strip()]
    if len(statements) > 1:
        return False, "Multiple SQL statements are not allowed. Only a single SELECT query is supported."

    return True, None


def execute_readonly_sql(sql_query: str) -> Dict[str, Any]:
    """
    Execute a validated read-only SQL query against PostgreSQL.

    Returns a dict with:
    - success: bool
    - error: optional error message
    - sql_query: the SQL string
    - data: list of row dicts
    - row_count: int
    """
    from sqlalchemy.exc import SQLAlchemyError

    # Security validation first
    is_valid, error = _is_read_only_query(sql_query)
    if not is_valid:
        return {
            "success": False,
            "error": error,
            "sql_query": sql_query,
            "data": [],
            "row_count": 0,
        }

    try:
        db_url = get_database_url_from_env()
        engine = create_engine(db_url)

        with engine.connect() as conn:
            result = conn.execute(text(sql_query))
            columns = list(result.keys())
            rows = result.fetchall()
            data: List[Dict[str, Any]] = [dict(zip(columns, row)) for row in rows]

        return {
            "success": True,
            "error": None,
            "sql_query": sql_query,
            "data": data,
            "row_count": len(data),
        }
    except SQLAlchemyError as e:
        return {
            "success": False,
            "error": str(e),
            "sql_query": sql_query,
            "data": [],
            "row_count": 0,
        }

