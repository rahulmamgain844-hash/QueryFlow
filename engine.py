"""QueryFlow engine: plain-English question -> checked SQL -> result -> explanation.

The pipeline has five small stages, each its own function, so it is easy to
follow (and to explain in an interview):

    1. plan()      work out what the question is asking for (rule-based, no API key)
    2. build SQL   one SELECT statement built from a fixed set of templates
    3. validate()  refuse anything that is not a single read-only SELECT
    4. run()       execute it on a read-only SQLite connection
    5. explain()   describe in words what the query did

If an OpenAI API key is set, llm.py can replace stage 1-2 with a language
model. The generated SQL still goes through the same validation and the same
read-only connection, so the model cannot touch the data.
"""

import os
import re
import sqlite3
from dataclasses import dataclass, field

HERE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(HERE, "data", "sales.db")

# Only these tables may appear in a query.
ALLOWED_TABLES = {"customers", "products", "orders", "order_items"}

# Words that would change or read data outside a plain SELECT.
FORBIDDEN_KEYWORDS = (
    "insert", "update", "delete", "drop", "alter", "create", "attach",
    "detach", "pragma", "replace", "vacuum", "reindex", "trigger",
)

REVENUE = "SUM(oi.quantity * oi.unit_price * (1 - oi.discount))"

# Every query starts from the same joined, delivered-orders-only base.
BASE_FROM = """
FROM order_items oi
JOIN orders o    ON o.order_id = oi.order_id
JOIN products p  ON p.product_id = oi.product_id
JOIN customers c ON c.customer_id = o.customer_id
WHERE o.status = 'Delivered'"""

CITIES = ["Delhi", "Mumbai", "Bengaluru", "Hyderabad", "Pune", "Chennai", "Kolkata"]
CATEGORIES = ["Electronics", "Furniture", "Office Supplies", "Apparel", "Kitchen"]

CITY_ALIASES = {
    "delhi": "Delhi", "new delhi": "Delhi", "ncr": "Delhi",
    "mumbai": "Mumbai", "bombay": "Mumbai",
    "bengaluru": "Bengaluru", "bangalore": "Bengaluru",
    "hyderabad": "Hyderabad", "pune": "Pune",
    "chennai": "Chennai", "kolkata": "Kolkata", "calcutta": "Kolkata",
}


@dataclass
class Plan:
    """What the question asks for, plus the SQL that answers it."""

    question: str
    sql: str
    explanation: str
    chart: str = "bar"  # "bar", "line", "none" or "auto"


@dataclass
class Result:
    question: str
    sql: str
    explanation: str
    columns: list
    rows: list
    chart: str
    planner: str  # "rules" or "llm"
    steps: list = field(default_factory=list)


