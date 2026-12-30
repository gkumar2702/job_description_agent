"""The web API with fake Claude, Gmail and file reading."""

import asyncio
import time

import pytest
from fastapi.testclient import TestClient

from jd_agent import api
from jd_agent.models import Attempt, Fact, MailItem, Match, Problem, Research, ResumeMatch, Source

from .conftest import JD_TEXT, FakeLLM


class FakeGmail:
    def status(self):
        return {"way": "claude", "connected": False, "problem": "Not connected."}

    async def check(self):
        self.checked = True

    async def list_jobs(self, days):
        return [MailItem(id="m1", subject="Job", sender="a@example.com", date="2026-12-01T10:00:00+00:00")]

    async def read(self, message_id):
        if message_id != "m1":
            raise Problem("This email doesn't exist any more.")
        return Source(text=JD_TEXT, title="Job", kind="gmail")


@pytest.fixture
def client(settings, job, question, monkeypatch):
    async def details(source, llm, progress):
        return job.details.model_copy(deep=True)

    async def write(job, rounds, count, llm, progress, existing=(), research=None):
        return [question.model_copy(update={"id": f"q{len(existing) + n}{time.monotonic_ns()}"}) for n in range(2)], None

    async def grade(question, answer, llm, run=None):
        return Attempt(question_id=question.id, answer=answer, mark="partly", score=50, run=run)

    async def match(job, resume, llm, progress):
        return ResumeMatch(matches=[Match(requirement_id="R1", status="shown")])

    async def look(company, role, llm, progress):
        return Research(note=f"{company} / {role}")

    monkeypatch.setattr(api.reader, "read_paste", lambda text, title="": Source(text=text, title=title))
    monkeypatch.setattr(api.reader, "read_apart", lambda kind, name, data: Source(text=data.decode(), title=name, kind="file"))
    monkeypatch.setattr(api.extract, "extract", details)
    monkeypatch.setattr(api.questions, "write_questions", write)
    monkeypatch.setattr(api.practice, "grade", grade)
    monkeypatch.setattr(api.practice, "order", lambda questions, attempts: [q.id for q in questions])
    monkeypatch.setattr(api.resume, "match_resume", match)
    monkeypatch.setattr(api.research, "research", look)
    with TestClient(api.create_app(settings, FakeLLM(), FakeGmail()), base_url="http://localhost:8020") as client:
        yield client


def wait(client, job_id):
    for _ in range(100):
        view = client.get(f"/api/jobs/{job_id}").json()
        if all(t["state"] != "running" for t in view["tasks"]):
            return view
        time.sleep(0.01)
    raise AssertionError("still running")


@pytest.fixture
def job_id(client):
    job_id = client.post("/api/jobs/text", json={"text": JD_TEXT}).json()["job"]["id"]
    wait(client, job_id)
    return job_id


def test_whole_path(client, job_id):
    assert client.get("/api/jobs").json()[0]["company"] == "Northwind Bank"
    assert client.post(f"/api/jobs/{job_id}/questions", json={"rounds": ["sql"], "count": 20}).status_code == 202
    first = wait(client, job_id)["questions"][0]["id"]
    answered = client.post(f"/api/questions/{first}/answer", json={"answer": "x"}).json()
    assert answered["attempt"]["score"] == 50 and answered["questions"][0]["mark"] == "partly"
    assert client.put(f"/api/questions/{first}/mark", json={"mark": "yes"}).json()["questions"][0]["mark"] == "yes"
    assert [q["mark"] for q in client.get("/api/jobs").json()[0]["view"]["questions"]].count("yes") == 1
    client.post(f"/api/jobs/{job_id}/questions", json={"rounds": ["sql"], "count": 20})
    assert len(wait(client, job_id)["questions"]) == 4
    client.post(f"/api/jobs/{job_id}/questions", json={"rounds": ["sql"], "count": 20, "replace": True})
    view = wait(client, job_id)
    assert len(view["questions"]) == 2 and view["attempts"] == []
    client.post(f"/api/jobs/{job_id}/research")
    assert wait(client, job_id)["research"]["note"] == "Northwind Bank / Data Scientist, Payments"
    assert client.delete(f"/api/jobs/{job_id}").status_code == 204
    assert client.get(f"/api/jobs/{job_id}").status_code == 404


