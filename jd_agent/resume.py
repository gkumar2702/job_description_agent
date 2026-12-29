"""Compares a resume with the requirements of a job."""

from __future__ import annotations

import asyncio
import re
import unicodedata
from typing import Literal

from pydantic import BaseModel

from .llm import LLM, UNTRUSTED, document
from .models import Job, Match, Problem, Requirement, Resume, ResumeMatch
from .tasks import Progress

BATCH = 20
KINDS = {"must": "required", "nice": "nice to have", "duty": "duty in the job"}
SYSTEM = f"""You compare a resume with the requirements of a job. {UNTRUSTED}
Return one entry for every requirement id.
- status: "shown" if the resume clearly states it, "partly" if it states something related or less than asked, "missing" if it states nothing about it. Judge only what is written. Never assume experience from a job title or an employer. If years are asked for, count them from the dates in the resume.
- quote: for shown and partly, one continuous piece of the resume, copied exactly, that is the best evidence. No "..." and no joined pieces. Empty for missing.
- comment: one short sentence on what the resume shows or what is missing. Speak to the candidate as "you".
- question: one question an interviewer would probably ask about this requirement if it is a gap. Do not suggest an answer.
Plain English, no em dashes, no praise."""
SUMMARY = f"""You sum up a finished comparison of a resume with a job, for the candidate. {UNTRUSTED}
Write 2 to 3 short, plain sentences to "you": what fits best, which required points are missing or only partly shown, and what to prepare first. Use only what the comparison says. No advice to claim experience that is not shown, no em dashes, no praise."""


class Compared(BaseModel):
    requirement_id: str
    status: Literal["shown", "partly", "missing"]
    quote: str
    comment: str
    question: str


class Comparison(BaseModel):
    matches: list[Compared]


class Summary(BaseModel):
    summary: str


async def match_resume(job: Job, resume: Resume, llm: LLM, progress: Progress) -> ResumeMatch:
    wanted = job.details.requirements if job.details else []
    if not wanted:
        raise Problem("This job has no requirements to compare with. Add them in the details first.")
    if not resume.text.strip():
        raise Problem("The resume has no text. Add it again as a PDF or Word file with selectable text.")
    batches = [wanted[i:i + BATCH] for i in range(0, len(wanted), BATCH)]
    steps, finished = len(batches) + 1, 0
    progress("Comparing the resume", 0, steps)

    async def compare(batch: list[Requirement]) -> list[Compared]:
        nonlocal finished
        lines = "\n".join(f"{r.id} ({KINDS[r.kind]}): {' '.join(r.text.split())}" for r in batch)
        answer = await llm.ask(SYSTEM, f"{document(lines, 'requirements')}\n{document(resume.text, 'resume')}", Comparison)
        finished += 1
        progress("Comparing the resume", finished, steps)
        return answer.matches

    answers: dict[str, Compared] = {}
    try:
        async with asyncio.TaskGroup() as group:  # when one part fails, the others are stopped
            parts = [group.create_task(compare(batch)) for batch in batches]
    except* Problem as problems:
        failed = problems.exceptions[0]
    else:
        failed = None
    if failed:
        raise failed
    for part in parts:
        for item in part.result():
            answers.setdefault(item.requirement_id.strip(), item)
    if not any(r.id in answers for r in wanted):
        raise Problem("Claude did not compare any of the requirements. Try again.")
    matches = [_checked(r, answers.get(r.id), resume.text) for r in wanted]
    progress("Writing the summary", finished, steps)
    return ResumeMatch(summary=await _summary(wanted, matches, llm), matches=matches)


def _checked(requirement: Requirement, item: Compared | None, resume: str) -> Match:
    if not item:
        return Match(requirement_id=requirement.id, status="missing",
                     comment="Claude left this requirement out, so it was not compared. Compare again.")
    status, quote, comment = item.status, item.quote.strip(), " ".join(item.comment.split())
    if status == "missing":
        quote = ""
    elif not has_quote(resume, quote):
        status, quote, comment = "missing", "", "No line in the resume was found that shows this."
    return Match(requirement_id=requirement.id, status=status, quote=quote, comment=comment,
                 question="" if status == "shown" else " ".join(item.question.split()))


async def _summary(wanted: list[Requirement], matches: list[Match], llm: LLM) -> str:
    """Asked for after the check, so that it can't mention evidence that was not in the resume."""
    lines = "\n".join(f"- {r.text} ({KINDS[r.kind]}): {m.status}. {m.comment}" for r, m in zip(wanted, matches, strict=True))
    try:
        return " ".join((await llm.ask(SUMMARY, document(lines, "comparison"), Summary)).summary.split())
    except Problem as problem:  # the comparison itself is complete and worth keeping
        shown = sum(m.status == "shown" for m in matches)
        return f"The resume shows {shown} of {len(matches)} requirements. A longer summary could not be written: {problem}"


def has_quote(text: str, quote: str) -> bool:
    """True if the words are in the text. Case, spacing, dashes and quote marks may differ."""
    wanted = _normal(quote)
    if sum(c.isalnum() for c in wanted) < 2:
        return False
    return re.search(rf"(?<!\w){re.escape(wanted)}(?!\w)", _normal(text)) is not None


def _normal(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    text = re.sub(r"[\u00ad\u200b-\u200d\u2060\ufeff]", "", text)
    text = re.sub(r"\s*[\u2010-\u2015\u2212-]\s*", "-", text)
    text = re.sub(r"[\u2018\u2019\u201c\u201d`\"]", "'", text)
    return " ".join(text.split()).strip(" .,;:'\u2022")
