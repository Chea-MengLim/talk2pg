from transformers import AutoTokenizer, pipeline
from database_schema_detail import load_schema_with_examples_cached
from prompts import build_prompt, build_summary_messages
from query_executor import execute_readonly_sql
import re
from sqlite_to_postgresql import (
    convert_sqlite_to_postgresql,
    fix_complex_date_expressions,
    fix_date_trunc_string_literals,
    fix_substr_on_date_columns,
    fix_text_date_column_comparisons,
    fix_extract_type_mismatches,
    remove_to_date_for_date_columns,
    handle_division_by_zero,
    fix_yyyymm_arithmetic,
    cleanup_double_casts,
)

MODEL_ID = "Snowflake/Arctic-Text2SQL-R1-7B"

# Replace this with your local / cached Hugging Face model ID
# that you want to use for summarizing SQL execution results.
SUMMARY_MODEL_ID = "meta-llama/Llama-3.2-3B-Instruct"


def extract_sql(generated_text: str) -> str:
    """
    Extracts the SQL query from the model's output.
    Prioritizes markdown blocks and handles reasoning/explanation text.
    """
    # 1. Look for ```sql [query] ``` blocks (most reliable)
    sql_block = re.search(r"```sql\s+(.*?)\s+```", generated_text, re.DOTALL | re.IGNORECASE)
    if sql_block:
        return sql_block.group(1).strip()
    
    # 2. Look for any generic ``` [query] ``` block
    generic_block = re.search(r"```\s+(.*?)\s+```", generated_text, re.DOTALL)
    if generic_block:
        return generic_block.group(1).strip()
    
    # 3. Fallback: If no blocks, find the LAST occurrence of SELECT 
    # (Reasoning models often explain first, then give SQL at the very end)
    if "SELECT" in generated_text.upper():
        # Find where the actual query likely starts
        start_index = generated_text.upper().rfind("SELECT")
        potential_sql = generated_text[start_index:].strip()
        # Cut off any text after a semicolon if the model kept talking
        if ";" in potential_sql:
            potential_sql = potential_sql.split(";")[0] + ";"
        return potential_sql

    return generated_text.strip()


def normalize_sql_for_postgres(sql: str) -> str:
    """
    Apply manual SQLite -> PostgreSQL normalization and safety fixes
    using the helpers in sqlite_to_postgresql.py.
    """
    if not sql:
        return sql

    normalized = sql
    normalized = convert_sqlite_to_postgresql(normalized)
    normalized = fix_complex_date_expressions(normalized)
    normalized = fix_date_trunc_string_literals(normalized)
    normalized = fix_substr_on_date_columns(normalized)
    normalized = fix_text_date_column_comparisons(normalized)
    normalized = handle_division_by_zero(normalized)
    normalized = fix_yyyymm_arithmetic(normalized)
    normalized = fix_extract_type_mismatches(normalized)
    normalized = remove_to_date_for_date_columns(normalized)
    normalized = cleanup_double_casts(normalized)

    return normalized


def main():
    print("Loading database schema...")
    schema_info = load_schema_with_examples_cached(schema="public")
    
    print(f"Loading SQL model: {MODEL_ID}...")
    pipe = pipeline(
        task="text2text-generation",
        model=MODEL_ID,
        device="cuda:0",
    )

    print(f"Loading summary model: {SUMMARY_MODEL_ID}...")
    summary_tokenizer = AutoTokenizer.from_pretrained(SUMMARY_MODEL_ID)
    if summary_tokenizer.pad_token_id is None:
        summary_tokenizer.pad_token_id = summary_tokenizer.eos_token_id
    
    summary_pipe = pipeline(
        task="text-generation",
        model=SUMMARY_MODEL_ID,
        device="cuda:0",
        tokenizer=summary_tokenizer,
    )

    while True:
        question = input("Question (or 'q'): ").strip()
        if question.lower() == 'q': break
        if not question: continue

        # 1. Build and Run Prompt
        prompt = build_prompt(question, schema_info)
        result = pipe(
            prompt,
            max_new_tokens=512,
            do_sample=False, 
            pad_token_id=pipe.tokenizer.eos_token_id,
        )

        # 2. Extract and Clean
        raw_output = result[0]["generated_text"]
        
        # NOTE: Some pipelines return the full prompt + the answer. 
        # We only want the part AFTER the prompt.
        if "### Response" in raw_output:
            raw_output = raw_output.split("### Response")[-1]

        sql = extract_sql(raw_output)
        sql_pg = normalize_sql_for_postgres(sql)

        print(f"\n[Generated SQL]\n{sql_pg}\n")

        # 3. Execute
        exec_result = execute_readonly_sql(sql_pg)
        if not exec_result["success"]:
            print(f"!! Execution Failed: {exec_result['error']}")
            print(f"DEBUG: Model's raw attempt was: {raw_output[:150]}...")
            continue

        # 4. Summarize Results
        rows = exec_result["data"]
        print(f"Rows returned: {len(rows)}")
        
        summary_messages = build_summary_messages(
            question=question,
            original_sql=sql,
            normalized_sql=sql_pg,
            rows=rows[:10], # Limit rows to avoid context overflow
        )

        summary_result = summary_pipe(
            summary_messages,
            max_new_tokens=256,
            do_sample=False,
            repetition_penalty=1.2,
            pad_token_id=summary_tokenizer.pad_token_id,
        )

        # Handle message extraction based on Llama 3.2 format
        answer_text = summary_result[0]["generated_text"][-1]["content"]
        
        print(f"\nAI Answer:\n{answer_text}\n" + "-"*30)


if __name__ == "__main__":
    main()
