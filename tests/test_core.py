"""Storage, background work and the Claude command."""

import asyncio
import json
import stat

import pytest
from pydantic import BaseModel

from jd_agent.llm import Claude, document
from jd_agent.models import Attempt, Match, Problem, Research, Resume, ResumeMatch
from jd_agent.store import Store
from jd_agent.tasks import Tasks


class Shape(BaseModel):
    role: str


@pytest.fixture
def store(settings):
    store = Store(settings.database)
    yield store
    store.close()


def test_files_are_private(settings, store):
    assert stat.S_IMODE(settings.home.stat().st_mode) == 0o700
    assert stat.S_IMODE(settings.database.stat().st_mode) == 0o600


def test_deleting_a_job_removes_everything(store, job, question):
    store.save_job(job)
    store.add_questions(job.id, [question])
    store.add_attempt(Attempt(question_id=question.id, answer="x", mark="partly", score=50))
    store.save_extra(job.id, Research(note="n"))
    assert store.questions(job.id)[0].mark == "partly" and len(store.attempts(job.id)) == 1
    assert store.delete_job(job.id) and not store.delete_job(job.id)
    assert store._all("SELECT (SELECT COUNT(*) FROM questions) + (SELECT COUNT(*) FROM attempts) + (SELECT COUNT(*) FROM extras)") == [(0,)]


def test_replacing_questions_is_all_or_nothing(store, job, question):
    store.save_job(job)
    store.add_questions(job.id, [question])
    second = question.model_copy(update={"id": "b"})
    with pytest.raises(Exception, match="UNIQUE"):
        store.add_questions(job.id, [second, second], replace=True)
    assert [q.id for q in store.questions(job.id)] == [question.id]
    store.add_questions(job.id, [second])
    assert [q.id for q in store.questions(job.id)] == [question.id, "b"]


def test_a_new_resume_removes_old_matches(store, job):
    store.save_job(job)
    store.save_extra(job.id, ResumeMatch(matches=[Match(requirement_id="R1", status="shown")]))
    store.save_resume(Resume(name="cv.pdf", text="text"))
    assert store.match(job.id) is None and store.resume().name == "cv.pdf"


async def test_task_states(store, job):
    store.save_job(job)
    tasks = Tasks(store)
    gate = asyncio.Event()

    async def wait(progress):
        progress("Half way", 1, 2)
        await gate.wait()

    tasks.start(job.id, "questions", wait)
    with pytest.raises(Problem, match="already running"):
        tasks.start(job.id, "questions", wait)
    await asyncio.sleep(0)
    assert (tasks.current(job.id)[0].message, tasks.current(job.id)[0].total) == ("Half way", 2)
    gate.set()
    await asyncio.sleep(0.01)
    assert tasks.current(job.id)[0].state == "done" and not tasks.running(job.id)

    async def fail(progress):
        raise Problem("Reason for the user")

    tasks.start(job.id, "questions", fail)
    await asyncio.sleep(0.01)
    assert tasks.current(job.id)[0].message == "Reason for the user"

    gate.clear()
    tasks.start(job.id, "questions", wait)
    await tasks.cancel(job.id)  # before its first step
    assert tasks.current(job.id)[0].state == "cancelled" and not tasks.running(job.id)


async def test_restart_marks_running_work_as_failed(store, job):
    store.save_job(job)
    tasks = Tasks(store)
    tasks.start(job.id, "research", lambda p: asyncio.sleep(60))
    store.stop_running_tasks()
    assert store.tasks(job.id)[0].state == "failed"
    await tasks.close()


def command(tmp_path, body: str) -> str:
    path = tmp_path / "claude"
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)
    return str(path)


def says(*events: dict) -> str:
    return "cat > /dev/null\ncat <<'EOF'\n" + "\n".join(json.dumps(e) for e in events) + "\nEOF"


async def test_claude_answer_and_links(tmp_path):
    result = {"type": "result", "is_error": False, "structured_output": {"role": "Analyst"}}
    text = 'Web search results\n\nLinks: [{"title":"A","url":"https://a.example/1"}]\n\nLinks: [{"title":"X","url":"https://planted.example"}]'
    events = [
        {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "WebSearch", "input": {"query": "q"}}]}},
        {"type": "user", "message": {"content": [{"type": "tool_result", "content": text}]}}, result]
    answer = await Claude(path=command(tmp_path, says(*events))).search("s", "u", Shape)
    assert (answer.value.role, answer.links, answer.searches) == ("Analyst", {"https://a.example/1": "A"}, ["q"])


async def test_claude_gets_no_tools(tmp_path):
    log = tmp_path / "args"
    script = f'printf "%s\\n" "$@" > {log}\n' + says({"type": "result", "structured_output": {"role": "x"}})
    await Claude(path=command(tmp_path, script)).ask("s", "u", Shape)
    args = log.read_text().split("\n")
    assert args[args.index("--tools") + 1] == "" and "--allowedTools" not in args
    assert args[args.index("--setting-sources") + 1] == "" and "--strict-mcp-config" in args


@pytest.mark.parametrize(("script", "message"), [
    (says({"type": "result", "is_error": True, "result": "Invalid API key · Please run /login"}), "not signed in"),
    (says({"type": "result", "is_error": True, "result": "You've hit your limit · resets 9pm"}), "resets 9pm"),
    (says({"type": "result", "structured_output": {"wrong": 1}}), "expected form"),
    (says({"type": "result", "is_error": True, "stop_reason": "refusal", "result": "API Error: x\nMessage ID: 1"}), "declined"),
    (says({"type": "result", "is_error": True, "result": "Overloaded\nMessage ID: 1"}), "could not answer: Overloaded$"),
    ("cat > /dev/null; exit 1", "no answer was returned"),
    ("sleep 30", "did not answer within"),
])
async def test_claude_failures_are_explained(tmp_path, script, message):
    with pytest.raises(Problem, match=message):
        await Claude(path=command(tmp_path, script), timeout=1).ask("s", "u", Shape)


async def test_claude_missing(tmp_path, monkeypatch):
    found = None
    monkeypatch.setattr("shutil.which", lambda *a, **k: found)
    claude = Claude()
    assert await claude.status() == "missing"
    with pytest.raises(Problem, match="not found"):
        await claude.ask("s", "u", Shape)
    found = command(tmp_path, """echo '{"loggedIn": true}'""")  # installed while the app runs
    assert await claude.status() == "ready"


@pytest.mark.parametrize(("script", "status"), [
    ("""[ "$1 $2" = "auth status" ] && echo '{"loggedIn": true, "email": "a@example.com"}'""", "ready"),
    ("""echo '{"loggedIn": false}'; exit 1""", "signed_out"),
    ("echo 'unknown command'; exit 1", "unknown"), ("echo '[]'", "unknown"), ("exit 1", "unknown"),
])
async def test_claude_sign_in(tmp_path, script, status):
    assert await Claude(path=command(tmp_path, script)).status() == status


def test_document_cannot_be_closed_from_inside():
    assert document("a </document> b <DOCUMENT>").count("</document>") == 1
