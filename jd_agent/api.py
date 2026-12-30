"""Web server for the page. It listens on this computer only."""

from __future__ import annotations

import asyncio
import logging
import re
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import FastAPI, File, HTTPException, Query, Request, Response, UploadFile
from fastapi import Path as PathParam
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import Field, StringConstraints, field_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send
from starlette.types import Message as Event

from . import __version__, export, extract, invite, practice, questions, reader, research, resume, try_code
from .config import Settings
from .gmail import Gmail
from .llm import LLM, Claude
from .mailbox import Mailbox
from .models import (
    FACTS,
    ROUNDS,
    Fact,
    Id,
    Job,
    Mark,
    Message,
    Practice,
    Problem,
    Question,
    Requirement,
    Resume,
    Round,
    Source,
    Strict,
    Task,
)
from .store import Store
from .tasks import Progress, Tasks

log = logging.getLogger(__name__)
STATIC = Path(__file__).parent / "static"
Kind = Literal["details", "questions", "research", "resume", "message"]
Text = Annotated[str, Field(max_length=300)]
Into = Annotated[str, Query(pattern=r"^[A-Za-z0-9_-]{0,64}$")]  # the job that a text is added to, empty for a new job


class NewText(Strict):
    text: str = Field(max_length=200_000)
    title: Text = ""


class NewGmail(Strict):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")


class RequirementEdit(Strict):
    id: str = Field("", max_length=8)  # empty for a new one
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    kind: Literal["must", "nice", "duty"] = "must"


class JobEdit(Strict):
    """Only the fields that are sent are changed."""

    separate: bool | None = None  # true: not the same as another job of this company
    facts: dict[Literal["company", "role", "location", "work_mode", "experience", "salary"], Text] | None = None
    requirements: list[RequirementEdit] | None = Field(None, max_length=60)
    requirements_version: int | None = None  # the version the page showed when editing began


class InterviewEdit(Strict):
    """Only the fields that are sent are changed."""

    round: Round | Literal[""] = ""
    on: date | None = None
    time: str = Field("", pattern=r"^(([01]\d|2[0-3]):[0-5]\d)?$")
    result: Literal["", "waiting", "passed", "rejected"] = ""
    notes: str = Field("", max_length=5000)

    @field_validator("on")
    @classmethod
    def plausible(cls, value: date | None) -> date | None:
        if value and not 2000 <= value.year <= 2100:
            raise ValueError("Enter the year with four digits, for example 2027.")
        return value


class Decision(Strict):
    take: bool


class Merge(Strict):
    into: Id


class OwnQuestions(Strict):
    round: Round
    questions: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=1000)]] = Field(min_length=1, max_length=20)


class NewQuestions(Strict):
    rounds: list[Round] = Field(min_length=1, max_length=len(ROUNDS))
    count: Literal[10, 20, 30, 50] = 30
    replace: bool = False


class MarkBody(Strict):
    mark: Mark


class Answer(Strict):
    answer: str = Field(max_length=20_000)


class Draft(Strict):
    answer: str = Field(max_length=20_000)


def change_requirements(job: Job, wanted: list[RequirementEdit]) -> bool:
    """Replace the requirements. Questions refer to the ids, so kept ones keep theirs and an id is never used again."""
    before = job.details.requirements
    old = {r.id: r for r in before}
    number = max([job.last_requirement, *(int(m[1]) for r in before if (m := re.fullmatch(r"R(\d+)", r.id)))])
    changed: list[Requirement] = []
    for item in wanted:
        same = old.pop(item.id, None)  # pop: an id that is sent twice becomes a new one
        if not same:
            number += 1
        changed.append(Requirement(id=same.id if same else f"R{number}", text=item.text, kind=item.kind,
                                   quote=same.quote if same and same.text == item.text else ""))
    if changed == before:
        return False
    job.details.requirements, job.last_requirement = changed, number
    job.requirements_version += 1
    return True


