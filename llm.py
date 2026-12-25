"""Optional language-model step.

The app works without this file being used at all: with no API key, engine.py
answers questions from its own rule-based templates. When OPENAI_API_KEY is
set, the same pipeline asks a model to write the SQL instead, then reuses the
engine's validator, read-only connection and chart logic.

LangChain is used only for the prompt -> model -> text wiring, so the model can
be swapped (OpenAI, Azure, a local model) without touching the engine.
"""

import os

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate

SQL_PROMPT = ChatPromptTemplate.from_messages([
    (
        "system",
        "You are a data analyst writing SQLite SQL.\n"
        "Rules:\n"
        "- Return exactly one SELECT statement and nothing else. No markdown fences, no comments.\n"
        "- Use only the tables and columns in the schema you are given.\n"
        "- Count only delivered orders: filter with o.status = 'Delivered'.\n"
        "- Revenue for a line is oi.quantity * oi.unit_price * (1 - oi.discount).\n"
        "- Round money to 2 decimals and alias every column you select.",
    ),
    ("human", "Schema:\n{schema}\n\nQuestion: {question}\n\nSQL:"),
])

EXPLAIN_PROMPT = ChatPromptTemplate.from_messages([
    (
        "system",
        "You explain a SQL result to a business reader in one or two short sentences. "
        "Use only numbers that appear in the result. Do not invent figures or causes.",
    ),
    (
        "human",
        "Question: {question}\nSQL: {sql}\nColumns: {columns}\nFirst rows: {rows}\n\nExplanation:",
    ),
])


def get_llm():
    """Return a chat model when an API key is configured, otherwise None."""
    if not os.environ.get("OPENAI_API_KEY"):
        return None
    from langchain_openai import ChatOpenAI

    return ChatOpenAI(
        model=os.environ.get("QUERYFLOW_MODEL", "gpt-4o-mini"),
        temperature=0,
    )


def build_sql_chain(llm):
    """Prompt -> model -> plain text. Split out so tests can pass a fake model."""
    return SQL_PROMPT | llm | StrOutputParser()


def llm_sql(question, schema, llm):
    return build_sql_chain(llm).invoke({"schema": schema, "question": question})


def explain_result(question, sql, columns, rows, llm):
    chain = EXPLAIN_PROMPT | llm | StrOutputParser()
    return chain.invoke({
        "question": question,
        "sql": sql,
        "columns": ", ".join(columns),
        "rows": rows[:5],
    })
