import streamlit as st
import re
from transformers import AutoTokenizer, pipeline

# Import your custom modules
from database_schema_detail import load_schema_with_examples_cached
from prompts import build_prompt, build_summary_messages
from query_executor import execute_readonly_sql
from sqlite_to_postgresql import (
    convert_sqlite_to_postgresql, fix_complex_date_expressions,
    fix_date_trunc_string_literals, fix_substr_on_date_columns,
    fix_text_date_column_comparisons, fix_extract_type_mismatches,
    remove_to_date_for_date_columns, handle_division_by_zero,
    fix_yyyymm_arithmetic, cleanup_double_casts
)

MODEL_ID = "Snowflake/Arctic-Text2SQL-R1-7B"
SUMMARY_MODEL_ID = "meta-llama/Llama-3.2-3B-Instruct"

# --- Page Config ---
st.set_page_config(page_title="Talk2PG", page_icon="🪄", layout="centered")

# --- Resource Loading ---
@st.cache_resource(show_spinner="Initializing AI Models...")
def load_models():
    sql_pipe = pipeline(task="text2text-generation", model=MODEL_ID, device="cuda:0")
    tokenizer = AutoTokenizer.from_pretrained(SUMMARY_MODEL_ID)
    if tokenizer.pad_token_id is None:
        tokenizer.pad_token_id = tokenizer.eos_token_id
    summary_pipe = pipeline(task="text-generation", model=SUMMARY_MODEL_ID, device="cuda:0", tokenizer=tokenizer)
    return sql_pipe, summary_pipe, tokenizer

@st.cache_resource(show_spinner=False)
def get_schema():
    return load_schema_with_examples_cached(schema="public")

# --- SQL Utility ---
def extract_sql(generated_text: str) -> str:
    sql_block = re.search(r"```sql\s+(.*?)\s+```", generated_text, re.DOTALL | re.IGNORECASE)
    if sql_block: return sql_block.group(1).strip()
    if "SELECT" in generated_text.upper():
        start_index = generated_text.upper().rfind("SELECT")
        return generated_text[start_index:].split(";")[0] + ";"
    return generated_text.strip()

def normalize_sql(sql: str) -> str:
    if not sql: return sql
    # Chain of normalization functions
    funcs = [
        convert_sqlite_to_postgresql, fix_complex_date_expressions,
        fix_date_trunc_string_literals, fix_substr_on_date_columns,
        fix_text_date_column_comparisons, handle_division_by_zero,
        fix_yyyymm_arithmetic, fix_extract_type_mismatches,
        remove_to_date_for_date_columns, cleanup_double_casts
    ]
    for func in funcs:
        sql = func(sql)
    return sql

def main():
    st.title("🪄 Talk2PG")
    st.markdown("Ask a question about your database. Each new question replaces the previous result.")

    # Initialize single-slot session state
    if "result" not in st.session_state:
        st.session_state.result = None

    # Input area
    query = st.chat_input("What would you like to know?")

    if query:
        # Load resources
        sql_pipe, summary_pipe, tokenizer = load_models()
        schema_info = get_schema()

        with st.spinner("Analyzing data..."):
            try:
                # 1. SQL Generation
                raw_res = sql_pipe(build_prompt(query, schema_info), max_new_tokens=512)
                raw_sql = extract_sql(raw_res[0]["generated_text"].split("### Response")[-1])
                sql_pg = normalize_sql(raw_sql)
                
                # 2. Execution
                exec_res = execute_readonly_sql(sql_pg)
                
                if exec_res["success"]:
                    # 3. Summarization
                    sum_msgs = build_summary_messages(query, raw_sql, sql_pg, exec_res["data"][:10])
                    sum_res = summary_pipe(sum_msgs, max_new_tokens=256, do_sample=False)
                    answer = sum_res[0]["generated_text"][-1]["content"]
                    
                    # Store only the latest result (replacing the old one)
                    st.session_state.result = {
                        "question": query,
                        "answer": answer,
                        "sql": sql_pg,
                        "error": None
                    }
                else:
                    st.session_state.result = {
                        "question": query,
                        "answer": "I couldn't retrieve the data due to a database error.",
                        "sql": sql_pg,
                        "error": exec_res["error"]
                    }
            except Exception as e:
                st.error(f"System Error: {e}")

    # Display only the current result
    if st.session_state.result:
        res = st.session_state.result
        
        st.write(f"**Question:** {res['question']}")
        st.divider()
        
        # Immediate AI Answer
        st.markdown("### AI Answer")
        st.info(res['answer'])
        
        if res['error']:
            st.error(f"Execution Error: {res['error']}")

        # Dropdown for SQL
        with st.expander("Show Generated SQL (PostgreSQL)"):
            st.code(res['sql'], language="sql")

if __name__ == "__main__":
    main()