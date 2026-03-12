"""Prompt templates and builders for SQL generation and result summarization."""

import json


def build_prompt(question, schema_info):
    """
    Strict prompt to encourage the model to return SQL wrapped in triple backticks.
    """
    return f"""### Task
Generate a single, complete PostgreSQL SELECT query to answer the following question.

Hard requirements:
- Use ONLY the tables and columns that appear in the schema below.
- Always include a FROM clause (and JOINs if needed).
- Return exactly ONE SQL statement, ending with a semicolon.
- Wrap the entire query in triple backticks as shown below.
- Do NOT include any explanation, comments, or natural language.

### Database Schema
{schema_info}

### Question
{question}

### Response
```sql
"""


# Used by the (optional) model-service style prompt builder.
# --- Summary (Llama 3.2 Instruct) ---

SUMMARY_SYSTEM = """You are a helpful, friendly assistant. You answer the user's question directly and naturally.

You will receive the user's question and some data. Use only that data to form your answer. Do not invent or assume data that is not provided.

Answer in clear, friendly, and detailed natural language. Give a direct, conversational response as if you simply know the answer.

Do NOT use any of these or similar phrases:
- "Based on the execution results", "Based on the data", "Based on the following"
- "According to the query", "From the results", "The execution shows"
- "Here is what the database returned", "The information shows"
- Any mention of SQL, queries, execution, or where the data came from

If the data is empty or does not contain what's needed, say so in a natural way (e.g. "There isn't any data for that right now" or "I don't have that information at the moment"). Do not repeat yourself."""

SUMMARY_USER_TEMPLATE = """### User Question
{question}

### Generated SQL (original)
{original_sql}

### Normalized SQL (PostgreSQL)
{normalized_sql}

### Execution Result (JSON)
{rows_json}"""


def build_summary_messages(
    question: str,
    original_sql: str,
    normalized_sql: str,
    rows,
    max_rows: int = 20,
):
    """Build chat messages for Llama 3.2 Instruct (role-based)."""
    if not rows:
        rows_json = "[]"
    else:
        rows_json = json.dumps(rows[:max_rows], indent=2, default=str)

    user_content = SUMMARY_USER_TEMPLATE.format(
        question=question,
        original_sql=original_sql,
        normalized_sql=normalized_sql,
        rows_json=rows_json,
    )
    return [
        {"role": "system", "content": SUMMARY_SYSTEM},
        {"role": "user", "content": user_content},
    ]