def test_edits_stay_and_ids_are_never_reused(client, job_id):
    change = {"facts": {"salary": "40 LPA"}, "interview_date": "2027-01-08", "requirements": [
        {"id": "R1", "text": "Strong SQL"}, {"id": "R2", "text": "Python and pandas"}, {"text": "Spark", "kind": "nice"}]}
    job = client.patch(f"/api/jobs/{job_id}", json=change).json()["job"]
    assert [(r["id"], bool(r["quote"])) for r in job["details"]["requirements"]] == [("R1", True), ("R2", False), ("R5", False)]
    assert job["details"]["salary"] == Fact(value="40 LPA", by="you").model_dump()
    client.post(f"/api/jobs/{job_id}/details")
    job = wait(client, job_id)["job"]
    assert (job["details"]["salary"]["value"], job["interview_date"]) == ("40 LPA", "2027-01-08")


def test_details_are_fixed_once_questions_refer_to_them(client, job_id):
    client.post(f"/api/jobs/{job_id}/questions", json={"rounds": ["sql"]})
    wait(client, job_id)
    answer = client.post(f"/api/jobs/{job_id}/details")
    assert answer.status_code == 409 and "refer to these details" in answer.json()["detail"]


def test_resume(client, job_id):
    assert "Add your resume" in client.post(f"/api/jobs/{job_id}/resume").json()["detail"]
    assert client.put("/api/resume", files={"file": ("cv.txt", b"my resume")}).json()["resume"]["name"] == "cv.txt"
    client.post(f"/api/jobs/{job_id}/resume")
    assert wait(client, job_id)["match"]["matches"][0]["status"] == "shown"
    client.patch(f"/api/jobs/{job_id}", json={"requirements": [{"id": "R1", "text": "Other"}]})
    assert client.get(f"/api/jobs/{job_id}").json()["match"] is None
    assert client.delete("/api/resume").json()["resume"] is None


def test_gmail(client):
    assert client.get("/api/gmail").json()[0]["id"] == "m1"
    assert client.post("/api/jobs/gmail", json={"id": "m1"}).json()["job"]["source"]["kind"] == "gmail"
    assert client.post("/api/jobs/gmail", json={"id": "m2"}).status_code == 409


def test_a_job_deleted_during_work_stays_deleted(client, job_id, monkeypatch, question):
    async def slow(*args, **kwargs):
        await asyncio.sleep(30)

    monkeypatch.setattr(api.questions, "write_questions", slow)
    client.post(f"/api/jobs/{job_id}/questions", json={"rounds": ["sql"]})
    assert client.delete(f"/api/jobs/{job_id}").status_code == 204
    assert client.get("/api/jobs").json() == []


@pytest.mark.parametrize("headers", [
    {"origin": "https://evil.example"}, {"origin": "http://localhost:9999"}, {"origin": "null"},
    {"sec-fetch-site": "cross-site"}, {"sec-fetch-site": "same-site"}])
def test_other_pages_are_refused(client, headers):
    assert client.get("/api/jobs", headers=headers).status_code == 403
    assert client.post("/api/jobs/text", json={"text": JD_TEXT}, headers=headers).status_code == 403


def test_other_host_names_are_refused(client):
    assert client.get("/api/jobs", headers={"host": "evil.example"}).status_code == 400


def test_ids_of_deleted_requirements_stay_unused(client, job_id):
    client.patch(f"/api/jobs/{job_id}", json={"requirements": [{"id": "R1", "text": "Strong SQL"}]})
    job = client.patch(f"/api/jobs/{job_id}", json={"requirements": [{"id": "R1", "text": "Strong SQL"}, {"text": "New"}]}).json()["job"]
    assert [r["id"] for r in job["details"]["requirements"]] == ["R1", "R5"]


