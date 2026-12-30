"""Interview rounds, later emails about a job, and questions that were really asked."""

from datetime import date, timedelta

import pytest

from jd_agent import api, invite
from jd_agent.models import Fact, Job, Message, Problem, Question, Source, Suggestion
from jd_agent.questions import answer_questions
from jd_agent.tasks import Progress

from .conftest import JD_TEXT, FakeLLM
from .test_api import client, job_id, wait  # noqa: F401
from .test_questions import draft

TODAY = date(2026, 12, 30)


def days(number):
    return date.today() + timedelta(days=number)


def test_a_job_with_one_date_from_an_older_version(job):
    old = {"id": "a", "source": {"text": "x"}, "interview_date": "2027-01-08"}
    new = Job.model_validate(old)
    assert [(i.on, i.round, i.result) for i in new.interviews] == [(date(2027, 1, 8), "", "")]
    again = Job.model_validate_json(new.model_dump_json())
    assert again == new and len(again.interviews) == 1
    again.interviews.clear()
    assert Job.model_validate_json(again.model_dump_json()).interviews == []
    assert Job.model_validate({**old, "interview_date": None}).interviews == []


def test_the_next_round(job):
    assert job.next_interview == "" and job.interview_date is None
    for name, on, result in (("ai", None, ""), ("case", days(9), ""), ("sql", days(0), ""), ("recruiter", days(-3), "passed"), ("python", days(-1), "")):
        job.add_interview(round=name, on=on, result=result)
    assert [i.round for i in job.interviews] == ["recruiter", "python", "sql", "case", "ai"]
    order = []
    while job.next_interview:
        chosen = next(i for i in job.interviews if i.id == job.next_interview)
        order.append(chosen.round)
        chosen.result = "waiting"
    assert order == ["sql", "case", "python", "ai"] and not job.closed
    job.add_interview(on=days(5))
    job.interviews[0].result = "rejected"
    assert job.closed and job.next_interview == "" and job.interview_date is None


def test_interviews_are_added_changed_and_deleted(client, job_id):  # noqa: F811
    url = f"/api/jobs/{job_id}/interviews"
    assert client.post(url, json={"round": "case", "on": str(days(9))}).status_code == 201
    job = client.post(url, json={"round": "sql", "on": str(days(3)), "time": "09:00", "notes": "Bring examples"}).json()["job"]
    first = job["interviews"][0]
    assert (first["round"], job["next_interview"], job["interview_date"]) == ("sql", first["id"], str(days(3)))
    listed = client.get("/api/jobs").json()[0]
    assert listed["interview_date"] == str(days(3)) and "notes" not in listed["view"]["job"]["interviews"][0]
    job = client.patch(f"{url}/{first['id']}", json={"result": "passed"}).json()["job"]
    assert job["interviews"][0]["notes"] == "Bring examples" and job["interview_date"] == str(days(9))
    job = client.patch(f"{url}/{first['id']}", json={"on": None}).json()["job"]
    assert [i["round"] for i in job["interviews"]] == ["case", "sql"]
    assert len(client.delete(f"{url}/{first['id']}").json()["job"]["interviews"]) == 1
    assert client.delete(f"{url}/{first['id']}").status_code == 404
    for wrong in ({"time": "25:00"}, {"time": "9"}, {"round": "x"}, {"result": "x"}, {"on": "0202-01-08"}, {"extra": 1}):
        assert client.post(url, json=wrong).status_code == 422


MAIL = "Hello, your SQL round at Northwind Bank is on Friday, 8th January at 9:00 AM IST. Your recruiter"


def found(**fields):
    return {"round": "sql", "date": "2027-01-08", "time": "09:00", "zone": "IST", "quote": "on Friday, 8th January at 9:00 AM IST", **fields}


@pytest.mark.parametrize(("fields", "expected"), [
    ({}, ("sql", date(2027, 1, 8), "09:00", "IST")),
    ({"round": "whiteboard"}, ("", date(2027, 1, 8), "09:00", "IST")),
    ({"time": "14:00"}, ("sql", date(2027, 1, 8), "", "")),
    ({"zone": "PST"}, ("sql", date(2027, 1, 8), "09:00", "")),
    ({"date": "2027-01-18"}, None), ({"date": "soon"}, None), ({"quote": "on Friday, 9th January"}, None),
])
async def test_only_dates_that_the_text_states(fields, expected):
    result = await invite.find_interviews(Source(text=MAIL), FakeLLM({"interviews": [found(**fields)]}), Progress(), TODAY)
    assert [(i.round, i.on, i.time, i.zone) for i in result] == ([expected] if expected else [])


async def test_afternoon_times():
    text = "The case round is on 12 January, 2.30 PM."
    answer = {"interviews": [found(round="case", date="2027-01-12", time="14:30", zone="", quote="on 12 January, 2.30 PM")]}
    assert (await invite.find_interviews(Source(text=text), FakeLLM(answer), Progress(), TODAY))[0].time == "14:30"


def test_a_found_interview_updates_the_planned_one(job):
    job.add_interview(round="sql", on=days(3), notes="Bring examples")
    job.add_interview(round="recruiter", on=days(-3), result="passed")
    message = Message(source=Source(text=MAIL), found=[Suggestion(round="sql", on=days(5), time="09:00", zone="IST"), Suggestion(round="recruiter", on=days(6))])
    invite.use(job, message, 0)
    assert [(i.round, i.on) for i in job.interviews] == [("recruiter", days(-3)), ("sql", days(5))]
    assert job.interviews[1].notes == "Bring examples\nTime zone in the email: IST"
    invite.use(job, message, 0)
    assert len(job.interviews) == 3 and message.found == []


