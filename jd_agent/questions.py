"""Writes interview questions for a job, checks them and runs their code.

Steps: plan the topics, write them in batches, run the code, let a second call review the result,
then replace what was rejected once. Only questions that pass every step are returned.
"""

from __future__ import annotations

import ast
import asyncio
import json
import logging
import math
import textwrap
from collections import Counter
from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, Field
from rapidfuzz import fuzz

from .code_check import run_code
from .llm import LLM, UNTRUSTED, document
from .models import ROUNDS, Job, Problem, Question, Research, Round
from .tasks import Progress

log = logging.getLogger(__name__)

BATCH = 5
DIFFICULTIES = ("easy", "medium", "hard")
Difficulty = Literal["easy", "medium", "hard"]


class _Topic(BaseModel):
    round: Round
    topic: str = Field(description="3 to 8 words")
    focus: str = Field(description="One sentence: the situation and what the question tests")
    difficulty: Difficulty
    requirement_ids: list[str] = Field(description="1 to 3 ids of requirements this tests")


class _Asked(_Topic):
    asked: str  # what the user remembers of the question


class _Plan(BaseModel):
    topics: list[_Topic]
    not_askable: list[str] = Field(description="Ids of must requirements that no question in the chosen rounds can test")


class _Draft(BaseModel):
    number: int = Field(description="The number of the topic")
    question: str
    language: Literal["", "sql", "python"] = Field(description="Empty when there is no code to run")
    setup: str = Field(description="Code that runs before the solution, shown to the candidate. Empty if not needed")
    code: str = Field(description="The solution as code that runs, without Markdown fences. Empty if there is none")
    check: str = Field(description="Python only: asserts, then a print of one result. Otherwise empty")
    hint: str
    answer: str = Field(description="Markdown")
    points: list[str] = Field(description="3 to 5 points an interviewer looks for")


class _Drafts(BaseModel):
    questions: list[_Draft]


class _Verdict(BaseModel):
    number: int
    verdict: Literal["accept", "reject"]
    difficulty: Difficulty = Field(description="Your own estimate for a candidate with the experience this job asks for")
    reason: str = Field(description="What is wrong, with the correct fact. Empty when accepted")


class _Review(BaseModel):
    verdicts: list[_Verdict]


LEVELS = """easy is one idea that takes about 5 minutes, medium combines two or three ideas in about 10 minutes, hard needs
  design decisions and takes about 20 minutes"""

SIZES = {  # sent with each topic, a general rule in the instructions was not followed
    "easy": "One idea. Question of at most 50 words. With code: one table or input, one rule, a solution of at most 10 lines.",
    "medium": "Two or three ideas. Question of at most 90 words. With code: a solution of at most 20 lines.",
    "hard": "Needs design decisions. Question of at most 120 words. With code: a solution of at most 40 lines.",
}

PLAN = f"""You plan a job interview. You decide which topics to ask about for one specific job.

- Use only the rounds you are given. Give more topics to the rounds that matter most for this job, and at least one to each.
- Put the most important topics first. Each topic tests something different.
- Every requirement of kind "must" is tested by at least one topic. If a must requirement can't be tested in the given
  rounds (for example a degree), put its id in not_askable.
- Mix the difficulty: about 30% easy, 50% medium, 20% hard, for a candidate with the experience the job asks for.
  {LEVELS}.
- Tie each topic to the work of this job: its data, its products, its decisions. General trivia is not useful.
- Research about the company's interviews, if given, can show which topics matter. It can be wrong or old.
{UNTRUSTED}"""