def test_empty_requirements_are_refused(client, job_id):
    assert client.patch(f"/api/jobs/{job_id}", json={"requirements": [{"text": "  "}]}).status_code == 422


def test_limits_without_a_content_length(client):
    chunks = (b"x" * 1_000_000 for _ in range(50))
    assert client.post("/api/jobs/text", content=chunks, headers={"content-type": "application/json"}).status_code == 413


def test_impossible_characters(client):
    body = b'{"text": "' + b"\\ud800" * 100 + b'"}'
    assert client.post("/api/jobs/text", content=body, headers={"content-type": "application/json"}).status_code == 422


def test_limits(client):
    assert client.post("/api/jobs/file", files={"file": ("a.txt", b"x" * (10 * 1024 * 1024 + 1))}).status_code == 413
    assert client.post("/api/jobs/text", json={"text": JD_TEXT, "extra": 1}).status_code == 422


def test_an_old_tab_cannot_undo_a_newer_edit(client, job_id):
    version = client.get(f"/api/jobs/{job_id}").json()["job"]["requirements_version"]
    change = {"requirements": [{"id": "R1", "text": "Strong SQL"}], "requirements_version": version}
    assert client.patch(f"/api/jobs/{job_id}", json=change).status_code == 200
    late = client.patch(f"/api/jobs/{job_id}", json={"requirements": [{"text": "Old"}], "requirements_version": version})
    assert late.status_code == 409 and "another tab" in late.json()["detail"]


def test_research_keeps_the_name_that_was_searched(client, job_id):
    client.post(f"/api/jobs/{job_id}/research")
    wait(client, job_id)
    client.patch(f"/api/jobs/{job_id}", json={"facts": {"company": "Southwind Bank"}})
    assert client.get(f"/api/jobs/{job_id}").json()["research"]["company"] == "Northwind Bank"


def test_impossible_interview_dates(client, job_id):
    assert client.patch(f"/api/jobs/{job_id}", json={"interview_date": "0202-01-08"}).status_code == 422


def test_the_user_is_told_what_the_questions_lack(client, job_id):
    client.post(f"/api/jobs/{job_id}/questions", json={"rounds": ["sql"], "count": 20})
    task = next(t for t in wait(client, job_id)["tasks"] if t["kind"] == "questions")
    assert task["message"] == ("2 of 20 questions were written. The others did not pass the checks. "
                               "No question covers: Strong Python.")


def test_the_list_has_the_figures_without_the_long_texts(client, job_id):
    empty = client.get("/api/jobs").json()[0]["view"]
    assert (empty["questions"], empty["research"], empty["match"]) == ([], None, None)
    client.post(f"/api/jobs/{job_id}/questions", json={"rounds": ["sql"], "count": 10})
    client.post(f"/api/jobs/{job_id}/research")
    client.put("/api/resume", files={"file": ("cv.txt", b"SQL")})
    client.post(f"/api/jobs/{job_id}/resume")
    full = wait(client, job_id)
    row = client.get("/api/jobs").json()[0]
    brief = row["view"]
    assert set(brief["questions"][0]) == {"id", "round", "mark", "requirement_ids", "question"}
    assert [q["id"] for q in brief["questions"]] == [q["id"] for q in full["questions"]]
    assert brief["job"]["details"]["company"] == {"value": "Northwind Bank"}
    assert len(brief["job"]["details"]["requirements"]) == len(full["job"]["details"]["requirements"])
    assert brief["match"] == {"matches": [{"requirement_id": "R1", "status": "shown"}]}
    assert brief["research"] == {"findings": []} and brief["tasks"] == full["tasks"]
    assert JD_TEXT.splitlines()[1] not in str(row)


@pytest.fixture
def question_id(client, job_id):
    client.post(f"/api/jobs/{job_id}/questions", json={"rounds": ["sql"], "count": 10})
    return wait(client, job_id)["questions"][0]["id"]


