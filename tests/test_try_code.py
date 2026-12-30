"""Running the code of practice answers. SQL is really run, Python only where the sandbox exists."""

from __future__ import annotations

import os

import pytest

from jd_agent import code_check
from jd_agent.practice import grade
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
    assert (run.state, run.verdict) == ("failed", "") and "no such column" in run.error and not is_explanation(run)
    assert is_explanation(await try_code(two, "I would group by customer."))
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