WRITE = f"""You are an experienced interviewer. You write interview questions with model answers for one specific job.
Write exactly one question for each numbered topic, with the same number, and keep to its size.

Question
- Ask it as an interviewer in this company's field would say it: a concrete situation with the numbers, tables or
  constraints that are needed to answer. Don't ask for definitions ("What is X?") unless it is a recruiter call.
- State facts about the company only if they are in the job description. Introduce anything else as an example
  ("Suppose we have ...").
- One main question. It must be answerable with what is given. If a term or formula can be defined in
  more than one way, say which one to use, so that every correct solution gives the same result.
- Hint: one sentence that says where to start, without giving the answer away.
- Points: 3 to 5 short points. The candidate's answer is scored with them. Each is one specific thing that the question asks
  for, without "and". No overlaps. At most one is an extra that a strong candidate adds without being asked, start it with "Extra:".

Answer
- What a strong candidate would say, in the first person, direct and correct. Give the reasoning, the trade-offs and the
  limits that matter. Normally 100 to 250 words. Check every calculation and every technical claim before you write it.
- Plain English in short sentences. No filler.

Questions with code (most questions in the rounds sql and python)
- A candidate types this live. Test one skill well. Don't pile up rules and special cases to make it harder.
- The solution is run on the example data in `setup`. The app shows the real result next to your answer, so don't state
  the result in the question, answer or points, and don't describe what it shows.
- Name in the question every table or variable that `setup` creates, and say exactly what to return, including the
  order and how to treat ties and missing values.
- `answer` explains the approach and the edge cases. Don't repeat the whole solution in it, the app shows `code`.
- SQL: it runs in SQLite 3.45. `setup` has CREATE TABLE and INSERT statements with 6 to 15 realistic rows that include the
  edge cases the question is about, such as ties, NULLs, duplicates or a customer without payments. `code` is one SELECT
  (WITH is fine) that returns at least one row. Only use what SQLite has: strftime(), date() and julianday() for dates,
  no DATE_TRUNC, INTERVAL, QUALIFY, ILIKE or ::casts. Multiply by 1.0 before you divide integers. Dates are ISO text.
  Select only grouped or aggregated columns with GROUP BY. Mention in the question that the SQL is for SQLite.
- Python: 3.12, no files, no network. Use the standard library, or pandas 3 and numpy 2 when the topic is about working with
  tables or arrays (common for data roles). Nothing else is installed. Import what is used in `setup`. In pandas 3 changes to a
  selection never reach the original table, and month ends are "ME". `setup` has the example data and must run on its own. `code` defines the function that the question asks for. `check` has 3 or more asserts with values
  you worked out by hand, including an edge case, and ends with print() of the result for the example data.
  Compare tables in asserts through plain values, for example with to_dict("records") or tolist(), and round decimals.
- Questions in other rounds have no code: leave language, setup, code and check empty. A formula or a short pandas snippet
  can be part of the answer text.

Behavioural and hiring manager rounds
- You don't know the candidate. Never make up their experience, projects or numbers. The answer is a frame to fill in.
  Start with "Use this frame with your own example." For a question about past behaviour give four parts in bold:
  **Situation**, **Task**, **Action**, **Result**. Each says what to put there for this question, with places to fill in
  as [square brackets]. Say what makes an answer strong and one common mistake. For other questions (such as motivation)
  use fitting parts, also with [square brackets].
{UNTRUSTED}"""

FIX = """

Some of your questions had an error. Return a corrected version of each question below, complete, with the same number.
Find the cause: the solution, the example data or the asserts can be wrong. Correct the question and answer too if they
are affected. Don't weaken the asserts just to make them pass."""

REVIEW = f"""You are a strict senior interviewer. You check interview questions and model answers that someone else wrote.
A candidate will learn these answers, so a wrong one does harm. Give one verdict for each number.

Estimate the difficulty yourself: {LEVELS}.
Judge the task itself, not how long the model answer is. Code that needs more than about 10 lines or several rules is not easy.
Check each calculation, formula, definition and technical claim in the answer, the hint and the points. For code, check the
real output that is given row by row: does it answer what the question asks, including ties, NULLs and order? In `reason`,
state only what is wrong and what is correct instead, in one to three sentences.

Reject when
- something in the question, answer, code or points is factually wrong, or contradicts the real output
- the answer doesn't answer the question, or the code does something different from what the question asks
- the question can't be answered as it is posed, or a correct solution could give another result because a condition or
  definition is missing
- the question or answer is vague, or would fit any job in any industry (behavioural questions may be general, but must
  test something this job needs)
- the hint gives the answer away
- the answer makes up experience for the candidate, or states something about the company that isn't in the job description

Don't reject for style, for a missing extra detail, or because you would have asked something else. SQL only has to work in
SQLite. Behavioural answers are frames with [places to fill in], which is intended. Code that is marked as not run needs
extra care: go through it by hand.
{UNTRUSTED}"""


