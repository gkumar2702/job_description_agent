from __future__ import annotations

import pytest

from jd_agent.models import Problem, Requirement, Resume
from jd_agent.resume import has_quote, match_resume
from jd_agent.tasks import Progress
from tests.conftest import FakeLLM

RESUME = Resume(name="cv.pdf", text="Asha Example\nWrote SQL queries for a\npayments team, 2021–2025\nAnalysed 6 A/B tests\nC++ and R")
SUMMARY = {"summary": "You show SQL. Airflow is missing."}


def item(id, status="shown", quote="", comment="A comment.", question="A question?"):
    return {"requirement_id": id, "status": status, "quote": quote, "comment": comment, "question": question}


async def test_one_match_per_requirement_in_order(job):
    llm = FakeLLM({"matches": [
        item("R4", "missing", "something"), item("R3", "partly", "analysed 6 a/b tests"), item("R1", quote="SQL queries for a payments team, 2021-2025"),
        item("R1", "missing"), item("R9"), item("R2", quote="Expert in Python"),
    ]}, SUMMARY)
    result = await match_resume(job, RESUME, llm, Progress())
    assert [(m.requirement_id, m.status) for m in result.matches] == [("R1", "shown"), ("R2", "missing"), ("R3", "partly"), ("R4", "missing")]
    shown, invented, partly, missing = result.matches
    assert shown.question == "" and partly.question == "A question?"
    assert invented.quote == "" and "No line in the resume" in invented.comment and invented.question
    assert missing.quote == ""
    assert result.summary == SUMMARY["summary"]
    assert "Strong Python (required): missing" in llm.calls[1][1]  # the summary sees the checked result


async def test_a_requirement_that_was_left_out_is_filled_in(job):
    result = await match_resume(job, RESUME, FakeLLM({"matches": [item("R1", quote="Wrote SQL")]}, SUMMARY), Progress())
    assert len(result.matches) == 4 and "was not compared" in result.matches[1].comment


async def test_long_lists_are_sent_in_parts(job):
    job.details.requirements = [Requirement(id=f"R{n}", text=f"Skill {n}") for n in range(1, 46)]

    def answer(system, user, shape):
        if "summary" in shape.model_fields:
            return SUMMARY
        return {"matches": [item(line.split()[0], "missing") for line in user.splitlines() if line.startswith("R")]}

    llm, steps = FakeLLM(answer), []
    result = await match_resume(job, RESUME, llm, Progress(lambda *step: steps.append(step)))
    assert len(llm.calls) == 4 and [m.requirement_id for m in result.matches] == [f"R{n}" for n in range(1, 46)]
    assert steps[-1][1:] == (3, 4)


async def test_the_comparison_is_kept_when_the_summary_fails(job):
    result = await match_resume(job, RESUME, FakeLLM({"matches": [item("R1", quote="Wrote SQL")]}, Problem("No time.")), Progress())
    assert result.summary == "The resume shows 1 of 4 requirements. A longer summary could not be written: No time."


async def test_problems(job):
    with pytest.raises(Problem, match="did not compare"):
        await match_resume(job, RESUME, FakeLLM({"matches": [item("R77")]}), Progress())
    with pytest.raises(Problem, match="no text"):
        await match_resume(job, Resume(name="a", text=" "), FakeLLM(), Progress())
    job.details.requirements = []
    with pytest.raises(Problem, match="no requirements"):
        await match_resume(job, RESUME, FakeLLM(), Progress())


@pytest.mark.parametrize(("quote", "found"), [
    ("wrote  sql\nqueries", True), ("“Analysed 6 A/B tests.”", True), ("payments team, 2021 — 2025", True),
    ("Wrote SQL ... payments team", False), ("rote SQL", False), ("Analysed 6", True), ("Analysed 60", False), ("", False), ("...", False), ("R", False),
])
def test_has_quote(quote, found):
    assert has_quote(RESUME.text, quote) is found


async def test_a_failed_part_stops_the_others(job):
    job.details.requirements = [Requirement(id=f"R{n}", text=f"Skill {n}") for n in range(1, 31)]
    with pytest.raises(Problem, match="limit"):
        await match_resume(job, RESUME, FakeLLM(Problem("The usage limit was reached"), {"matches": []}), Progress())