def _result(written: int, wanted: int, problem: Problem | None, job: Job, asked: list[Question]) -> str:
    """What the user should know about finished questions."""
    why = f"The others are missing because of this problem: {problem}" if problem else "The others did not pass the checks."
    notes = [f"{written} of {wanted} questions were written. {why}"] if written < wanted else []
    covered = {i for q in asked for i in q.requirement_ids}
    if missing := [r.text for r in job.details.requirements if r.kind == "must" and r.id not in covered]:
        notes.append(f"No question covers: {'; '.join(missing)}.")
    return " ".join(notes)


class BodyLimit:
    """Stops reading a request at the limit. The Content-Length header can be missing or wrong."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        size = 0

        async def limited() -> Event:
            nonlocal size
            message = await receive()
            size += len(message.get("body", b""))
            if size > reader.MAX_BYTES + 100_000:  # the form around a file needs some space
                raise HTTPException(413, "The file is larger than 10 MB.")
            return message

        await self.app(scope, limited if scope["type"] == "http" else receive, send)


def create_app(settings: Settings | None = None, llm: LLM | None = None, gmail: Mailbox | None = None) -> FastAPI:
    settings = settings or Settings()
    settings.make_home()
    store = Store(settings.database)
    store.stop_running_tasks()
    tasks = Tasks(store)
    model = llm or Claude(settings.model, settings.timeout, settings.parallel)
    # Work that the user watches has its own places, so that it doesn't wait behind 30 questions.
    quick = llm or Claude(settings.model, settings.timeout, 2)
    mail = gmail or Mailbox(Gmail(settings), lambda: getattr(model, "path", None))

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        checking = asyncio.create_task(mail.check())
        yield
        checking.cancel()
        await asyncio.gather(checking, return_exceptions=True)
        await tasks.close()
        store.close()

    app = FastAPI(title="JD Agent", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.store, app.state.tasks = store, tasks

    app.add_middleware(BodyLimit)

    @app.middleware("http")
    async def protect(request: Request, call_next):
        # The page has no password, so requests that another website or local app's page makes are refused.
        # Browsers always send one of these headers with them.
        if request.url.path.startswith("/api"):
            origin = request.headers.get("origin")
            foreign = origin is not None and origin != f"{request.url.scheme}://{request.headers.get('host')}"
            if foreign or request.headers.get("sec-fetch-site", "none") not in ("same-origin", "none"):
                return JSONResponse({"detail": "This request came from another page."}, 403)
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store" if request.url.path.startswith("/api") else "no-cache"
        return response

    # Added last, so it runs first.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "[::1]"])

    @app.exception_handler(Problem)
    async def problem(_: Request, exc: Problem) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, 409)

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
        # Without the input, which can be large or impossible to send back.
        return JSONResponse({"detail": [{"loc": e["loc"], "msg": e["msg"].removeprefix("Value error, ")} for e in exc.errors()]}, 422)

    # Helpers

    def get_job(job_id: str) -> Job:
        job = store.job(job_id)
        if not job:
            raise HTTPException(404, "This job doesn't exist any more.")
        return job

    def ready(job_id: str) -> Job:
        """A job whose details have been read."""
        job = get_job(job_id)
        if "details" in tasks.running(job_id):
            raise Problem("Wait until the details have been read.")
        if not job.details:
            raise Problem("Read the details of this job first.")
        return job

    def similar(job: Job) -> list[dict]:
        """Older jobs of the company that this new one names, because a second email is often about the same job."""
        if job.separate:
            return []
        newest_first = store.jobs()
        older = newest_first[[other.id for other in newest_first].index(job.id) + 1:]
        return [{"id": other.id, "title": other.title} for other in invite.about(job.source, older)]

    def view(job_id: str) -> dict:
        job, asked, attempts = get_job(job_id), store.questions(job_id), store.attempts(job_id)
        found, match = store.research(job_id), store.match(job_id)
        return {
            "job": job.model_dump(mode="json"), "title": job.title,
            "questions": [q.model_dump(mode="json") for q in asked],
            "attempts": [a.model_dump(mode="json") for a in attempts],
            "practice_order": practice.order(asked, attempts),
            "research": found.model_dump(mode="json") if found else None,
            "match": match.model_dump(mode="json") if match else None,
            "tasks": [t.model_dump(mode="json") for t in tasks.current(job_id)],
            "practice": session.model_dump(mode="json") if (session := store.practice(job_id)) else None,
            "drafts": store.drafts(job_id),
            "similar": similar(job) if not asked else [],
        }

    def brief(job: Job) -> dict:
        """What the list of jobs shows: the same shape as `view`, without the long texts."""
        found, match = store.research(job.id), store.match(job.id)
        return {
            "job": job.model_dump(mode="json", include={
                "id": True, "interview_date": True, "next_interview": True, "closed": True, "interviews": {"__all__": {"id", "round", "on", "time", "result"}},
                "details": {**{name: {"value"} for name in FACTS}, "requirements": {"__all__": {"id"}}}}),
            "questions": [q.model_dump(mode="json", include={"id", "round", "mark", "requirement_ids", "question"}) for q in store.questions(job.id)],
            "research": found.model_dump(mode="json", include={"findings": {"__all__": {"kind"}}}) if found else None,
            "match": match.model_dump(mode="json", include={"matches": {"__all__": {"requirement_id", "status"}}}) if match else None,
            "tasks": [t.model_dump(mode="json") for t in tasks.current(job.id)],
        }

    def read_details(job: Job) -> Task:
        async def work(progress: Progress) -> None:
            details = await extract.extract(job.source, quick, progress)
            fresh = store.job(job.id)  # it may have been edited or deleted meanwhile
            if not fresh:
                return
            for name in FACTS:  # what the user typed stays
                old = getattr(fresh.details, name) if fresh.details else None
                if old and old.by == "you":
                    setattr(details, name, old)
            store.save_job(fresh.model_copy(update={"details": details, "requirements_version": fresh.requirements_version + 1}))
            store.clear_matches(job.id)

        return tasks.start(job.id, "details", work)

    def add_message(job: Job, source: Source) -> None:
        """Keep a later email with its job, and look for an interview date in it."""
        message = Message(source=source)

        async def work(progress: Progress) -> str:
            found = await invite.find_interviews(source, quick, progress, date.today())
            if fresh := store.job(job.id):
                for saved in fresh.messages:
                    if saved.id == message.id:
                        saved.found = found
                store.save_job(fresh)
            return "" if found else "The text was added to this job. It has no interview date."

        if "message" in tasks.running(job.id):
            raise Problem("Another text is being read for this job. Wait a moment, then try again.")
        job.messages.append(message)
        store.save_job(job)
        tasks.start(job.id, "message", work)

    def add_job(source: Source, into: str = "") -> dict:
        if into:
            add_message(get_job(into), source)
            return view(into)
        job = Job(source=source)
        store.save_job(job)
        read_details(job)
        return view(job.id)

    async def uploaded(file: UploadFile) -> tuple[str, bytes]:
        data = await file.read(reader.MAX_BYTES + 1)
        if len(data) > reader.MAX_BYTES:
            raise HTTPException(413, "The file is larger than 10 MB.")
        return Path(file.filename or "file").name[:200], data

    # The app

    @app.get("/healthz")
    async def health() -> dict:
        return {"status": "ok", "app": "jd-agent", "version": __version__}

    @app.get("/api/state")
    async def state(check: bool = False) -> dict:
        if check:
            await mail.check()
        saved = store.resume()
        return {
            "version": __version__, "rounds": ROUNDS, "model": settings.model,
            "claude": await model.status(),
            "gmail": mail.status(),
            "backup": store.last_backup(),
            "resume": {"name": saved.name, "added_at": saved.added_at, "characters": len(saved.text)} if saved else None,
        }

    # Jobs

    @app.get("/api/jobs")
    async def list_jobs() -> list[dict]:
        rows = []
        for job in store.jobs():
            details = job.details
            rows.append({
                "id": job.id, "title": job.title, "created_at": job.created_at, "source": job.source.kind,
                "company": details.company.value if details else "", "role": details.role.value if details else "",
                "location": details.location.value if details else "",
                "interview_date": job.interview_date.isoformat() if job.interview_date else None,
                "view": brief(job),
            })
        return rows

    @app.post("/api/jobs/text", status_code=201)
    async def add_text(body: NewText, into: Into = "") -> dict:
        return add_job(reader.read_paste(body.text, body.title), into)

    @app.post("/api/jobs/file", status_code=201)
    async def add_file(file: Annotated[UploadFile, File()], into: Into = "") -> dict:
        return add_job(await asyncio.to_thread(reader.read_apart, "file", *await uploaded(file)), into)

    @app.post("/api/jobs/gmail", status_code=201)
    async def add_gmail(body: NewGmail, into: Into = "") -> dict:
        return add_job(await mail.read(body.id), into)

    @app.post("/api/jobs/{job_id}/merge")
    async def merge(job_id: str, body: Merge) -> dict:
        """Move the text of a new job to the job it is about. The new one is deleted."""
        extra, job = get_job(job_id), get_job(body.into)
        if body.into == job_id or store.questions(job_id) or extra.messages or extra.interviews:
            raise Problem("Only a new job without questions and interviews can be added to another one.")
        add_message(job, extra.source)
        await tasks.cancel(job_id)
        store.delete_job(job_id)
        return view(body.into)

    @app.get("/api/jobs/{job_id}")
    async def show(job_id: str) -> dict:
        return view(job_id)

    @app.patch("/api/jobs/{job_id}")
    async def edit(job_id: str, body: JobEdit) -> dict:
        editing = body.facts is not None or body.requirements is not None
        job = ready(job_id) if editing else get_job(job_id)
        if body.separate is not None:
            job.separate = body.separate
        for name, value in (body.facts or {}).items():
            if value.strip() != getattr(job.details, name).value:
                setattr(job.details, name, Fact(value=value.strip(), by="you"))
        if body.requirements is not None:
            if body.requirements_version not in (None, job.requirements_version):
                raise Problem("The requirements were changed in another tab. Reload this page, then edit them again.")
            if change_requirements(job, body.requirements):
                store.clear_matches(job_id)
        store.save_job(job)
        return view(job_id)

    @app.delete("/api/jobs/{job_id}", status_code=204)
    async def delete(job_id: str) -> None:
        await tasks.cancel(job_id)
        if not store.delete_job(job_id):
            raise HTTPException(404, "This job doesn't exist any more.")

    # Interviews

    def find(items: list, item_id: str, name: str):
        for item in items:
            if item.id == item_id:
                return item
        raise HTTPException(404, f"This {name} doesn't exist any more.")

    @app.post("/api/jobs/{job_id}/interviews", status_code=201)
    async def add_interview(job_id: str, body: InterviewEdit) -> dict:
        job = get_job(job_id)
        if len(job.interviews) >= 30:
            raise Problem("A job can have at most 30 interviews.")
        job.add_interview(**body.model_dump())
        store.save_job(job)
        return view(job_id)

    @app.patch("/api/jobs/{job_id}/interviews/{interview_id}")
    async def edit_interview(job_id: str, interview_id: str, body: InterviewEdit) -> dict:
        job = get_job(job_id)
        interview = find(job.interviews, interview_id, "interview")
        for name in body.model_fields_set:
            setattr(interview, name, getattr(body, name))
        job.sort_interviews()
        store.save_job(job)
        return view(job_id)

    @app.delete("/api/jobs/{job_id}/interviews/{interview_id}")
    async def delete_interview(job_id: str, interview_id: str) -> dict:
        job = get_job(job_id)
        job.interviews.remove(find(job.interviews, interview_id, "interview"))
        store.save_job(job)
        return view(job_id)

    @app.post("/api/jobs/{job_id}/messages/{message_id}/found/{number}")
    async def decide(job_id: str, message_id: str, number: Annotated[int, PathParam(ge=0)], body: Decision) -> dict:
        """Take over an interview that was found in a message, or ignore it."""
        job = get_job(job_id)
        message = find(job.messages, message_id, "text")
        if number >= len(message.found):
            raise HTTPException(404, "This suggestion doesn't exist any more.")
        if body.take:
            invite.use(job, message, number)
        else:
            message.found.pop(number)
        job.sort_interviews()
        store.save_job(job)
        return view(job_id)

    @app.delete("/api/jobs/{job_id}/messages/{message_id}")
    async def delete_message(job_id: str, message_id: str) -> dict:
        job = get_job(job_id)
        job.messages.remove(find(job.messages, message_id, "text"))
        store.save_job(job)
        return view(job_id)

    # Long work. Each call returns at once; the page follows the progress in `tasks`.

    @app.post("/api/jobs/{job_id}/details", status_code=202)
    async def again(job_id: str) -> dict:
        job = get_job(job_id)
        if store.questions(job_id) or "questions" in tasks.running(job_id):
            raise Problem("The questions refer to these details. Correct single details by hand, or add the job again.")
        read_details(job)
        return view(job_id)

    @app.post("/api/jobs/{job_id}/questions", status_code=202)
    async def ask(job_id: str, body: NewQuestions) -> dict:
        job = ready(job_id)

        async def work(progress: Progress) -> str:
            existing = [] if body.replace else store.questions(job_id)
            new, problem = await questions.write_questions(job, body.rounds, body.count, model, progress, existing, store.research(job_id))
            if not (fresh := store.job(job_id)):
                return ""
            store.add_questions(job_id, new, body.replace)
            return _result(len(new), body.count, problem, fresh, store.questions(job_id))

        tasks.start(job_id, "questions", work)
        return view(job_id)

    @app.post("/api/jobs/{job_id}/research", status_code=202)
    async def look_up(job_id: str) -> dict:
        details = ready(job_id).details
        if not details.company.value:
            raise Problem("The company is not known. Enter it in the details first.")

        async def work(progress: Progress) -> None:
            found = await research.research(details.company.value, details.role.value, model, progress)
            if store.job(job_id):
                store.save_extra(job_id, found.model_copy(update={"company": details.company.value}))

        tasks.start(job_id, "research", work)
        return view(job_id)

    @app.post("/api/jobs/{job_id}/resume", status_code=202)
    async def match(job_id: str) -> dict:
        job, saved = ready(job_id), store.resume()
        if not saved:
            raise Problem("Add your resume first.")
        if not job.details.requirements:
            raise Problem("This job has no requirements to compare with. Add them in the details first.")

        async def work(progress: Progress) -> None:
            result = await resume.match_resume(job, saved, model, progress)
            if store.resume() != saved or not (fresh := store.job(job_id)) or fresh.details.requirements != job.details.requirements:
                raise Problem("The resume or the requirements changed meanwhile. Compare again.")
            store.save_extra(job_id, result)

        tasks.start(job_id, "resume", work)
        return view(job_id)

    @app.post("/api/jobs/{job_id}/cancel/{kind}")
    async def cancel(job_id: str, kind: Kind) -> dict:
        await tasks.cancel(job_id, kind)
        return view(job_id)

    # Questions and practice

    def write_answers(job_id: str) -> None:
        async def work(progress: Progress) -> str:
            open_ones = [q for q in store.questions(job_id) if q.asked and not q.answer]
            done, problem = await questions.answer_questions(ready(job_id), open_ones, model, progress)
            for question in done:
                store.answer_question(question)
            if len(done) == len(open_ones):
                return "The answers to the questions you were asked are ready."
            why = problem or "The others did not pass the checks."
            return f"{len(done)} of {len(open_ones)} answers were written. {why}"

        tasks.start(job_id, "questions", work)

    @app.post("/api/jobs/{job_id}/questions/own", status_code=201)
    async def add_own(job_id: str, body: OwnQuestions) -> dict:
        """Questions that the user was really asked. They are saved at once, and Claude writes the answers after that."""
        ready(job_id)
        known = {" ".join(q.asked.lower().split()) for q in store.questions(job_id)}
        new = {" ".join(text.lower().split()): text for text in body.questions}
        store.add_questions(job_id, [Question(round=body.round, topic="Asked in an interview", difficulty="medium", question=text, asked=text, answer="", points=[])
                                     for key, text in new.items() if key not in known])
        if "questions" not in tasks.running(job_id) and set(new) - known:
            write_answers(job_id)
        return view(job_id)

    @app.post("/api/jobs/{job_id}/questions/answers", status_code=202)
    async def answers(job_id: str) -> dict:
        ready(job_id)
        write_answers(job_id)
        return view(job_id)

    def get_question(question_id: str) -> tuple[str, Question]:
        found = store.question(question_id)
        if not found:
            raise HTTPException(404, "This question doesn't exist any more.")
        return found

    @app.put("/api/questions/{question_id}/mark")
    async def mark(question_id: str, body: MarkBody) -> dict:
        job_id, _ = get_question(question_id)
        store.set_mark(question_id, body.mark)
        return view(job_id)

    @app.delete("/api/questions/{question_id}")
    async def remove(question_id: str) -> dict:
        job_id, _ = get_question(question_id)
        store.delete_question(question_id)
        return view(job_id)

    @app.post("/api/questions/{question_id}/answer")
    async def answer(question_id: str, body: Answer) -> dict:
        job_id, question = get_question(question_id)
        run = await try_code.try_code(question, body.answer) if question.language and body.answer.strip() else None
        attempt = await practice.grade(question, body.answer, quick, None if run and try_code.is_explanation(run, question.language, body.answer) else run)
        get_question(question_id)  # it can be deleted while Claude reads the answer
        store.add_attempt(attempt)
        return {"attempt": attempt.model_dump(mode="json"), **view(job_id)}

    @app.post("/api/questions/{question_id}/run")
    async def run(question_id: str, body: Draft) -> dict:
        _, question = get_question(question_id)
        if not question.language:
            raise Problem("This question has no code.")
        if not body.answer.strip():
            raise Problem("Write some code first.")
        return (await try_code.try_code(question, body.answer)).model_dump(mode="json")

    # Kept without an answer: the page saves these while the user works.

    @app.put("/api/questions/{question_id}/draft", status_code=204)
    async def save_draft(question_id: str, body: Draft) -> None:
        get_question(question_id)
        store.save_draft(question_id, body.answer)

    @app.put("/api/jobs/{job_id}/practice", status_code=204)
    async def save_practice(job_id: str, body: Practice) -> None:
        get_job(job_id)
        store.save_extra(job_id, body)

    # Resume and Gmail

    @app.get("/api/resume")
    async def show_resume() -> dict:
        saved = store.resume()
        if not saved:
            raise HTTPException(404, "No resume has been added.")
        return saved.model_dump(mode="json")

    @app.put("/api/resume")
    async def save_resume(file: Annotated[UploadFile, File()]) -> dict:
        name, data = await uploaded(file)
        source = await asyncio.to_thread(reader.read_apart, "file", name, data)
        store.save_resume(Resume(name=name, text=source.text))
        return await state()

    @app.delete("/api/resume")
    async def delete_resume() -> dict:
        store.save_resume(None)
        return await state()

    @app.get("/api/gmail")
    async def emails(days: Annotated[int, Query(ge=1, le=365)] = 30) -> list[dict]:
        return [m.model_dump(mode="json") for m in await mail.list_jobs(days)]

    # Export

    @app.get("/api/jobs/{job_id}/export.{kind}")
    async def download(job_id: str, kind: Literal["md", "pdf"]) -> Response:
        job = ready(job_id)
        parts = (job, store.questions(job_id), store.research(job_id), store.match(job_id))
        if kind == "md":
            content, media = export.to_markdown(*parts).encode(), "text/markdown; charset=utf-8"
        else:
            content, media = await asyncio.to_thread(export.to_pdf, *parts), "application/pdf"
        name = " ".join(re.sub(r"[^\w ()+-]+", " ", job.title).split())[:100] or "job"
        plain = name.encode("ascii", "ignore").decode().strip() or "job"
        return Response(content, media_type=media, headers={
            "Content-Disposition": f"attachment; filename=\"{plain}.{kind}\"; filename*=UTF-8''{quote(name)}.{kind}"})

    @app.get("/", include_in_schema=False)
    async def page() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
