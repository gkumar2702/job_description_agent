"""Shared test helpers. No test calls Claude, Google or the internet."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from pydantic import BaseModel

from jd_agent.config import Settings
from jd_agent.llm import WebAnswer
from jd_agent.models import Details, Fact, Job, Question, Requirement, Source

JD_TEXT = """Data Scientist, Payments
Northwind Bank is hiring a Data Scientist for its payments team in Pune (hybrid, 3 days in the office).
You have 4-6 years of experience and strong SQL and Python skills.
You design A/B tests and explain the results to product managers.
Knowledge of Airflow is a plus. Salary: 30-38 LPA."""


class FakeLLM:
    """Gives prepared answers in order. An answer can be a model, a dict, an Exception, or a function
    (system, user, shape) -> one of these. The last function keeps answering."""

    def __init__(self, *answers: object, links: dict[str, str] | None = None) -> None:
        self.answers, self.links = list(answers), links or {}
        self.calls: list[tuple[str, str, type[BaseModel]]] = []

    async def status(self) -> str:
        return "ready"

    async def ask(self, system: str, user: str, shape: type[BaseModel]) -> BaseModel:
        self.calls.append((system, user, shape))
        assert self.answers, f"unexpected call number {len(self.calls)} for {shape.__name__}"
        first = self.answers[0]
        if isinstance(first, Callable) and not isinstance(first, type) and not isinstance(first, BaseModel):
            answer = first(system, user, shape)
            if len(self.answers) > 1:
                self.answers.pop(0)
        else:
            answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return shape.model_validate(answer.model_dump() if isinstance(answer, BaseModel) else answer)

    async def search(self, system: str, user: str, shape: type[BaseModel]) -> WebAnswer:
        return WebAnswer(await self.ask(system, user, shape), dict(self.links), ["a search"])


@pytest.fixture
def settings(tmp_path) -> Settings:
    settings = Settings(home=tmp_path / "home", _env_file=None)
    settings.make_home()
    return settings


@pytest.fixture
def job() -> Job:
    return Job(source=Source(text=JD_TEXT), details=Details(
        company=Fact(value="Northwind Bank", quote="Northwind Bank is hiring", by="text"),
        role=Fact(value="Data Scientist, Payments", quote="Data Scientist, Payments", by="text"),
        location=Fact(value="Pune", quote="in Pune", by="text"),
        requirements=[
            Requirement(id="R1", text="Strong SQL", quote="strong SQL and Python skills"),
            Requirement(id="R2", text="Strong Python", quote="strong SQL and Python skills"),
            Requirement(id="R3", text="Design A/B tests", kind="duty", quote="You design A/B tests"),
            Requirement(id="R4", text="Airflow", kind="nice", quote="Knowledge of Airflow is a plus"),
        ], rounds=["recruiter", "sql", "python", "ml_stats", "case"]))


@pytest.fixture
def question() -> Question:
    return Question(round="sql", topic="Window functions", difficulty="medium", question="Find each customer's latest payment.",
                    setup="CREATE TABLE p (c INT, d TEXT, a INT);\nINSERT INTO p VALUES (1,'2026-01-01',5),(1,'2026-02-01',7);",
                    language="sql", hint="Rank the rows per customer.", answer="Rank by date and keep the first.",
                    code="SELECT c, a FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY c ORDER BY d DESC) rn FROM p) WHERE rn = 1;",
                    output="1 | 7", tested="tested", points=["Uses a window function", "Handles ties"], requirement_ids=["R1"])