async def write_questions(job: Job, rounds: list[Round], count: int, llm: LLM, progress: Progress,
                          existing: Sequence[Question] = (), research: Research | None = None) -> tuple[list[Question], Problem | None]:
    """Up to `count` checked questions that don't repeat `existing`, and what stopped Claude if some are missing.
    Raises Problem when none could be written."""
    if not job.details:
        raise Problem("The job details are missing. Read the job description first, then write questions.")
    if not rounds or count < 1:
        raise Problem("Choose at least one interview round and one question.")
    progress("Planning topics", 0, count)
    topics, spares = await _plan(job, list(dict.fromkeys(rounds)), count, llm, existing, research)
    writer = _Writer(job, llm, progress, existing)
    progress("Writing questions", 0, len(topics))
    await writer.write(topics)
    if writer.failed and not (writer.problem and writer.problem.stop):
        again = _replacements(writer.failed, spares, _musts(job))
        progress("Replacing questions that did not pass", len(writer.accepted), count)
        writer.failed = []
        await writer.write(again)
    if not writer.accepted:
        raise writer.problem or Problem("No question passed the checks. Try again, or choose other rounds.")
    order = list(ROUNDS)
    done = sorted(writer.accepted, key=lambda q: (order.index(q.round), DIFFICULTIES.index(q.difficulty)))
    return done, writer.problem if len(done) < count else None


async def answer_questions(job: Job, asked: Sequence[Question], llm: LLM, progress: Progress) -> tuple[list[Question], Problem | None]:
    """Answers for questions that the user was really asked, with the ids of those questions, and what stopped Claude."""
    writer = _Writer(job, llm, progress, ())
    progress("Writing answers", 0, len(asked))
    await writer.write([_Asked(
        round=q.round, topic=textwrap.shorten(q.asked, 60, placeholder=" ..."), difficulty="medium", requirement_ids=[], asked=q.asked,
        focus="The candidate was really asked this in an interview. Keep its meaning. Add only what is needed to answer it, such as example data.") for q in asked])
    if writer.failed and not (writer.problem and writer.problem.stop):
        again, writer.failed = _replacements(writer.failed, [], set()), []
        await writer.write(again)
    done = {q.asked: q for q in writer.accepted}
    return [done[q.asked].model_copy(update={"id": q.id}) for q in asked if q.asked in done], writer.problem if len(done) < len(asked) else None


# Planning


async def _plan(job: Job, rounds: list[Round], count: int, llm: LLM, existing: Sequence[Question],
                research: Research | None) -> tuple[list[_Topic], list[_Topic]]:
    """The topics to write, and spare ones."""
    wanted = count + math.ceil(count * 0.15)
    parts = [_brief(job, 12_000), f"Rounds: {', '.join(f'{r} ({ROUNDS[r]})' for r in rounds)}", f"Number of topics: {wanted}"]
    if existing:
        parts.append("These were asked already. Choose different topics.\n"
                     + document("\n".join(f"{q.round}: {q.topic}" for q in existing), "asked already"))
    if research and research.findings:
        found = "\n".join(f"{f.kind}: {f.text}" for f in research.findings)
        parts.append(document(found[:6000], "research about the interviews"))
    prompt = "\n\n".join(parts)

    plan = await llm.ask(PLAN, prompt, _Plan)
    best = _choose(plan, job, rounds, count, existing)
    if best[2]:
        retry = f"{prompt}\n\nAn earlier plan had these faults. Avoid them.\n{document('\n'.join(best[2]), 'faults')}"
        try:
            second = _choose(await llm.ask(PLAN, retry, _Plan), job, rounds, count, existing)
        except Problem as exc:
            if exc.stop:
                raise
            second = best  # the first plan has faults but can be used
        best = min(best, second, key=lambda choice: (count - len(choice[0]), len(choice[2])))
        log.info("the plan has %d faults left", len(best[2]))
    if not best[0]:
        raise Problem("Claude did not plan any usable topics. Try again.")
    return best[0], best[1]


