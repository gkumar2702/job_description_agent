"""Running the code of practice answers. SQL is really run, Python only where the sandbox exists."""

from __future__ import annotations

import os

import pytest

from jd_agent import code_check
from jd_agent.practice import grade
from jd_agent.sql_notes import notes
from jd_agent.try_code import is_explanation, try_code

from .conftest import FakeLLM

needs_sandbox = pytest.mark.skipif(not os.access(code_check.SANDBOX, os.X_OK), reason="needs the macOS sandbox")


@pytest.fixture
def two(question):
    return question.model_copy(update={"setup": "CREATE TABLE p (c INT, a REAL); INSERT INTO p VALUES (1, 5), (2, 7);", "code": "SELECT c, a FROM p ORDER BY c"})


@pytest.mark.parametrize(("answer", "verdict", "note"), [
    ("SELECT c AS customer, CAST(a AS INT) FROM p ORDER BY 1", "right", "same as"),
    ("Sort by customer.\n```sql\nSELECT * FROM p ORDER BY c\n```\nThat is all.", "right", "same as"),
    ("SELECT c, a FROM p ORDER BY c DESC", "order", "another order"),
    ("SELECT c, a FROM p LIMIT 1", "wrong", "1 row and 2 columns. The model answer has 2 rows and 2 columns."),
    ("SELECT c, a + 1 FROM p", "wrong", "other values"),
])
async def test_sql_is_compared(two, answer, verdict, note):
    run = await try_code(two, answer)
    assert (run.state, run.verdict) == ("passed", verdict) and note in run.note


async def test_errors_and_explanations(two):
    run = await try_code(two, "SELECT fee FROM p")
    assert (run.state, run.verdict) == ("failed", "") and "no such column" in run.error and not is_explanation(run, "sql", "SELECT fee FROM p")
    for text in ("I would group by customer.", "Select the latest row per customer, then join.", "With a window function, number the rows."):
        assert is_explanation(await try_code(two, text), "sql", text)
    two.tested = "not_tested"
    assert (await try_code(two, "SELECT 1")).verdict == ""


@needs_sandbox
@pytest.mark.parametrize(("answer", "state", "verdict"), [
    ("def add(a, b):\n    return a + b", "passed", "right"), ("def add(a, b):\n    return a - b", "failed", "wrong"),
    ("def add(a, b):\n    return a +", "failed", ""), ("1 / 0", "failed", ""),
])
async def test_python_is_checked(question, answer, state, verdict):
    question = question.model_copy(update={"language": "python", "setup": "", "code": "x", "check": "assert add(1, 2) == 3\nprint(add(1, 2))"})
    run = await try_code(question, answer)
    assert (run.state, run.verdict) == (state, verdict)


async def test_the_real_result_is_given_to_the_marking(two):
    answer = "SELECT c, a FROM p LIMIT 1"
    llm = FakeLLM({"points": [], "mistakes": [], "feedback": "x"})
    attempt = await grade(two, answer, llm, await try_code(two, answer))
    assert attempt.run.verdict == "wrong" and "The model answer has 2 rows" in llm.calls[0][1]


@pytest.mark.parametrize("answer", [
    "SELECT a::int FROM p", "SELECT c a, FROM p", "SELECT * FROM p WHERE d > CURRENT_DATE - INTERVAL '30 days'", "SELECT TOP 1 c FROM p",
    "-- the largest\nSELECT c, MAX(a FROM p", "WITH t AS (SELECT c FROM p SELECT * FROM t", "```\nSELEC c FROM p\n```",
])
async def test_a_syntax_error_is_told_to_the_marking(two, answer):
    run = await try_code(two, answer)
    assert run.state == "failed" and run.error and not is_explanation(run, "sql", answer)


@needs_sandbox
async def test_python_with_a_syntax_error_is_code(question):
    question = question.model_copy(update={"language": "python", "setup": "", "code": "x", "check": ""})
    for answer, words in (("def add(a, b)\n    return a + b", False), ("import pandas as pd\ndf = (1", False), ("I would return the sum of both.", True)):
        assert is_explanation(await try_code(question, answer), "python", answer) is words