# --------------------------------------------------------------------------
# Schema text, used by the app and by the LLM prompt
# --------------------------------------------------------------------------
def schema_text():
    if not os.path.exists(DB_PATH):
        return ""
    conn = sqlite3.connect(DB_PATH)
    try:
        rows = conn.execute(
            "SELECT sql FROM sqlite_master "
            "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
    finally:
        conn.close()
    return "\n\n".join(r[0] for r in rows if r[0])


SCHEMA_TEXT = schema_text()


# --------------------------------------------------------------------------
# Stage 1 + 2: rule-based planner
# --------------------------------------------------------------------------
def _filters(question):
    """Pull year / city / category out of the question.

    Returns (sql conditions, human-readable labels) so the explanation and the
    query never drift apart.
    """
    conditions, labels = [], []
    year = re.search(r"\b(202[3-6])\b", question)
    if year:
        conditions.append(f"strftime('%Y', o.order_date) = '{year.group(1)}'")
        labels.append(f"in {year.group(1)}")

    for alias, city in CITY_ALIASES.items():
        if re.search(rf"\b{re.escape(alias)}\b", question):
            conditions.append(f"c.city = '{city}'")
            labels.append(f"in {city}")
            break

    for category in CATEGORIES:
        if category.lower() in question or category.lower().rstrip("s") in question:
            conditions.append(f"p.category = '{category}'")
            labels.append(f"for {category}")
            break
    return conditions, labels


def _limit(question, default=5):
    match = re.search(r"top\s+(\d+)", question)
    if match:
        return max(1, min(int(match.group(1)), 50))
    return default


def _label_suffix(labels):
    return (" " + " ".join(labels)) if labels else ""


def rule_based_plan(question):
    """Map a question to one of the supported query shapes.

    Returns a Plan, or None when the question does not match anything the
    templates cover. None is honest: the app then says it could not map the
    question instead of returning a wrong answer.
    """
    q = question.lower().strip()
    conditions, labels = _filters(q)
    where_sql = "".join(f"\n  AND {c}" for c in conditions)
    suffix = _label_suffix(labels)
    limit = _limit(q)

    monthly = any(w in q for w in ("month", "trend", "over time", "per month", "yearly"))
    wants_revenue = any(w in q for w in ("revenue", "sales", "turnover", "earn", "money"))
    wants_orders = "order" in q
    wants_units = any(w in q for w in ("unit", "quantity", "volume"))
    wants_products = "product" in q
    wants_customers = "customer" in q
    wants_city = "cit" in q  # city / cities
    wants_category = "categor" in q
    wants_channel = "channel" in q
    wants_segment = "segment" in q
    wants_top = any(w in q for w in ("top", "best", "highest", "most", "biggest"))

    # 1. Trend over time.
    if monthly and wants_orders and not wants_revenue:
        sql = (
            "SELECT strftime('%Y-%m', o.order_date) AS month,\n"
            "       COUNT(DISTINCT o.order_id) AS orders" + BASE_FROM + where_sql +
            "\nGROUP BY month\nORDER BY month"
        )
        return Plan(question, sql, f"Number of delivered orders per month{suffix}.", "line")

    if monthly:
        sql = (
            "SELECT strftime('%Y-%m', o.order_date) AS month,\n"
            f"       ROUND({REVENUE}, 2) AS revenue" + BASE_FROM + where_sql +
            "\nGROUP BY month\nORDER BY month"
        )
        return Plan(question, sql, f"Revenue from delivered orders per month{suffix}.", "line")

    # 2. Revenue by city.
    if wants_city:
        sql = (
            "SELECT c.city AS city,\n"
            f"       ROUND({REVENUE}, 2) AS revenue" + BASE_FROM + where_sql +
            "\nGROUP BY c.city\nORDER BY revenue DESC"
        )
        return Plan(question, sql, f"Revenue by customer city{suffix}.", "bar")

    # 3. Revenue by product category.
    if wants_category:
        sql = (
            "SELECT p.category AS category,\n"
            f"       ROUND({REVENUE}, 2) AS revenue" + BASE_FROM + where_sql +
            "\nGROUP BY p.category\nORDER BY revenue DESC"
        )
        return Plan(question, sql, f"Revenue by product category{suffix}.", "bar")

    # 4. Top products.
    if wants_products and (wants_top or wants_revenue or wants_units):
        if wants_units and not wants_revenue:
            sql = (
                "SELECT p.name AS product,\n"
                "       SUM(oi.quantity) AS units_sold" + BASE_FROM + where_sql +
                f"\nGROUP BY p.name\nORDER BY units_sold DESC\nLIMIT {limit}"
            )
            return Plan(question, sql, f"Top {limit} products by units sold{suffix}.", "bar")
        sql = (
            "SELECT p.name AS product,\n"
            f"       ROUND({REVENUE}, 2) AS revenue" + BASE_FROM + where_sql +
            f"\nGROUP BY p.name\nORDER BY revenue DESC\nLIMIT {limit}"
        )
        return Plan(question, sql, f"Top {limit} products by revenue{suffix}.", "bar")

    # 5. Top customers.
    if wants_customers and wants_top:
        sql = (
            "SELECT c.name AS customer,\n"
            "       c.city AS city,\n"
            f"       ROUND({REVENUE}, 2) AS revenue" + BASE_FROM + where_sql +
            f"\nGROUP BY c.customer_id, c.name, c.city\nORDER BY revenue DESC\nLIMIT {limit}"
        )
        return Plan(question, sql, f"Top {limit} customers by revenue{suffix}.", "bar")

    # 6. Revenue by sales channel.
    if wants_channel:
        sql = (
            "SELECT o.channel AS channel,\n"
            f"       ROUND({REVENUE}, 2) AS revenue" + BASE_FROM + where_sql +
            "\nGROUP BY o.channel\nORDER BY revenue DESC"
        )
        return Plan(question, sql, f"Revenue by sales channel{suffix}.", "bar")

    # 7. Revenue by customer segment.
    if wants_segment:
        sql = (
            "SELECT c.segment AS segment,\n"
            f"       ROUND({REVENUE}, 2) AS revenue" + BASE_FROM + where_sql +
            "\nGROUP BY c.segment\nORDER BY revenue DESC"
        )
        return Plan(question, sql, f"Revenue by customer segment{suffix}.", "bar")

    # 8. Average order value.
    if "average order" in q or "aov" in q or "order value" in q:
        sql = (
            f"SELECT ROUND({REVENUE} / COUNT(DISTINCT o.order_id), 2) AS average_order_value"
            + BASE_FROM + where_sql
        )
        return Plan(question, sql, f"Average revenue per delivered order{suffix}.", "none")

    # 9. How many orders.
    if wants_orders and ("how many" in q or "count" in q or "number of" in q):
        sql = "SELECT COUNT(DISTINCT o.order_id) AS orders" + BASE_FROM + where_sql
        return Plan(question, sql, f"Number of delivered orders{suffix}.", "none")

    # 10. How many customers.
    if wants_customers and ("how many" in q or "count" in q or "number of" in q):
        sql = "SELECT COUNT(*) AS customers\nFROM customers"
        return Plan(question, sql, "Total number of customers on file.", "none")

    # 11. Total revenue.
    if wants_revenue:
        sql = f"SELECT ROUND({REVENUE}, 2) AS revenue" + BASE_FROM + where_sql
        return Plan(question, sql, f"Total revenue from delivered orders{suffix}.", "none")

    return None


# --------------------------------------------------------------------------
# Stage 3: validation
# --------------------------------------------------------------------------
def validate(sql):
    """Return the SQL if it is one safe read-only SELECT, otherwise raise.

    Checks: a single statement, starts with SELECT/WITH, no data-changing
    keywords, and every table it reads is on the allowlist.
    """
    cleaned = (sql or "").strip().rstrip(";").strip()
    if not cleaned:
        raise ValueError("the query is empty")
    if ";" in cleaned:
        raise ValueError("only one SQL statement is allowed")
    lowered = cleaned.lower()
    if not (lowered.startswith("select") or lowered.startswith("with")):
        raise ValueError("only SELECT queries are allowed")
    for word in FORBIDDEN_KEYWORDS:
        if re.search(rf"\b{word}\b", lowered):
            raise ValueError(f"the query contains a blocked keyword: {word}")
    tables = set(re.findall(r"\b(?:from|join)\s+([a-z_][a-z0-9_]*)", lowered))
    unknown = tables - ALLOWED_TABLES
    if unknown:
        raise ValueError(f"the query reads a table that is not allowed: {', '.join(sorted(unknown))}")
    return cleaned


# --------------------------------------------------------------------------
# Stage 4: execution
# --------------------------------------------------------------------------
def run(sql, max_rows=500):
    """Run the query on a read-only connection and return (columns, rows)."""
    if not os.path.exists(DB_PATH):
        raise FileNotFoundError(f"database not found at {DB_PATH}; run 'python seed_db.py' first")
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    try:
        cursor = conn.execute(sql)
        columns = [d[0] for d in cursor.description]
        rows = cursor.fetchmany(max_rows)
    finally:
        conn.close()
    return columns, rows


# --------------------------------------------------------------------------
# Stage 5: chart + explanation
# --------------------------------------------------------------------------
def _guess_chart(columns, rows):
    """Pick a chart that fits the shape of the result."""
    if len(columns) < 2 or len(rows) < 2:
        return "none"
    first = str(columns[0]).lower()
    if "month" in first or "date" in first or "year" in first:
        return "line"
    if isinstance(rows[0][1], (int, float)):
        return "bar"
    return "none"


def answer(question, llm=None):
    """Full pipeline. Returns a Result, or None when the question is not understood."""
    question = (question or "").strip()
    if not question:
        return None

    steps = []
    if llm is not None:
        from llm import explain_result, llm_sql  # local import keeps the engine dependency-free

        raw_sql = llm_sql(question, SCHEMA_TEXT, llm)
        plan = Plan(question, raw_sql, "", "auto")
        planner = "llm"
        steps.append(("1. Language model wrote the SQL", raw_sql.strip()))
    else:
        plan = rule_based_plan(question)
        if plan is None:
            return None
        planner = "rules"
        steps.append(("1. Matched the question to a query template", plan.explanation))

    sql = validate(plan.sql)
    steps.append(("2. Passed the safety check", "single read-only SELECT on known tables"))

    columns, rows = run(sql)
    steps.append(("3. Ran on a read-only connection", f"{len(rows)} rows returned"))

    if planner == "llm":
        try:
            explanation = explain_result(question, sql, columns, rows, llm)
        except Exception:
            explanation = f"The query returned {len(rows)} rows."
    else:
        explanation = plan.explanation
    steps.append(("4. Explained the result", explanation))

    chart = plan.chart if plan.chart != "auto" else _guess_chart(columns, rows)
    return Result(question, sql, explanation, columns, rows, chart, planner, steps)