def _choose(plan: _Plan, job: Job, rounds: list[Round], count: int,
            existing: Sequence[Question]) -> tuple[list[_Topic], list[_Topic], list[str]]:
    """Pick `count` topics that cover the rounds and requirements. Returns chosen, spare and what is wrong."""
    ids = {r.id for r in job.details.requirements}
    known = [q.topic for q in existing]
    usable: list[_Topic] = []
    faults = []
    for topic in plan.topics:
        real = [i for i in dict.fromkeys(topic.requirement_ids) if i in ids][:3]
        if topic.round not in rounds:
            faults.append(f"The round {topic.round} was not chosen.")
        elif ids and not real:
            faults.append(f'The topic "{topic.topic}" has no existing requirement id.')
        elif any(_same(topic.topic, other, 88) for other in known):
            faults.append(f'The topic "{topic.topic}" is there twice or was asked already.')
        else:
            usable.append(topic.model_copy(update={"requirement_ids": real}))
            known.append(topic.topic)

    chosen: list[_Topic] = []

    def take(fits) -> None:
        found = next((t for t in usable if t not in chosen and fits(t)), None)
        if found and len(chosen) < count:
            chosen.append(found)

    for name in rounds:
        take(lambda t, name=name: t.round == name)
    musts = _musts(job) - set(plan.not_askable)
    for _ in musts:
        missing = musts - {i for t in chosen for i in t.requirement_ids}
        take(lambda t, missing=missing: missing & set(t.requirement_ids))
    most = max(2, math.ceil(2 * count / len(rounds)))  # no round gets more than twice its even share
    for _ in range(count):
        per_round = Counter(t.round for t in chosen)
        take(lambda t, per_round=per_round: per_round[t.round] < most)
    spares = [t for t in usable if t not in chosen]

    if len(chosen) < count:
        faults.append(f"Only {len(chosen)} usable topics for {count} questions, with at most {most} per round.")
    if count >= len(rounds):
        faults += [f"The round {name} has no topic." for name in rounds if all(t.round != name for t in chosen)]
    if count >= len(musts):
        covered = {i for t in chosen for i in t.requirement_ids}
        faults += [f"No topic for the must requirement {must}." for must in sorted(musts - covered)]
    levels = Counter(t.difficulty for t in chosen)
    if len(chosen) >= 4 and max(levels.values()) > 0.7 * len(chosen):
        faults.append("Too many topics have the same difficulty.")
    return chosen, spares, faults


def _musts(job: Job) -> set[str]:
    return {r.id for r in job.details.requirements if r.kind == "must"}


# Writing and checking