PAYMENTS = "CREATE TABLE payments (id INTEGER PRIMARY KEY, customer_id INT, amount REAL, paid_on TEXT); CREATE TABLE customers (customer_id INT PRIMARY KEY, name TEXT);"


@pytest.mark.parametrize(("sql", "words"), [
    ("SELECT customer_id, MAX(paid_on) paid_on, amount FROM payments GROUP BY customer_id", "amount is neither"),
    ("SELECT p.customer_id, p.amount, p.id FROM payments p GROUP BY 1", "amount and id are neither"),
    ("SELECT customer_id, COUNT(*) FROM payments", "customer_id is neither"),
    ("SELECT * FROM (SELECT customer_id, amount FROM payments GROUP BY customer_id) t", "amount is neither"),
    ("SELECT * FROM payments GROUP BY customer_id", "every column (*) is neither"),
    ("SELECT customer_id, SUM(amount) AS total_paid FROM payments GROUP BY customer_id HAVING total_paid > 5", "total_paid is a name from SELECT, which can't be used in HAVING"),
    ("SELECT amount * 2 AS twice FROM payments WHERE twice > 5", "used in WHERE"),
])
def test_sql_that_postgresql_rejects(sql, words):
    assert words in notes(sql, PAYMENTS)


@pytest.mark.parametrize("sql", [
    "SELECT customer_id, MAX(paid_on) FROM payments GROUP BY customer_id",
    "SELECT substr(paid_on, 1, 7) AS month, ROUND(SUM(amount) * 1.0 / COUNT(*), 2) FROM payments GROUP BY month ORDER BY month",
    "SELECT substr(p.paid_on, 1, 7) || '-01', COUNT(DISTINCT customer_id) n FROM payments p GROUP BY substr(paid_on, 1, 7) HAVING COUNT(*) > 1",
    "SELECT CASE WHEN amount > 5 THEN 'big' ELSE 'small' END size, COUNT(*) FROM payments GROUP BY 1",
    "SELECT c.customer_id, c.name, SUM(p.amount) FROM customers c JOIN payments p ON p.customer_id = c.customer_id GROUP BY c.customer_id",
    "WITH r AS (SELECT *, ROW_NUMBER() OVER (PARTITION BY customer_id ORDER BY paid_on DESC, id DESC) AS rn FROM payments) SELECT customer_id, amount FROM r WHERE rn = 1",
    "SELECT customer_id, amount, SUM(amount) OVER (PARTITION BY customer_id) AS s FROM payments -- GROUP BY nothing",
    "SELECT DISTINCT customer_id FROM payments WHERE amount > (SELECT AVG(amount) FROM payments)",
    "SELECT customer_id, (SELECT name FROM customers WHERE customer_id = p.customer_id) FROM payments p GROUP BY customer_id",
    "SELECT CAST(SUM(amount) AS INT), COALESCE(MAX(paid_on), 'none') FROM payments",
    "SELECT customer_id, SUM(CASE WHEN amount > 5 THEN 1 ELSE 0 END) FILTER (WHERE id > 1) AS n FROM payments GROUP BY customer_id",
    "SELECT MAX(amount, 1) AS m FROM payments", "SELECT", "", "SELECT ((",
    "SELECT customer_id FROM payments GROUP BY customer_id UNION ALL SELECT id FROM payments",
])
def test_no_warning_for_accepted_sql(sql):
    assert "PostgreSQL" not in notes(sql, PAYMENTS)


async def test_the_warning_reaches_the_marking(two):
    answer = "SELECT c, a, COUNT(*) FROM p GROUP BY c"
    run, llm = await try_code(two, answer), FakeLLM({"points": [], "mistakes": [], "feedback": "x"})
    await grade(two, answer, llm, run)
    assert "a is neither in GROUP BY" in run.warning and run.warning in llm.calls[0][1]