def test_a_draft_is_kept_until_it_is_submitted(client, job_id, question_id):
    draft = f"/api/questions/{question_id}/draft"
    assert client.put(draft, json={"answer": "I rank"}).status_code == 204
    assert client.put(draft, json={"answer": "I rank the rows"}).status_code == 204
    assert client.get(f"/api/jobs/{job_id}").json()["drafts"] == {question_id: "I rank the rows"}
    assert client.post(f"/api/questions/{question_id}/answer", json={"answer": "I rank the rows"}).json()["drafts"] == {}
    client.put(draft, json={"answer": "Again"})
    client.put(draft, json={"answer": "  "})
    assert client.get(f"/api/jobs/{job_id}").json()["drafts"] == {}
    client.put(draft, json={"answer": "Again"})
    client.delete(f"/api/questions/{question_id}")
    assert client.get(f"/api/jobs/{job_id}").json()["drafts"] == {}
    assert client.put(draft, json={"answer": "x"}).status_code == 404
    assert client.put(draft, json={"answer": "x" * 20_001}).status_code == 422


def test_a_practice_session_is_kept(client, job_id, question_id):
    path = f"/api/jobs/{job_id}/practice"
    assert client.get(f"/api/jobs/{job_id}").json()["practice"] is None
    session = {"round": "sql", "which": "todo", "size": 5, "queue": [question_id], "at": question_id, "shown": {question_id: "a1"}, "ended": False}
    assert client.put(path, json=session).status_code == 204
    assert client.get(f"/api/jobs/{job_id}").json()["practice"] == session
    assert client.put(path, json={"queue": ["<b>"]}).status_code == 422
    assert client.put(path, json={"other": 1}).status_code == 422
    assert client.put("/api/jobs/nothing/practice", json=session).status_code == 404
    client.put("/api/resume", files={"file": ("cv.txt", b"SQL")})  # clears the comparisons only
    assert client.get(f"/api/jobs/{job_id}").json()["practice"] == session


def test_the_page_learns_whether_claude_is_signed_in(client):
    assert client.get("/api/state").json()["claude"] == "ready"


def test_code_can_be_run_before_and_with_the_answer(client, job_id, question_id):
    path, right = f"/api/questions/{question_id}", "SELECT c, a FROM p ORDER BY d DESC LIMIT 1"
    assert client.post(f"{path}/run", json={"answer": right}).json()["verdict"] == "right"
    assert client.get(f"/api/jobs/{job_id}").json()["attempts"] == []
    assert client.post(f"{path}/run", json={"answer": " "}).status_code == 409
    assert client.post("/api/questions/nothing/run", json={"answer": right}).status_code == 404
    assert client.post(f"{path}/answer", json={"answer": right}).json()["attempt"]["run"]["verdict"] == "right"
    assert client.post(f"{path}/answer", json={"answer": "I would rank the rows per customer."}).json()["attempt"]["run"] is None


def test_check_again_looks_at_gmail_once_more(settings):
    mail = FakeGmail()
    with TestClient(api.create_app(settings, FakeLLM(), mail), base_url="http://localhost:8020") as client:
        mail.checked = False
        assert client.get("/api/state").json()["gmail"]["connected"] is False and not mail.checked
        assert client.get("/api/state?check=true").status_code == 200 and mail.checked


def test_the_usage_limit_is_named_when_questions_are_missing(client, job_id, question, monkeypatch):
    async def limited(*args, **kwargs):
        return [question], Problem("Claude's usage limit was reached. Resets 9pm.", stop=True)

    monkeypatch.setattr(api.questions, "write_questions", limited)
    client.post(f"/api/jobs/{job_id}/questions", json={"rounds": ["sql"], "count": 10})
    task = next(t for t in wait(client, job_id)["tasks"] if t["kind"] == "questions")
    assert task["message"].startswith("1 of 10 questions were written. The others are missing because of this problem: Claude's usage limit was reached. Resets 9pm.")