class _Writer:
    """Takes topics through writing, running and review, and keeps the accepted questions."""

    def __init__(self, job: Job, llm: LLM, progress: Progress, existing: Sequence[Question]) -> None:
        self.job, self.llm, self.progress, self.existing = job, llm, progress, existing
        self.accepted: list[Question] = []
        self.failed: list[tuple[_Topic, str]] = []  # with the reason
        self.problem: Problem | None = None
        self.written = self.checked = self.total = 0

    async def write(self, topics: list[_Topic]) -> None:
        self.written = self.checked = 0
        self.total = len(topics)
        async with asyncio.TaskGroup() as group:  # cancelling this cancels all batches
            for batch in _batches(topics):
                group.create_task(self._batch(batch))

    async def _batch(self, topics: list[_Topic]) -> None:
        try:
            passed = await self._write_and_run(topics)
            self._step(written=len(topics))
            if passed:
                await self._review(topics, passed)
        except Problem as exc:  # the other batches go on
            self._note(exc)
            log.warning("a batch of %d questions failed", len(topics))
            done = {id(t) for t, _ in self.failed}
            self.failed += [(t, "") for t in topics if id(t) not in done]
        self._step(checked=len(topics))

    def _note(self, problem: Problem) -> None:
        """Keep the first problem, or the one that stops everything."""
        if not self.problem or (problem.stop and not self.problem.stop):
            self.problem = problem

    def _step(self, written: int = 0, checked: int = 0) -> None:
        self.checked += checked
        self.written = max(self.written + written, self.checked)
        if self.written < self.total:
            self.progress("Writing questions", self.written, self.total)
        else:
            self.progress("Checking answers", self.checked, self.total)

    async def _write_and_run(self, topics: list[_Topic]) -> dict[int, Question]:
        listed = "\n".join(f"{n}. {json.dumps(t.model_dump(exclude={'requirement_ids'}) | {'size': SIZES[t.difficulty], 'tests': self._requirements(t)}, ensure_ascii=False)}"
                           for n, t in enumerate(topics, 1))
        prompt = f"{_brief(self.job, 5000)}\n\n{document(listed, 'topics')}"
        drafts = _by_number((await self.llm.ask(WRITE, prompt, _Drafts)).questions)
        passed, wrong = await self._run(topics, drafts)
        if wrong:
            errors = "\n\n".join(f"Number {n}\nError: {reason}\n{drafts[n].model_dump_json() if n in drafts else ''}"
                                 for n, reason in wrong.items())
            try:
                answer = await self.llm.ask(WRITE + FIX, f"{prompt}\n\n{document(errors, 'questions with an error')}", _Drafts)
            except Problem as exc:  # keep the ones that were right the first time
                self._note(exc)
            else:
                fixed = {n: d for n, d in _by_number(answer.questions).items() if n in wrong}
                better, still = await self._run(topics, fixed, list(wrong))
                passed |= better
                wrong = {n: still[n] for n in still}
            self.failed += [(topics[n - 1], reason) for n, reason in wrong.items() if n not in passed]
        return passed

    async def _run(self, topics: list[_Topic], drafts: dict[int, _Draft],
                   numbers: list[int] | None = None) -> tuple[dict[int, Question], dict[int, str]]:
        passed, wrong = {}, {}
        for number in numbers or range(1, len(topics) + 1):
            topic, draft = topics[number - 1], drafts.get(number)
            fault = _fault(topic, draft) if draft else "This question was missing."
            if not fault:
                question = _question(topic, draft)
                if question.code:
                    result = await run_code(question.language, question.setup, question.code, question.check)
                    question.output = result.output
                    question.tested = "tested" if result.state == "passed" else "not_tested"
                    question.test_note = result.error if result.state == "not_run" else ""
                    fault = result.error if result.state == "failed" else ""
            if fault:
                wrong[number] = fault
            else:
                passed[number] = question
        return passed, wrong

    async def _review(self, topics: list[_Topic], questions: dict[int, Question]) -> None:
        shown = []
        for number, q in questions.items():
            fields = {"round": q.round, "question": q.question, "setup": q.setup, "hint": q.hint, "answer": q.answer,
                      "code": q.code, "check": q.check, "points": "\n".join(f"- {p}" for p in q.points)}
            if q.code:
                fields["real output"] = q.output or "(the code printed nothing)"
                if q.tested == "not_tested":
                    fields["real output"] = f"(the code was not run: {q.test_note})"
            shown.append(f"NUMBER {number}\n" + "\n".join(f"{name.upper()}:\n{text}" for name, text in fields.items() if text))
        prompt = f"{_brief(self.job, 5000)}\n\n{document('\n\n'.join(shown), 'questions to check')}"
        verdicts = {v.number: v for v in (await self.llm.ask(REVIEW, prompt, _Review)).verdicts}
        for number, question in questions.items():
            verdict = verdicts.get(number)
            twin = next((q for q in [*self.existing, *self.accepted] if _repeats(question, q)), None)
            if not verdict or verdict.verdict == "reject":
                reason = verdict.reason if verdict else "It was not reviewed."
                log.info("rejected a %s question: %s", question.round, reason)
                self.failed.append((topics[number - 1], reason))
            elif twin:
                self.failed.append((topics[number - 1], f"It repeats this question: {twin.question}"))
            else:
                self.accepted.append(question.model_copy(update={"difficulty": verdict.difficulty}))

    def _requirements(self, topic: _Topic) -> list[str]:
        return [r.text for r in self.job.details.requirements if r.id in topic.requirement_ids]


