"""The data that the parts of the app exchange. Everything here is also what the page receives as JSON."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def new_id() -> str:
    return uuid4().hex[:12]


class Problem(Exception):
    """Something the user can understand and act on. The text is shown on the page."""

    def __init__(self, text: str, stop: bool = False) -> None:
        super().__init__(text)
        self.stop = stop  # other calls to Claude would fail for the same reason, for example at the usage limit


Round = Literal["recruiter", "sql", "python", "ml_stats", "ai", "case", "behavioural", "hiring_manager"]
ROUNDS: dict[str, str] = {
    "recruiter": "Recruiter call",
    "sql": "SQL",
    "python": "Python",
    "ml_stats": "Machine learning and statistics",
    "ai": "AI and LLMs",
    "case": "Case and product sense",
    "behavioural": "Behavioural",
    "hiring_manager": "Hiring manager",
}
Id = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
Mark = Literal["", "yes", "partly", "no"]  # not answered, ✓, ~, ✗


class Source(BaseModel):
    """A job description as plain text, before anything is taken from it."""

    text: str
    title: str = ""  # email subject or file name
    sender: str = ""
    kind: Literal["paste", "file", "email", "gmail"] = "paste"


class Fact(BaseModel):
    """One detail. `value` is empty when the job description doesn't state it."""

    value: str = ""
    quote: str = ""  # the words in the job description it came from
    by: Literal["", "text", "you"] = ""  # who supplied it


FACTS = ("company", "role", "location", "work_mode", "experience", "salary")


class Requirement(BaseModel):
    id: str  # R1, R2, ...
    text: str
    kind: Literal["must", "nice", "duty"] = "must"
    quote: str = ""


class Details(BaseModel):
    company: Fact = Field(default_factory=Fact)
    role: Fact = Field(default_factory=Fact)
    location: Fact = Field(default_factory=Fact)
    work_mode: Fact = Field(default_factory=Fact)
    experience: Fact = Field(default_factory=Fact)
    salary: Fact = Field(default_factory=Fact)
    requirements: list[Requirement] = Field(default_factory=list)
    rounds: list[Round] = Field(default_factory=list)  # suggested interview rounds
    warnings: list[str] = Field(default_factory=list)  # shown above the details


class Job(BaseModel):
    id: str = Field(default_factory=new_id)
    created_at: str = Field(default_factory=now)
    source: Source
    details: Details | None = None
    interview_date: date | None = None
    last_requirement: int = 0  # the highest number ever used in a requirement id, so that no id is used twice
    requirements_version: int = 0  # goes up with every change, so that an old browser tab can't undo a newer edit

    @property
    def title(self) -> str:
        """A name for lists and file names."""
        role = self.details.role.value if self.details else ""
        company = self.details.company.value if self.details else ""
        return " at ".join(part for part in (role, company) if part) or self.source.title or "Untitled job"


class Question(BaseModel):
    id: str = Field(default_factory=new_id)
    round: Round
    topic: str
    difficulty: Literal["easy", "medium", "hard"]
    question: str
    setup: str = ""  # SQL: CREATE TABLE and INSERT statements. Python: given data or function signature
    language: Literal["", "sql", "python"] = ""
    hint: str = ""
    answer: str  # Markdown, plain paragraphs, lists and fenced code
    code: str = ""  # the solution that was run, empty for questions without code
    check: str = ""  # Python: assert statements that were run after the solution
    output: str = ""  # what the solution printed or returned
    tested: Literal["", "tested", "not_tested"] = ""  # empty for questions without code
    test_note: str = ""  # why it was not tested
    points: list[str] = Field(default_factory=list)  # what an interviewer looks for
    requirement_ids: list[str] = Field(default_factory=list)
    mark: Mark = ""


class Run(BaseModel):
    """What happened when the code of an answer was run."""

    state: Literal["passed", "failed", "not_run"]  # passed: it ran to the end
    output: str = ""
    error: str = ""
    verdict: Literal["", "right", "order", "wrong"] = ""  # against the model answer, empty when it can't be compared
    note: str = ""  # the verdict in words
    warning: str = ""  # what another database would not accept


class Attempt(BaseModel):
    """One answer the user gave in practice mode."""

    id: str = Field(default_factory=new_id)
    question_id: str
    created_at: str = Field(default_factory=now)
    answer: str
    mark: Mark
    score: int = Field(ge=0, le=100)
    covered: list[str] = Field(default_factory=list)  # taken from Question.points
    missing: list[str] = Field(default_factory=list)  # taken from Question.points, some with "(partly covered)"
    mistakes: list[str] = Field(default_factory=list)  # wrong statements in the answer
    feedback: str = ""
    run: Run | None = None  # for answers with code


class Practice(BaseModel):
    """The practice session of a job, so that it can go on after the page was closed."""

    model_config = ConfigDict(extra="forbid")

    round: Round | Literal[""] = ""  # what was chosen, empty for all rounds
    which: Literal["", "weak", "new", "todo"] = ""  # todo: weak and new ones in turn
    size: int = Field(default=0, ge=0, le=5000)  # how many questions, 0 for all
    queue: list[Id] = Field(default_factory=list, max_length=5000)  # question ids in the order of this session
    at: Id | Literal[""] = ""  # the open question
    shown: dict[Id, Id] = Field(default_factory=dict, max_length=5000)  # question id -> the attempt whose result is shown
    ended: bool = False


class Finding(BaseModel):
    text: str
    url: str
    site: str = ""  # www.example.com -> example.com
    title: str = ""
    published: str = ""  # as the source states it, empty if unknown
    kind: Literal["process", "questions", "company", "team"] = "process"


class Research(BaseModel):
    created_at: str = Field(default_factory=now)
    company: str = ""  # the name that was searched, the job's company can be corrected later
    findings: list[Finding] = Field(default_factory=list)
    note: str = ""  # for example that little was found
    searches: list[str] = Field(default_factory=list)


class Match(BaseModel):
    requirement_id: str
    status: Literal["shown", "partly", "missing"]
    quote: str = ""  # the words in the resume
    comment: str = ""
    question: str = ""  # a likely interview question about a gap


class ResumeMatch(BaseModel):
    created_at: str = Field(default_factory=now)
    summary: str = ""
    matches: list[Match] = Field(default_factory=list)


class Resume(BaseModel):
    name: str
    text: str
    added_at: str = Field(default_factory=now)


class Task(BaseModel):
    """Long work that runs in the background."""

    id: str = Field(default_factory=new_id)
    job_id: str
    kind: Literal["details", "questions", "research", "resume"]
    state: Literal["running", "done", "failed", "cancelled"] = "running"
    message: str = ""  # the current step, why it failed, or a remark on the result
    done: int = 0
    total: int = 0
    started_at: str = Field(default_factory=now)
    ended_at: str = ""


class MailItem(BaseModel):
    """A line in the list of job emails."""

    id: str
    subject: str
    sender: str
    date: str  # ISO 8601
    snippet: str = ""


class Strict(BaseModel):
    """Base for request bodies: unknown fields are an error."""

    model_config = ConfigDict(extra="forbid")
