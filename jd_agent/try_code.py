"""Runs the code of a practice answer and compares its result with the model answer."""

from __future__ import annotations

import asyncio
import re

from .code_check import Result, run_code
from .models import Question, Run
from .sql_notes import notes

FENCE = re.compile(r"^```[^\n]*\n(.*?)^```", re.M | re.S)
NOT_CODE = re.compile(r"syntax error|SyntaxError|IndentationError|incomplete input|unrecognized token|has no SELECT", re.I)
# What makes an answer code, even when it has a syntax error. "Select the latest row per customer" is not code.
CODE = {
    "sql": re.compile(
        r"""^\s*(?:select\s+(?:distinct\s+|top\s+\d+\s+)?(?!(?:the|an?|all|every|each|only|one)\s+(?!from\b|as\b)\w)
            (?:\*|\(|\d|'|case\b|[\w."]+(?:\s+\w+)?\s*(?:,|\(|::|\bas\b|\bfrom\b))
          | with\s+(?:recursive\s+)?\w+\s*(?:\([^)]*\)\s*)?as\s*\()""", re.I | re.M | re.X),
    "python": re.compile(
        r"""^\s*(?:def\s+\w+\s*\(|class\s+\w+\s*[:(]|import\s+\w+\s*(?:$|as\b|,)|from\s+[\w.]+\s+import\b|print\(
          | [A-Za-z_][\w.\[\]'"]*\s*[+*/-]?=(?!=))""", re.M | re.X),
}


async def try_code(question: Question, answer: str) -> Run:
    """The whole answer is the code, or only the parts between ``` lines when there are any."""
    code = "\n".join(FENCE.findall(answer)) or answer
    if question.language == "sql":
        return await _sql(question, code)
    result = await run_code(question.language, question.setup, code, question.check)
    run = Run(state=result.state, output=result.output, error=result.error)
    if question.check and question.tested == "tested":
        if result.state == "passed":
            run.verdict, run.note = "right", "Your code passed all checks of the model answer."
        elif result.part == "check":
            run.verdict, run.note = "wrong", "Your code ran, but it did not pass a check of the model answer."
    return run


def is_explanation(run: Run, language: str, answer: str) -> bool:
    """Whether the answer was probably not meant as code, for example when it describes the steps."""
    if run.state != "failed":
        return run.state == "not_run"
    return bool(NOT_CODE.search(run.error)) and not FENCE.search(answer) and not CODE[language].search(answer)


async def _sql(question: Question, code: str) -> Run:
    model = question.code if question.tested == "tested" else ""
    mine, right = await asyncio.gather(run_code("sql", question.setup, code), run_code("sql", question.setup, model))
    run = Run(state=mine.state, output=mine.output, error=mine.error)
    if mine.rows is not None and right.rows is not None:
        run.verdict, run.note = _compare(mine, right)
    if mine.state == "passed":
        run.warning = notes(code, question.setup)
    return run


def _compare(mine: Result, right: Result) -> tuple[str, str]:
    """Column names don't count, because the question rarely fixes them."""
    a, b = ([tuple(_value(v) for v in row) for row in result.rows] for result in (mine, right))
    if a == b:
        return "right", "Your result is the same as that of the model answer."
    if sorted(a, key=repr) == sorted(b, key=repr):
        return "order", "Your rows are the same as those of the model answer, but in another order."
    shapes = [f"{_count(len(rows), 'row')} and {_count(len(rows[0]) if rows else 0, 'column')}" for rows in (a, b)]
    if shapes[0] != shapes[1]:
        return "wrong", f"Your result has {shapes[0]}. The model answer has {shapes[1]}."
    return "wrong", "Your result has the same size as that of the model answer, but other values."


def _value(value: object) -> object:
    return round(float(value), 6) if isinstance(value, int | float) else value


def _count(number: int, word: str) -> str:
    return f"{number} {word}{'' if number == 1 else 's'}"
