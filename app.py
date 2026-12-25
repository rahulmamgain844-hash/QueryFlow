"""QueryFlow - ask a business question in plain English, get checked SQL and an answer.

Run from this folder:

    streamlit run app.py

No API key is needed. If OPENAI_API_KEY is set, a language model writes the
SQL instead of the built-in rule-based planner (see llm.py).
"""

import pandas as pd
import streamlit as st

import engine
import llm as llm_module

st.set_page_config(page_title="QueryFlow", page_icon="🔎", layout="wide")

EXAMPLES = [
    "Revenue by month in 2025",
    "Which city brought in the most revenue?",
    "Top 5 products by revenue",
    "Revenue by product category",
    "Average order value in 2025",
    "Top 5 customers by revenue",
    "How many orders were placed in 2024?",
    "Which sales channel brings in the most revenue?",
]

st.title("QueryFlow")
st.caption(
    "Ask a question about the sales database in plain English. QueryFlow writes the SQL, "
    "checks that it is read-only, runs it and explains the answer."
)

model = llm_module.get_llm()

with st.sidebar:
    st.subheader("Try an example")
    for index, example in enumerate(EXAMPLES):
        if st.button(example, key=f"example-{index}", width="stretch"):
            st.session_state["question"] = example
            st.session_state["run"] = True

    st.divider()
    if model is not None:
        use_llm = st.toggle("Let the language model write the SQL", value=True)
    else:
        use_llm = False
        st.caption("Planner: rule-based. Set OPENAI_API_KEY to let a language model write the SQL.")

    with st.expander("Database schema"):
        st.code(engine.SCHEMA_TEXT or "Run 'python seed_db.py' first.", language="sql")

# A question can also arrive in the URL, e.g. app.py?q=Revenue+by+month+in+2025
query_param = st.query_params.get("q")
if query_param and st.session_state.get("param_used") != query_param:
    st.session_state["question"] = query_param
    st.session_state["run"] = True
    st.session_state["param_used"] = query_param

question = st.text_input(
    "Your question",
    key="question",
    placeholder="e.g. Which city brought in the most revenue in 2025?",
)
clicked = st.button("Run query", type="primary")
should_run = clicked or st.session_state.pop("run", False)

if should_run and question.strip():
    with st.spinner("Planning, writing SQL, checking it, running it..."):
        try:
            st.session_state["result"] = engine.answer(question, llm=model if use_llm else None)
            st.session_state["error"] = None
        except Exception as exc:  # keep the app usable if a query fails
            st.session_state["result"] = None
            st.session_state["error"] = str(exc)

if st.session_state.get("error"):
    st.error(f"That did not work: {st.session_state['error']}")

result = st.session_state.get("result")

if result is None:
    st.info("Pick an example on the left, or type your own question.")
    st.markdown("**Questions the built-in planner understands**")
    st.markdown(
        "- revenue, sales or orders over time (add a year, a city or a category)\n"
        "- revenue by city, category, channel or customer segment\n"
        "- top N products by revenue or units sold\n"
        "- top N customers by revenue\n"
        "- average order value\n"
        "- how many orders or customers"
    )
else:
    st.markdown(f"### {result.explanation}")

    # Show the SQL in full width so long queries are readable.
    st.caption(f"SQL written by: {result.planner}")
    st.code(result.sql, language="sql", wrap_lines=True)

    table = pd.DataFrame(result.rows, columns=result.columns)
    if result.chart == "line":
        st.line_chart(table, x=table.columns[0], y=table.columns[1])
    elif result.chart == "bar":
        st.bar_chart(table, x=table.columns[0], y=table.columns[1])

    left, right = st.columns([3, 1])
    with left:
        # Format money columns for reading; the chart above uses the raw numbers.
        display = table.copy()
        for column in display.columns:
            if pd.api.types.is_float_dtype(display[column]):
                display[column] = display[column].map(lambda v: f"{v:,.2f}")
            elif pd.api.types.is_integer_dtype(display[column]):
                display[column] = display[column].map(lambda v: f"{v:,}")
        st.dataframe(display, width="stretch", hide_index=True)
        st.caption("Amounts are in Indian rupees. Only delivered orders are counted.")
    with right:
        with st.expander("Pipeline steps", expanded=True):
            for title, detail in result.steps:
                st.markdown(f"**{title}**")
                st.caption(str(detail)[:500])
