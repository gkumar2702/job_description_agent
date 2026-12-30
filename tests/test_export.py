"""The guide must hold any text without breaking its own structure."""

from __future__ import annotations

import re
from datetime import date
from io import BytesIO

import pytest
from pypdf import PdfReader

from jd_agent import export
from jd_agent.export import to_markdown, to_pdf
from jd_agent.models import Details, Fact, Finding, Job, Match, Question, Requirement, Research, ResumeMatch, Source

NASTY = "</details> | <b>x</b> & <script>alert(1)</script> [a](javascript:alert(1)) `` ``` # h **"


def pdf_text(data: bytes) -> str:
    return "\n".join(page.extract_text() for page in PdfReader(BytesIO(data)).pages)


def outside_code(markdown: str) -> str:
    """The guide without fenced code and code spans."""
    text = re.sub(r"^(`{3,})[^\n]*\n.*?^\1$", "", markdown, flags=re.S | re.M)
    return re.sub(r"(?<![\\`])(`+)(?!`).+?(?<!`)\1(?!`)", "", text)


def full(job: Job, question: Question) -> tuple:
    job.add_interview(round="sql", on=date(2027, 1, 8), time="09:00")
    research = Research(note="Little was found.", findings=[
        Finding(text="Candidates on Example Jobs report two rounds.", url="https://example.com/a?b=1&c=(2)", site="example.com",
                title="Interviews", published="March 2026")])
    match = ResumeMatch(summary="You show SQL.", matches=[
        Match(requirement_id="R1", status="shown", quote="Wrote SQL daily", comment="You use SQL."),
        Match(requirement_id="R4", status="missing", comment="Airflow is not mentioned.", question="How would you schedule a job?")])
    theory = Question(round="recruiter", topic="Motivation", difficulty="easy", question="Why this team?", answer="Say **why**.")
    not_run = question.model_copy(update={"id": "x", "tested": "not_tested", "test_note": "QUALIFY is not in SQLite", "output": ""})
    return job, [question, theory, not_run], research, match


def test_markdown_has_every_part(job, question):
    text = to_markdown(*full(job, question))
    assert text.startswith("# Data Scientist, Payments at Northwind Bank: interview guide\n")
    assert "- **Location:** Pune" in text and "**Interviews:** SQL: 8 January 2027, 09:00" in text
    assert "Salary" not in text and "Work mode" not in text  # not stated
    assert "- [ ] [Question 1](#question-1): Motivation (easy)" in text  # recruiter round comes first
    assert "| Strong SQL | Must have | [2](#question-2), [3](#question-3) |" in text
    assert "| Strong Python | Must have | none |" in text
    assert "```sql\nCREATE TABLE p" in text and "```text\n1 | 7\n```" in text
    assert "Code (tested):" in text and "Code (not tested: QUALIFY is not in SQLite):" in text
    assert "- Handles ties" in text
    assert "([Interviews](https://example.com/a?b=1&c=%282%29), March 2026)" in text
    assert "| Airflow | Missing |" in text and "How would you schedule a job?" in text


def test_every_link_in_the_contents_has_one_heading(job, question):
    text = to_markdown(*full(job, question))
    for number in set(re.findall(r"\(#question-(\d+)\)", text)):
        assert len(re.findall(rf"^### Question {number}$", text, re.M)) == 1


def nasty_guide() -> tuple:
    job = Job(source=Source(text="x"), details=Details(
        company=Fact(value=NASTY), role=Fact(value="# R\n## S"), requirements=[Requirement(id="R1", text=NASTY)]))
    question = Question(
        round="python", topic=NASTY, difficulty="hard", question=f"{NASTY}\n# Question 1\n===\n{NASTY}", hint=NASTY,
        answer=f"</details>\n\n### Question 1\n\n> # quoted\n\nTitle\n---\n\n| `a | </details>` |\n\n[x]: javascript:1\n\n```\nopen fence {NASTY}",
        setup="```\n</details>\n````", code="x = '```'\n</details>", output=NASTY, tested="not_tested", test_note=NASTY,
        points=[NASTY, NASTY], requirement_ids=["R1"], language="python")
    research = Research(note=NASTY, findings=[Finding(text=NASTY, url="javascript:alert(1)", title=NASTY),
                                              Finding(text="t", url='https://example.com/") <b>', title=NASTY)])
    match = ResumeMatch(summary=NASTY, matches=[Match(requirement_id="R1", status="missing", comment=NASTY, question=NASTY, quote=NASTY)])
    return job, [question], research, match