def _batches(topics: list[_Topic]) -> list[list[_Topic]]:
    """Topics of one round together, at most BATCH of them, in parts of about the same size."""
    batches = []
    for name in ROUNDS:
        same = [t for t in topics if t.round == name]
        parts = math.ceil(len(same) / BATCH)
        batches += [same[i::parts] for i in range(parts)]
    return batches


def _replacements(failed: list[tuple[_Topic, str]], spares: list[_Topic], musts: set[str]) -> list[_Topic]:
    """A spare topic of the same round, if no must requirement is lost by it. Otherwise the same topic again."""
    left, result = list(spares), []
    for topic, reason in failed:
        needed = musts & set(topic.requirement_ids)
        spare = next((s for s in left if s.round == topic.round and needed <= set(s.requirement_ids)), None)
        if spare:
            left.remove(spare)
            result.append(spare)
        elif reason:
            focus = f"{topic.focus} An earlier question on this was rejected, write a different one. Reason: {reason[:600]}"
            result.append(topic.model_copy(update={"focus": focus}))
        else:
            result.append(topic)
    return result


def _by_number(drafts: list[_Draft]) -> dict[int, _Draft]:
    return {d.number: d for d in reversed(drafts)}


def _fault(topic: _Topic, draft: _Draft) -> str:
    """What is wrong with a draft, as far as it shows without running or understanding it."""
    points = [p for p in draft.points if p.strip()]
    if not (draft.question.strip() and draft.answer.strip() and draft.hint.strip()):
        return "The question, hint or answer is empty."
    if not 3 <= len(points) <= 5 or len({p.strip().lower() for p in points}) < len(points):
        return "Give 3 to 5 different points."
    if any(len(p) > 250 for p in points):
        return "A point is too long. Each is one short, checkable statement."
    if draft.code.strip() and not draft.language:
        return "There is code, but no language."
    if draft.code.strip() and draft.language == "python" and not _has_assert(draft.check):
        return "`check` needs assert statements that test the solution."
    if topic.round == "behavioural" and not all(part in draft.answer for part in ("Situation", "Task", "Action", "Result")):
        return "The answer needs the parts Situation, Task, Action and Result."
    if topic.round in ("behavioural", "hiring_manager") and "[" not in draft.answer:
        return "The answer must be a frame with places to fill in, in [square brackets]."
    return ""


def _has_assert(check: str) -> bool:
    try:
        return any(isinstance(node, ast.Assert) for node in ast.walk(ast.parse(check)))
    except SyntaxError:
        return True  # running it gives a better error


def _question(topic: _Topic, draft: _Draft) -> Question:
    code = draft.code.strip()
    return Question(
        asked=getattr(topic, "asked", ""), round=topic.round, topic=topic.topic, difficulty=topic.difficulty, requirement_ids=topic.requirement_ids,
        question=draft.question.strip(), language=draft.language, setup=draft.setup.strip(), code=code,
        check=draft.check.strip() if code and draft.language == "python" else "", hint=draft.hint.strip(),
        answer=draft.answer.strip(), points=[p.strip() for p in draft.points if p.strip()],
    )


def _same(one: str, other: str, limit: float) -> bool:
    return fuzz.token_sort_ratio(one.lower(), other.lower()) >= limit


def _repeats(one: Question, other: Question) -> bool:
    return _same(one.question, other.question, 80) or (
        one.round == other.round and _same(one.topic, other.topic, 88) and _same(one.question, other.question, 55))


def _brief(job: Job, limit: int) -> str:
    """The job for a prompt, with at most `limit` characters of the description."""
    details = job.details
    facts = "\n".join(f"{name}: {fact.value}" for name, fact in (
        ("company", details.company), ("role", details.role), ("experience", details.experience)) if fact.value)
    needs = "\n".join(f"{r.id} ({r.kind}): {r.text}" for r in details.requirements)
    return "\n".join((document(f"{facts}\n\nRequirements\n{needs}", "job details"),
                      document(job.source.text[:limit], "job description")))
