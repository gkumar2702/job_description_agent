"""Serves the page with invented data, to look at every screen. Nothing calls Claude or Google.

    .venv/bin/python tests/demo.py --port 8031           # eight jobs, resume, Gmail connected
    .venv/bin/python tests/demo.py --port 8031 --bare    # no jobs, no resume, no Gmail, no claude command

The data is in a temporary folder that is deleted at the end. To see errors: search for a company whose name
contains "Juniper", write questions for the round "Hiring manager" only, or practise with the word "error" in the answer.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import tempfile
from datetime import date, timedelta
from pathlib import Path

import uvicorn

from jd_agent import api, extract, invite, practice, questions, research, resume
from jd_agent.config import Settings
from jd_agent.models import (
    ROUNDS,
    Attempt,
    Details,
    Fact,
    Finding,
    Job,
    MailItem,
    Match,
    Problem,
    Question,
    Requirement,
    Research,
    Resume,
    ResumeMatch,
    Source,
    Suggestion,
    Task,
)
from jd_agent.store import Store

STEP = 1.2  # seconds for each step of invented work

BANK = """[Invented example]
Data Scientist, Payments
Northwind Bank is hiring a Data Scientist for its payments team in Pune (hybrid, 3 days in the office).

What you will do
- You design A/B tests and explain the results to product managers.
- You own the weekly report on failed payments.

What we look for
- 4-6 years of experience and strong SQL and Python skills.
- Good knowledge of statistics and experiment design.
- Knowledge of Airflow is a plus. Experience with LLM evaluation is welcome.