def test_nasty_text_cannot_break_the_markdown():
    text = to_markdown(*nasty_guide())
    plain = outside_code(text)
    assert set(re.findall(r"<[^>\n]*>", plain)) == {"<details>", "</details>", "<summary>", "</summary>"}
    assert plain.count("<details>") == plain.count("</details>") == 2
    assert re.findall(r"(?<!\\)\[(?:\\.|[^\]\\])*\]\(([^)]*)\)", plain) == ["#question-1", "#question-1", "https://example.com/%22%29%20%3Cb%3E"]
    assert len(re.findall(r"^### Question 1$", plain, re.M)) == 1
    assert not re.search(r"^[\s>]*(# quoted|===|---)\s*$", plain, re.M)
    for row in re.findall(r"^\| .*(?:Must have|Missing).*$", plain, re.M):
        assert len(re.findall(r"(?<!\\)\|", row)) in (4, 6)


def test_nasty_text_cannot_break_the_pdf():
    text = pdf_text(to_pdf(*nasty_guide()))
    assert "</details>" in text and "<script>alert(1)</script>" in text


def test_a_fence_is_longer_than_the_backticks_inside(question):
    assert "`````python\n```\n````\n`````" in export._md_code("```\n````", "python")


def test_code_stays_as_written_in_the_answer(job, question):
    question.answer = "Use `a < b && c[0]`:\n\n1. First\n   ```sql\n   SELECT '<b>'\n     FROM t;\n   ```\n2. Then **stop**, 5 < 6."
    text = to_markdown(job, [question])
    assert "`a < b && c[0]`" in text and "```sql\nSELECT '<b>'\n  FROM t;\n```" in text and "2. Then **stop**, 5 &lt; 6." in text


@pytest.mark.parametrize("kind", ["md", "pdf"])
def test_a_job_without_anything(kind):
    job = Job(source=Source(text="x"))
    text = to_markdown(job, []) if kind == "md" else pdf_text(to_pdf(job, [], Research(), ResumeMatch()))
    assert "Untitled job" in text and "No questions have been written yet." in text


def test_pdf_has_the_content_and_page_numbers(job, question):
    text = " ".join(pdf_text(to_pdf(*full(job, question))).split())
    for part in ("Northwind Bank", "8 January 2027", "Requirements and questions", "1. Motivation (easy)", "ROW_NUMBER()",
                 "Code (tested)", "Code (not tested: QUALIFY is not in SQLite)", "Handles ties", "March 2026", "Airflow", "JD Agent", "Page 1"):
        assert part in text


def test_pdf_links_only_to_web_addresses(job, question):
    pages = PdfReader(BytesIO(to_pdf(*nasty_guide()))).pages
    links = [a.get_object()["/A"]["/URI"] for page in pages for a in page.get("/Annots", [])]
    assert links and all(link.startswith("https://example.com/") for link in links)


@pytest.mark.parametrize("system_fonts", [True, False])
def test_pdf_shows_all_scripts_or_says_question_mark(job, question, system_fonts, monkeypatch):
    if not system_fonts:
        only_bundled = {name: [f for f in files if "reportlab" in str(f)] for name, files in export.FONT_FILES.items()}
        monkeypatch.setattr(export, "FONT_FILES", only_bundled)
    export._fonts.cache_clear()
    export._glyph.cache_clear()
    try:
        question.question = "Pay ₹30 — café → नमस्ते \U0001f600 \ud800 \x00 end"
        question.code = "print('₹ → é नमस्ते')"
        text = pdf_text(to_pdf(job, [question]))
        assert "—" in text and "café" in text and "end" in text
        assert ("₹30" in text and "नमस" in text) if export._fonts().get("Rupee") else "Rs 30" in text
    finally:
        export._fonts.cache_clear()
        export._glyph.cache_clear()


def test_long_code_and_long_words_fit(job, question):
    question.code = "\n".join(f"value_{n} = {n}" for n in range(200)) + "\nlong = '" + "abcdefghij" * 40 + "'"
    question.answer = "w" * 900 + " **" + "b" * 300 + "** `" + "c" * 300 + "`"
    job.details.requirements[0].text = "word " * 1500 + "y" * 400
    data = to_pdf(job, [question])
    text = pdf_text(data)
    assert all(f"value_{n} = {n}" in text for n in range(200))
    assert re.sub(r"\s", "", text).count("abcdefghij") == 40
    assert re.sub(r"\s|JD Agent|Page \d+", "", text).count("w" * 900) == 1  # a page can end inside the word


def test_wrapped_code_keeps_every_character():
    line = "    SELECT " + ", ".join(f"column_{n}" for n in range(60))
    parts = export._wrap(line)
    assert len(parts) > 1 and "".join(parts) == line