def test_the_company_is_looked_up_as_whole_words(job):
    assert invite.about(Source(text="News from NORTHWIND  bank."), [job]) == [job]
    assert invite.about(Source(text="Northwind Banking"), [job]) == []
    job.details.company = Fact(value="X")
    assert invite.about(Source(text="x"), [job]) == []


@pytest.fixture
def invited(monkeypatch):
    async def find(source, llm, progress, today):
        return [Suggestion(round="sql", on=days(4), time="09:00", quote="q")] if "round" in source.text else []

    monkeypatch.setattr(api.invite, "find_interviews", find)


def test_a_second_email_about_a_job(client, job_id, invited):  # noqa: F811
    assert client.get(f"/api/jobs/{job_id}").json()["similar"] == []
    new = client.post("/api/jobs/text", json={"text": MAIL}).json()
    assert [s["id"] for s in new["similar"]] == [job_id]
    new_id = new["job"]["id"]
    assert client.post(f"/api/jobs/{new_id}/merge", json={"into": new_id}).status_code == 409
    client.post(f"/api/jobs/{new_id}/merge", json={"into": job_id})
    assert client.get(f"/api/jobs/{new_id}").status_code == 404
    message = wait(client, job_id)["job"]["messages"][0]
    assert message["source"]["text"] == MAIL and len(message["found"]) == 1
    url = f"/api/jobs/{job_id}/messages/{message['id']}"
    job = client.post(f"{url}/found/0", json={"take": True}).json()["job"]
    assert (job["interviews"][0]["round"], job["interview_date"], job["messages"][0]["found"]) == ("sql", str(days(4)), [])
    assert client.post(f"{url}/found/0", json={"take": True}).status_code == 404
    assert client.delete(url).json()["job"]["messages"] == []


def test_a_text_is_added_to_a_job_directly(client, job_id, invited):  # noqa: F811
    view = client.post(f"/api/jobs/text?into={job_id}", json={"text": "No date here."}).json()
    assert view["job"]["id"] == job_id and len(client.get("/api/jobs").json()) == 1
    task = next(t for t in wait(client, job_id)["tasks"] if t["kind"] == "message")
    assert "no interview date" in task["message"]
    assert client.post("/api/jobs/text?into=unknown", json={"text": "x"}).status_code == 404
    assert client.post("/api/jobs/text?into=../x", json={"text": "x"}).status_code == 422


def test_a_job_can_stay_separate(client, job_id):  # noqa: F811
    new = client.post("/api/jobs/text", json={"text": JD_TEXT}).json()["job"]["id"]
    assert len(wait(client, new)["similar"]) == 1
    assert client.patch(f"/api/jobs/{new}", json={"separate": True}).json()["similar"] == []


def test_questions_that_were_asked_are_kept(client, job_id, monkeypatch):  # noqa: F811
    results = [([], Problem("Claude's usage limit was reached.", stop=True))]

    async def write(job, asked, llm, progress):
        return results.pop(0) if results else ([q.model_copy(update={"answer": "A", "points": ["P"]}) for q in asked], None)

    monkeypatch.setattr(api.questions, "answer_questions", write)
    body = {"round": "sql", "questions": ["Second highest salary?", "second  highest SALARY?", "What is a CTE?"]}
    client.post(f"/api/jobs/{job_id}/questions/own", json=body)
    view = wait(client, job_id)
    assert [(q["asked"], q["answer"]) for q in view["questions"]] == [("second  highest SALARY?", ""), ("What is a CTE?", "")]
    assert "0 of 2 answers were written. Claude's usage limit" in next(t for t in view["tasks"] if t["kind"] == "questions")["message"]
    first = view["questions"][0]["id"]
    client.put(f"/api/questions/{first}/mark", json={"mark": "no"})
    client.post(f"/api/jobs/{job_id}/questions/answers")
    view = wait(client, job_id)
    assert [(q["answer"], q["mark"]) for q in view["questions"]] == [("A", "no"), ("A", "")] and view["questions"][0]["id"] == first
    client.post(f"/api/jobs/{job_id}/questions", json={"rounds": ["sql"], "replace": True})
    assert len(wait(client, job_id)["questions"]) == 4
    client.post(f"/api/jobs/{job_id}/questions", json={"rounds": ["sql"], "replace": True})
    assert [bool(q["asked"]) for q in wait(client, job_id)["questions"]] == [True, True, False, False]
    assert client.post(f"/api/jobs/{job_id}/questions/own", json={"round": "sql", "questions": []}).status_code == 422


async def test_answers_for_asked_questions(job):
    asked = [Question(round="case", topic="t", difficulty="medium", question=text, asked=text, answer="", mark="no") for text in ("How would you price it?", "What would you measure first?")]

    def answer(system, user, shape):
        if shape.__name__ == "_Drafts":
            assert all(q.asked in user for q in asked) or "How would you price it?" in user
            return {"questions": [draft(1, "pricing"), draft(2, "measures")]}
        return {"verdicts": [{"number": 1, "verdict": "accept", "difficulty": "easy", "reason": ""}, {"number": 2, "verdict": "accept", "difficulty": "hard", "reason": ""}]}

    done, problem = await answer_questions(job, asked, FakeLLM(answer), Progress())
    assert problem is None and [(q.id, q.asked) for q in done] == [(q.id, q.asked) for q in asked] and all(q.answer and q.points for q in done)
