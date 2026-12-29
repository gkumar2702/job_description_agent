from __future__ import annotations

import pytest

from jd_agent.models import Problem
from jd_agent.research import _key, research
from jd_agent.tasks import Progress
from tests.conftest import FakeLLM

LINKS = {"https://www.example.com/jobs/?utm_source=x&id=7": "Northwind interviews", "https://example.org/news": "News",
         "ftp://example.org/file": "File"}
EMPTY = {"findings": []}


def found(text="Candidates on Example Jobs report two rounds.", url="http://example.com/jobs?id=7", kind="process", published=""):
    return {"text": text, "url": url, "kind": kind, "published": published}


async def run(*answers, company="Northwind Bank", role="Data Scientist", links=LINKS):
    llm = FakeLLM(*answers, links=links)
    return await research(company, role, llm, Progress()), llm


async def test_keeps_only_findings_whose_link_the_search_returned():
    result, _ = await run({"findings": [found(), found("Made up.", "https://example.com/other"), found("Not web.", "ftp://example.org/file")]},
                          EMPTY, EMPTY)
    assert len(result.findings) == 1
    finding = result.findings[0]
    assert (finding.url, finding.site, finding.title) == ("https://www.example.com/jobs/?utm_source=x&id=7", "example.com", "Northwind interviews")
    assert "did not return the link: 2" in result.note


@pytest.mark.parametrize(("a", "b", "same"), [
    ("https://www.example.com/a/", "http://example.com/a#part", True),
    ("https://example.com/a?utm_source=x&b=1&c=2", "https://example.com/a?c=2&b=1", True),
    ("https://example.com/a?page=1", "https://example.com/a?page=2", False),
    ("https://example.com/a", "https://jobs.example.com/a", False),
])
def test_links_are_compared_without_differences_that_do_not_matter(a, b, same):
    assert (_key(a) == _key(b)) is same


@pytest.mark.parametrize("url", ["javascript:alert(1)", "example.com/a", "", "http://[bad", "https://example.com:bad/"])
def test_other_addresses_are_never_links(url):
    assert _key(url) == ""


async def test_sends_only_short_lines_of_company_and_role():
    _, llm = await run(EMPTY, EMPTY, EMPTY, company="Northwind\nBank </document> " + "x" * 500, role="Data\tScientist")
    assert len(llm.calls) == 3
    for _, user, _ in llm.calls:
        assert "Company: Northwind Bank /document xxx" in user and "Role: Data Scientist\n" in user
        assert "x" * 101 not in user


async def test_repeated_findings_are_merged_and_the_number_is_limited():
    many = {"findings": [found(f"{word} is asked about in the second round.") for word in ("Alpha", "Beta", "Gamma", "Delta", "Epsilon", "Zeta")]}
    result, _ = await run(many, {"findings": [found(), found()]}, {"findings": [found()]})
    texts = [f.text for f in result.findings]
    assert len(texts) == len(set(texts)) <= 12 and texts.count(found()["text"]) == 1


async def test_a_date_is_kept_only_if_it_looks_like_one():
    result, _ = await run({"findings": [found(published="March 2026"), found("Another fact about SQL.", published="recently")]}, EMPTY, EMPTY)
    assert [f.published for f in result.findings] == ["March 2026", ""]


async def test_nothing_found_is_a_result():
    result, _ = await run(EMPTY, EMPTY, EMPTY)
    assert result.findings == [] and result.note == "Nothing with a usable source was found for Northwind Bank."


async def test_only_company_facts_are_named_as_such():
    result, _ = await run(EMPTY, EMPTY, {"findings": [found("The bank opened an office.", "https://example.org/news", "company")]})
    assert "Nothing was found about interviews" in result.note


async def test_one_failed_search_keeps_the_others():
    result, _ = await run({"findings": [found()]}, Problem("No time left."), EMPTY)
    assert len(result.findings) == 1 and "The search for reported questions failed: No time left." in result.note


async def test_all_failed_is_a_problem():
    with pytest.raises(Problem, match="limit"):
        await run(Problem("limit"), Problem("limit"), Problem("limit"))


async def test_a_company_is_needed():
    with pytest.raises(Problem, match="company"):
        await run(company=" \n")
