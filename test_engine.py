"""Self-checks for the QueryFlow pipeline.

Run from this folder:

    python test_engine.py

No test framework needed. Each check prints "ok" as it passes and raises an
AssertionError if something breaks.
"""

from langchain_core.language_models.fake_chat_models import FakeListChatModel

import engine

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


def test_examples_answer():
    for question in EXAMPLES:
        result = engine.answer(question)
        assert result is not None, f"no plan for: {question}"
        assert result.rows, f"no rows for: {question}"
        assert result.sql.lower().startswith("select"), question
    print(f"ok: {len(EXAMPLES)} example questions answered")


def test_writes_are_blocked():
    bad_queries = [
        "DROP TABLE orders",
        "SELECT * FROM orders; DELETE FROM orders",
        "SELECT * FROM sqlite_master",
        "UPDATE orders SET status = 'x'",
        "SELECT * FROM customers UNION SELECT 1 FROM pragma_table_info('x')",
    ]
    for query in bad_queries:
        try:
            engine.validate(query)
        except ValueError:
            continue
        raise AssertionError(f"this should have been rejected: {query}")
    print(f"ok: {len(bad_queries)} unsafe queries rejected")


def test_unknown_question_returns_nothing():
    assert engine.answer("what will the weather be in Delhi tomorrow?") is None
    assert engine.answer("") is None
    print("ok: out-of-scope questions return None instead of a wrong answer")


def test_filters_show_up_in_sql():
    result = engine.answer("Revenue by category in Pune")
    assert "p.category" in result.sql and "c.city = 'Pune'" in result.sql
    assert "in Pune" in result.explanation
    print("ok: city and category filters reach both the SQL and the explanation")


def test_llm_path():
    # A fake model stands in for OpenAI: first reply is SQL, second is the explanation.
    fake = FakeListChatModel(responses=[
        "SELECT COUNT(DISTINCT o.order_id) AS orders FROM orders o WHERE o.status = 'Delivered'",
        "There are 2,553 delivered orders in the sample database.",
    ])
    result = engine.answer("how many orders are there?", llm=fake)
    assert result is not None
    assert result.planner == "llm"
    assert result.rows[0][0] > 0
    assert result.explanation.startswith("There are")
    print("ok: LLM path runs through the same validation and execution")


def test_llm_output_is_still_validated():
    fake = FakeListChatModel(responses=["DELETE FROM orders", "done"])
    try:
        engine.answer("delete everything", llm=fake)
    except ValueError:
        print("ok: unsafe SQL from a model is blocked before it runs")
        return
    raise AssertionError("model SQL should have been rejected")


if __name__ == "__main__":
    test_examples_answer()
    test_writes_are_blocked()
    test_unknown_question_returns_nothing()
    test_filters_show_up_in_sql()
    test_llm_path()
    test_llm_output_is_still_validated()
    print("\nall checks passed")