Salary: 30-38 LPA."""

FREIGHT = """[Invented example]
We are Juniper Freight. Join us as an Analytics Engineer!
You model our shipment data in dbt and keep the tests green. You know SQL very well.
Our office is close to the harbour. We offer a competitive salary."""

BOOKS = """[Invented example]
Lantern Books looks for a Product Analyst (remote). You know SQL and you can explain numbers to editors.
You have worked with web analytics and you like clear writing."""


def fact(value: str, quote: str) -> Fact:
    return Fact(value=value, quote=quote, by="text")


def bank_details() -> Details:
    return Details(
        company=fact("Northwind Bank", "Northwind Bank is hiring"), role=fact("Data Scientist, Payments", "Data Scientist, Payments"),
        location=fact("Pune", "payments team in Pune"), work_mode=fact("Hybrid, 3 days in the office", "hybrid, 3 days in the office"),
        experience=fact("4-6 years", "4-6 years of experience"), salary=Fact(value="35 LPA expected", by="you"),
        requirements=[
            Requirement(id="R1", text="Strong SQL", quote="strong SQL and Python skills"),
            Requirement(id="R2", text="Strong Python", quote="strong SQL and Python skills"),
            Requirement(id="R3", text="Statistics and experiment design", quote="Good knowledge of statistics and experiment design"),
            Requirement(id="R4", text="Airflow", kind="nice", quote="Knowledge of Airflow is a plus"),
            Requirement(id="R5", text="LLM evaluation", kind="nice", quote="Experience with LLM evaluation is welcome"),
            Requirement(id="R6", text="Design A/B tests and explain the results to product managers", kind="duty",
                        quote="You design A/B tests and explain the results to product managers"),
            Requirement(id="R7", text="Weekly report on failed payments", kind="duty", quote="You own the weekly report on failed payments"),
            Requirement(id="R8", text="Talk to the risk team every week", kind="duty"),
        ], rounds=["recruiter", "sql", "python", "ml_stats"])


def freight_details() -> Details:
    return Details(
        company=fact("Juniper Freight", "We are Juniper Freight"), role=fact("Analytics Engineer", "Analytics Engineer"),
        requirements=[
            Requirement(id="R1", text="Very good SQL", quote="You know SQL very well"),
            Requirement(id="R2", text="Model shipment data in dbt", kind="duty", quote="You model our shipment data in dbt"),
        ], rounds=["sql", "case"],
        warnings=["The text doesn't name a city. It only says that the office is close to the harbour.",
                  "The text says that the salary is competitive, without a number."])


PAYMENTS = """CREATE TABLE payments (id INT, customer_id INT, paid_on TEXT, amount INT, status TEXT);
INSERT INTO payments VALUES
  (1, 10, '2026-01-05', 500, 'ok'), (2, 10, '2026-02-07', 700, 'failed'),
  (3, 11, '2026-01-09', 250, 'ok'), (4, 11, '2026-03-02', 900, 'ok');"""


def bank_questions() -> list[Question]:
    def ask(round: str, topic: str, level: str, text: str, answer: str, points: list[str], needs: list[str], **more: str) -> Question:
        return Question(round=round, topic=topic, difficulty=level, question=text, answer=answer, points=points, requirement_ids=needs, **more)

    return [
        ask("recruiter", "Motivation", "easy", "Why do you want to work on payments at Northwind Bank?",
            "Give **two concrete reasons** and connect each one with something you did.\n\n"
            "- Payments produce clear outcomes: a payment works or fails.\n- The role has experiments, which you have run before.\n\nEnd with what you want to learn.",
            ["Names a reason that is specific to payments", "Connects it with own work"], ["R6"], hint="What is different about payment data?", mark="yes"),
        ask("recruiter", "Expectations", "easy", "What notice period and salary do you have in mind?",
            "State the notice period in days. Give a salary range and say what it is based on.", ["Gives a clear notice period", "Gives a range"], [], mark="yes"),
        ask("sql", "Window functions", "medium", "Find the latest payment of each customer. Return `customer_id`, `paid_on` and `amount`, sorted by customer.",
            "Rank the payments of each customer by date, latest first, and keep the first one.\n\n"
            "1. `ROW_NUMBER()` numbers the rows within each customer.\n2. The outer query keeps number 1.\n\n"
            "If two payments can have the same date, add `id DESC` to the order. Otherwise the result can change between runs.",
            ["Uses a window function or a correct join on the latest date", "Says what happens with equal dates"], ["R1"],
            hint="Number the rows of each customer, starting with the latest.", setup=PAYMENTS, language="sql", tested="tested", mark="partly",
            code="SELECT customer_id, paid_on, amount\nFROM (\n  SELECT *, ROW_NUMBER() OVER (PARTITION BY customer_id ORDER BY paid_on DESC, id DESC) AS n\n  FROM payments\n)\nWHERE n = 1\nORDER BY customer_id;",
            output="customer_id | paid_on    | amount\n10          | 2026-02-07 | 700\n11          | 2026-03-02 | 900"),
        ask("sql", "Aggregation", "easy", "What share of payments failed in each month?",
            "Count the failed rows and divide by `COUNT(*)`. Multiply by `1.0` first, because SQLite divides whole numbers without decimals.",
            ["Groups by month", "Avoids integer division"], ["R1", "R7"], setup=PAYMENTS, language="sql", tested="tested", mark="yes",
            code="SELECT substr(paid_on, 1, 7) AS month, ROUND(SUM(status = 'failed') * 1.0 / COUNT(*), 2) AS failed\nFROM payments GROUP BY month ORDER BY month;",
            output="month   | failed\n2026-01 | 0.0\n2026-02 | 1.0\n2026-03 | 0.0"),
        ask("sql", "Query plans", "hard", "A report on 200 million payments became slow. How do you find the cause?",
            "Read the plan first (`EXPLAIN ANALYZE` in PostgreSQL) and compare *estimated* with *actual* rows.\n\n"
            "- A full scan where few rows are needed: a missing index.\n- Wrong estimates: old statistics.\n- A sort on disk: too little memory for the query.",
            ["Reads the plan before changing anything", "Names two likely causes", "Checks the result after the change"], ["R1"]),
        ask("python", "Dictionaries", "easy", "Write `total_by_customer(rows)`. It gets pairs of customer and amount and returns a dictionary with the totals.",
            "Go through the pairs once and add each amount to the customer's total. This takes O(n) time.",
            ["Goes through the list once", "Handles an empty list"], ["R2"], setup="def total_by_customer(rows: list[tuple[int, int]]) -> dict[int, int]:\n    ...",
            language="python", tested="tested", mark="yes", hint="`dict.get` has a second argument.",
            code="def total_by_customer(rows):\n    totals = {}\n    for customer, amount in rows:\n        totals[customer] = totals.get(customer, 0) + amount\n    return totals\n\nprint(total_by_customer([(10, 500), (11, 250), (10, 700)]))",
            check="assert total_by_customer([]) == {}", output="{10: 1200, 11: 250}"),
        ask("python", "pandas", "medium", "Write `add_average(df)`. It adds a column `average`: the 7-day moving average of `failed` for each country, sorted by day.",
            "Sort by date, group by country and use `rolling` within each group. `transform` keeps the original index.",
            ["Groups before the rolling window", "Sorts by date"], ["R2", "R7"], language="python", tested="tested", mark="no",
            setup='import pandas as pd\n\ndf = pd.DataFrame({"country": ["IN", "IN", "UK"], "day": ["2026-01-02", "2026-01-01", "2026-01-01"], "failed": [6, 2, 5]})',
            code='def add_average(df):\n    df = df.sort_values("day")\n    df["average"] = df.groupby("country")["failed"].transform(lambda s: s.rolling(7, min_periods=1).mean())\n    return df',
            check='result = add_average(df)\nassert sorted(result["average"].tolist()) == [2, 4, 5]\nprint(result.to_string(index=False))',
            output="country        day  failed  average\n     IN 2026-01-01       2      2.0\n     UK 2026-01-01       5      5.0\n     IN 2026-01-02       6      4.0"),
        ask("python", "Generators", "medium", "When do you use a generator and not a list?",
            "A generator gives one value at a time, so a large file doesn't have to fit into memory. It can be read only once.",
            ["Names memory", "Says that it can be read once"], ["R2"]),
        ask("ml_stats", "Experiments", "medium", "A test of a new payment page shows p = 0.04 after three days. The plan was 14 days. Do you stop?",
            "No. The plan had one look at the data, on day 14. Looking earlier and stopping when p is below 0.05 raises the share of false positives **above 5%**.\n\n"
            "Continue until day 14, or use a method that allows earlier looks, such as group sequential limits.",
            ["Says no and names repeated looks", "Names the effect on false positives", "Offers a method for early looks"], ["R3", "R6"], mark="partly",
            hint="What happens to the error rate if you look every day?"),
        ask("ml_stats", "Sample size", "medium", "What do you need to know to calculate the sample size of an A/B test?",
            "Four things:\n\n1. the present rate\n2. the smallest change that matters\n3. the significance level\n4. the power",
            ["Names all four inputs"], ["R3"]),
        ask("ml_stats", "Imbalanced data", "hard", "Fraud is 0.1% of payments. Why is accuracy a poor measure, and what do you use?",
            "A model that never reports fraud has 99.9% accuracy. Use precision and recall at the threshold you would run, and the cost of each kind of error.",
            ["Shows why accuracy misleads", "Names precision and recall", "Connects the threshold with cost"], ["R3"], mark="no"),
        ask("ml_stats", "Regression", "easy", "How do you explain a confidence interval to a product manager?",
            "“The change is probably between 0.4 and 1.2 points. If we repeated the test many times, about 95% of such ranges would contain the real value.”",
            ["Uses plain words", "Is correct about what 95% refers to"], ["R3", "R6"]),
    ]


def bank_research(company: str = "Northwind Bank") -> Research:
    return Research(
        company=company,
        findings=[
            Finding(kind="process", text="Invented: the process has a recruiter call, an SQL test of 60 minutes and two interviews.",
                    url="https://example.com/northwind/interviews", site="example.com", title="How we hire at Northwind Bank", published="March 2026"),
            Finding(kind="process", text="Invented: the time from the first call to an offer is about four weeks.",
                    url="https://example.org/reports/123", site="example.org", title="Interview report 123"),
            Finding(kind="questions", text="Invented: a candidate was asked to find customers with three failed payments in a row.",
                    url="https://example.net/a-very-long-address/that-goes-on/and-on", site="example.net", title="Data Scientist interview at Northwind Bank", published="2025"),
            Finding(kind="team", text="Invented: the payments team changed from weekly to daily experiment reviews.",
                    url="https://example.com/blog/experiments", site="example.com", title="Daily reviews", published="14 Jan 2026"),
            Finding(kind="company", text="Invented: the bank opened an office in Pune.", url="https://example.com/news/pune", site="example.com", title="News from Pune")],
        note="Few candidates write about this team. The findings about the process are for data roles in general.",
        searches=["Northwind Bank data scientist interview process", "Northwind Bank payments team"])


def bank_match() -> ResumeMatch:
    return ResumeMatch(
        summary="The resume shows SQL, Python and experiments with results. Airflow is only listed as a word, and LLM evaluation is not mentioned.",
        matches=[
            Match(requirement_id="R1", status="shown", quote="Wrote the SQL models behind 14 weekly reports", comment="A result with a number."),
            Match(requirement_id="R2", status="shown", quote="Built a forecast in Python that replaced a manual sheet"),
            Match(requirement_id="R3", status="shown", quote="Planned and analysed 9 A/B tests"),
            Match(requirement_id="R4", status="partly", quote="Tools: Git, Airflow, Docker", comment="It is in the list of tools, without work that used it.",
                  question="Which pipeline did you build with Airflow, and what did you do when a task failed?"),
            Match(requirement_id="R5", status="missing", comment="The resume doesn't mention it.", question="How would you check the quality of answers from a language model?"),
            Match(requirement_id="R6", status="partly", quote="Planned and analysed 9 A/B tests", comment="Explaining results to product managers is not shown.",
                  question="Tell me about a test result that a product manager didn't want to accept."),
            Match(requirement_id="R7", status="shown", quote="14 weekly reports"),
            Match(requirement_id="R8", status="missing", comment="The resume doesn't mention risk teams.")])


MORE = [  # role, company, city, days to the interview, requirements, marks of the questions
    ("Senior Data Analyst", "Harbour Health", "Leeds", 1, ["SQL and data modelling", "Dashboards for clinicians", "Explaining numbers to doctors"], ["yes", "no", "partly", "", "", "", "", ""]),
    ("Marketing Analyst", "Quill Insurance", "Dublin", 16, ["SQL", "Campaign measurement"], ["yes"] * 6),
    ("Game Data Scientist", "Copperfield Games", "Malmö", -12, ["Python", "Player retention"], ["yes", "partly", "yes", "no"]),
    ("Senior Principal Machine Learning Platform and Experimentation Engineer, Cross-border Settlement", "The Invented International Cooperative Society for Agricultural Logistics and Cold Storage", "Thiruvananthapuram",
     30, ["Kubernetes, feature stores and online experiments at a scale of several thousand models that are trained every day by teams in nine countries"], [""] * 5),
    ("Reporting Analyst", "", "", None, [], []),
]
TASKS = [
    ("sql", "Joins", "easy", "List the customers without an order. Which two ways do you know?", "Use `NOT EXISTS`, or a `LEFT JOIN` where the key of the order is `NULL`."),
    ("case", "Metrics", "medium", "Sign-ups rose by 20% and active users fell. What do you check first?", "Check the definitions and the tracking, then compare the new users with the older ones."),
    ("behavioural", "Conflict", "medium", "Tell me about a time when a colleague did not accept your analysis.", "Name the situation, what you did and what changed."),
    ("sql", "Dates", "medium", "How do you count the users who came back within `a_column_name_that_is_much_longer_than_any_line_on_a_small_phone_can_be` days?",
     "Join the table with itself on the user and compare the dates."),
    ("case", "Estimation", "hard", "A dashboard is used by 40 people and takes six hours a week to maintain. The team wants to replace it with a new tool that needs three months of work. "
     "How do you decide whether to build it, what do you need to know about the present use, and how do you explain the decision to the people who asked for it?", "Compare the cost of both ways over one year."),
    ("behavioural", "Priorities", "easy", "Two managers ask for urgent work on the same day. What do you do?", "Ask for the decision that each result is needed for, and propose an order."),
    ("sql", "Indexes", "hard", "When does an index make a query slower?", "When many rows are changed, or when most rows are read anyway."),
    ("case", "Launch", "medium", "How do you measure whether a new feature worked?", "Choose the measure before the launch and keep a comparison group."),
]


def seed_more(store: Store) -> None:
    for n, (role, company, city, days, needs, marks) in enumerate(MORE):
        job = Job(
            source=Source(text=f"[Invented example]\n{company or 'We'} looks for a {role}.\n" + "\n".join(f"- {need}" for need in needs)), created_at=f"2026-01-{10 + n}T08:00:00+00:00",
            details=Details(company=fact(company, company), role=fact(role, role), location=fact(city, ""), rounds=["sql", "case", "behavioural"],
                            requirements=[Requirement(id=f"R{i}", text=need, quote=need) for i, need in enumerate(needs, 1)]))
        if days is not None:
            job.add_interview(round=("sql", "case", "", "behavioural")[n % 4], on=date.today() + timedelta(days=days))
        if n == 0:
            job.add_interview(round="recruiter", on=date.today() - timedelta(days=9), result="rejected", notes="Invented: they chose someone with more experience.")
        store.save_job(job)
        store.add_questions(job.id, [
            Question(round=round, topic=topic, difficulty=level, question=text, answer=answer, points=["Gives a clear answer", "Names one limit"], mark=mark,
                     requirement_ids=[f"R{i % len(needs) + 1}"])
            for i, ((round, topic, level, text, answer), mark) in enumerate(zip(TASKS, marks, strict=False))])


def seed(store: Store) -> None:
    seed_more(store)
    store.save_resume(Resume(name="invented-resume.pdf", text="Invented resume. Planned and analysed 9 A/B tests. " * 40))
    books = Job(source=Source(text=BOOKS, title="Product Analyst (forwarded)", sender="Jobs <jobs@example.com>", kind="email"), created_at="2026-01-03T08:00:00+00:00")
    freight = Job(source=Source(text=FREIGHT, title="Analytics Engineer.pdf", kind="file"), details=freight_details(), created_at="2026-01-04T08:00:00+00:00")
    bank = Job(source=Source(text=BANK), details=bank_details(), created_at="2026-01-05T08:00:00+00:00")
    bank.add_interview(round="recruiter", on=date.today() - timedelta(days=12), time="16:30", result="passed", notes="Invented: asked about notice period and salary.")
    bank.add_interview(round="sql", on=date.today() + timedelta(days=9), time="09:00")
    bank.add_interview(round="hiring_manager")
    for job in (books, freight, bank):
        store.save_job(job)
    store.save_task(Task(job_id=books.id, kind="details", state="failed", message="Claude didn't answer within 240 seconds. Try again."))
    asked = bank_questions()
    store.add_questions(bank.id, asked)
    for n, q in enumerate(asked):
        if q.mark in ("partly", "no"):
            attempt = invented_marking(q, "I would use a window function.\nI keep the first row." if q.round == "sql" else "I am not sure. I would look at the data first.")
            store.add_attempt(attempt.model_copy(update={"mark": q.mark, "created_at": f"2026-01-{10 + n}T18:30:00+00:00"}))
    store.save_extra(bank.id, bank_research())
    store.save_extra(bank.id, bank_match())


def invented_marking(question: Question, answer: str) -> Attempt:
    return Attempt(question_id=question.id, answer=answer, mark="partly", score=55, covered=question.points[:1], missing=question.points[1:],
                   mistakes=['"I keep the first row": this is only correct if the rows are sorted by date first.'] if "I keep the first row" in answer else [],
                   feedback="Invented feedback: the main idea is right. Say what happens in the special cases, and give one number.")


async def steps(progress, message: str, total: int) -> None:
    for n in range(total):
        progress(message, n, total)
        await asyncio.sleep(STEP)


async def fake_extract(source, llm, progress) -> Details:
    progress("Reading the job description")
    await asyncio.sleep(3 * STEP)
    known = {BANK: bank_details, FREIGHT: freight_details}.get(source.text)
    if known:
        return known()
    first = next(line for line in source.text.splitlines() if line.strip() and not line.startswith("["))[:80]
    return Details(role=fact("Invented role", first), requirements=[Requirement(id="R1", text="Invented requirement", quote=first)],
                   rounds=["sql", "behavioural"], warnings=["These details are invented by the demo."])


WIDE = {  # an output that is wider than the page
    "language": "sql", "tested": "tested", "code": "SELECT * FROM invented_table;",
    "output": " | ".join(f"invented_column_{n:<2}" for n in range(12)) + "\n" + " | ".join(f"{n:<18}" for n in range(12)),
}


async def fake_questions(job, rounds, count, llm, progress, existing=(), research=None) -> tuple[list[Question], None]:
    if rounds == ["hiring_manager"]:
        progress("Writing questions")
        await asyncio.sleep(2 * STEP)
        raise Problem("Claude's usage limit is reached. Try again after it resets.")
    await steps(progress, "Writing questions", 6)
    progress("Running the code in the answers")
    await asyncio.sleep(2 * STEP)
    return [Question(round=rounds[n % len(rounds)], topic="Invented topic", difficulty=("easy", "medium", "hard")[n % 3],
                     question=f"Invented question {len(existing) + n + 1} for the round “{ROUNDS[rounds[n % len(rounds)]]}”?",
                     answer="An invented answer.", points=["An invented point"], **(WIDE if n == 0 else {}))
            for n in range(count - 1)], None  # one fewer, so that the page shows the remark about it


async def fake_answers(job, asked, llm, progress) -> tuple[list[Question], None]:
    await steps(progress, "Writing answers", 4)
    return [q.model_copy(update={"question": f"{q.asked} (Invented example data is added here.)", "topic": "Invented topic", "answer": "An invented answer.",
                                 "points": ["An invented point"]}) for q in asked], None


async def fake_interviews(source, llm, progress, today) -> list[Suggestion]:
    await steps(progress, "Looking for an interview date", 3)
    if "round" not in source.text:
        return []
    return [Suggestion(round="sql", on=today + timedelta(days=11), time="15:00", zone="IST", quote="your SQL round is now at 15:00 IST")]


async def fake_grade(question, answer, llm, run=None) -> Attempt:
    await asyncio.sleep(3 * STEP)
    if "error" in answer:
        raise Problem("Claude didn't answer. Try again.")
    return invented_marking(question, answer).model_copy(update={"run": run})


async def fake_research(company, role, llm, progress) -> Research:
    await steps(progress, "Searching the web", 4)
    if "Juniper" in company:
        raise Problem("The web search didn't work. Check the internet connection and try again.")
    return bank_research(company)


async def fake_match(job, saved, llm, progress) -> ResumeMatch:
    await steps(progress, "Comparing the requirements", 3)
    return ResumeMatch(summary="An invented comparison.", matches=[
        Match(requirement_id=r.id, status=("shown", "partly", "missing")[n % 3], comment="Invented comment.") for n, r in enumerate(job.details.requirements)])


class NoClaude:
    async def status(self) -> str:
        return "missing"


class FakeClaude:
    async def status(self) -> str:
        return "ready"


class FakeGmail:
    emails = {"m1": ("Interview for Analytics Engineer", FREIGHT), "m2": ("Your application: Data Scientist, Payments", BANK), "m4": ("Your next round at Northwind Bank", "Hello, your SQL round is now at 15:00 IST in eleven days. Northwind Bank"), "m3": ("New role for you: Product Analyst", BOOKS)}

    def status(self) -> dict:
        return {"way": "claude", "connected": True, "problem": ""}

    async def check(self) -> None:
        pass

    async def list_jobs(self, days: int = 30) -> list[MailItem]:
        if days == 365:
            raise Problem("Gmail didn't answer. Try again.")
        return [MailItem(id=key, subject=subject, sender="Invented Recruiter <jobs@example.com>", date=f"2026-01-0{9 - n}T09:00:00+00:00", snippet=text[:160])
                for n, (key, (subject, text)) in enumerate(self.emails.items())]

    async def read(self, message_id: str) -> Source:
        subject, text = self.emails[message_id]
        return Source(text=text, title=subject, sender="jobs@example.com", kind="gmail")


def build(home: Path, bare: bool = False):
    extract.extract, questions.write_questions, practice.grade = fake_extract, fake_questions, fake_grade
    questions.answer_questions, invite.find_interviews = fake_answers, fake_interviews
    research.research, resume.match_resume = fake_research, fake_match
    settings = Settings(home=home, _env_file=None)
    settings.make_home()
    if bare:
        return api.create_app(settings, NoClaude())
    store = Store(settings.database)
    seed(store)
    store.close()
    return api.create_app(settings, FakeClaude(), FakeGmail())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=8031)
    parser.add_argument("--bare", action="store_true", help="start without any data, Gmail or claude command")
    options = parser.parse_args()
    logging.basicConfig(level="WARNING")
    with tempfile.TemporaryDirectory(prefix="jd-agent-demo-") as folder:
        print(f"Invented data at http://localhost:{options.port}", flush=True)
        uvicorn.run(build(Path(folder), options.bare), host="127.0.0.1", port=options.port, log_level="warning", timeout_graceful_shutdown=2)


if __name__ == "__main__":
    main()
