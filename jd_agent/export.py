"""Writes the preparation guide as Markdown or PDF."""

from __future__ import annotations

import re
import textwrap
from collections.abc import Iterator
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from urllib.parse import quote, urlsplit
from xml.sax.saxutils import escape

import reportlab
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFError, TTFont
from reportlab.platypus import (
    CondPageBreak,
    Flowable,
    LongTable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    TableStyle,
    XPreformatted,
)

from .models import FACTS, ROUNDS, Interview, Job, Question, Research, ResumeMatch

KINDS = {"must": "Must have", "nice": "Nice to have", "duty": "What you would do"}
STATUS = {"shown": "Shown", "partly": "Partly shown", "missing": "Missing"}
HOW_TO = ("Answer each question aloud or on paper before you open the answer.",
          "Tick a question in the contents when you can answer it without help, and repeat the others.")
NO_QUESTIONS = "No questions have been written yet."


# Shared by both formats

def _clean(text: str) -> str:
    """Without control characters and broken Unicode, which PDF and UTF-8 can't hold."""
    text = text.encode("utf-8", "replace").decode().replace("\r\n", "\n").replace("\r", "\n")
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029]", " ", text)


def _line(text: str) -> str:
    return " ".join(_clean(text).split())


def _url(url: str) -> str:
    """The address, safe inside Markdown and XML. Empty unless it is http or https."""
    try:
        parts = urlsplit(url.strip())
        if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
            return ""
    except ValueError:
        return ""
    return quote(_clean(url).strip(), safe="%/:?#=&@+,;!$*~[]")


def _findings_title(research: Research) -> str:
    """With the name that was searched, because the job's company can be corrected later."""
    return f"Company findings: {_line(research.company)}" if research.company else "Company findings"


def _facts(job: Job) -> list[tuple[str, str]]:
    facts = [(name.replace("_", " ").capitalize(), _line(getattr(job.details, name).value)) for name in FACTS] if job.details else []
    if job.interviews:
        facts.append(("Interviews", "; ".join(map(_interview, job.interviews))))
    return [(name, value) for name, value in facts if value]


def _interview(interview: Interview) -> str:
    when = f"{interview.on.day} {interview.on:%B %Y}" if interview.on else "no date"
    state = {"waiting": "waiting for the result"}.get(interview.result, interview.result)
    return ", ".join(part for part in (f"{ROUNDS.get(interview.round, 'Interview')}: {when}", interview.time, state) if part)


def _by_round(questions: list[Question]) -> list[tuple[str, list[tuple[int, Question]]]]:
    """The questions grouped by round, numbered from 1 in that order."""
    groups, number = [], 0
    for key, name in ROUNDS.items():
        if chosen := [q for q in questions if q.round == key]:
            groups.append((name, list(enumerate(chosen, number + 1))))
            number += len(chosen)
    return groups


def _tested(question: Question) -> str:
    if question.tested == "not_tested":
        return f"not tested: {_line(question.test_note) or 'no reason was recorded'}"
    return question.tested


def _blocks(text: str) -> Iterator[tuple[bool, str, str]]:
    """Split Markdown into (is code, language, text)."""
    lines: list[str] = []
    fence = language = ""
    for line in _clean(text).split("\n"):
        mark = re.match(r"\s*(`{3,}|~{3,})\s*([\w+#-]*)([^`]*)$", line)
        if not fence and mark:
            yield False, "", "\n".join(lines)
            lines, fence, language = [], mark[1], mark[2][:20]
        elif fence and mark and mark[1].startswith(fence) and not (mark[2] or mark[3].strip()):
            yield True, language, textwrap.dedent("\n".join(lines))
            lines, fence = [], ""
        else:
            lines.append(line)
    yield bool(fence), language if fence else "", "\n".join(lines)


# Markdown

def to_markdown(job: Job, questions: list[Question], research: Research | None = None,
                match: ResumeMatch | None = None) -> str:
    groups = _by_round(questions)
    out = [f"# {_plain(job.title)}: interview guide"]
    if facts := _facts(job):
        out.append("\n".join(f"- **{name}:** {_plain(value)}" for name, value in facts))
    out += ["## How to use this guide", "\n".join(f"{n}. {text}" for n, text in enumerate(HOW_TO, 1)), "## Contents"]
    for name, numbered in groups:
        out += [f"**{name}**", "\n".join(f"- [ ] [Question {n}](#question-{n}): {_plain(q.topic)} ({q.difficulty})" for n, q in numbered)]
    if not groups:
        out.append(NO_QUESTIONS)
    if job.details and job.details.requirements:
        rows = [(_plain(r.text), KINDS[r.kind], ", ".join(f"[{n}](#question-{n})" for n in _asked(r.id, groups)) or "none")
                for r in job.details.requirements]
        out += ["## Requirements and questions", _md_table(("Requirement", "Kind", "Questions"), rows)]
    for name, numbered in groups:
        out.append(f"## {name}")
        for number, question in numbered:
            out += _md_question(number, question)
    if research:
        out += [f"## {_plain(_findings_title(research))}", *([_plain(research.note)] if research.note else [])]
        if research.findings:
            out.append("\n".join(f"- {_plain(f.text)} {_md_source(f.title or f.site, f.url, f.published)}" for f in research.findings))
    if match:
        texts = _requirement_texts(job)
        rows = [(_plain(texts.get(m.requirement_id, m.requirement_id)), STATUS[m.status], _plain(m.quote), _plain(m.comment),
                 _plain(m.question)) for m in match.matches]
        out += ["## Resume match", _plain(match.summary),
                _md_table(("Requirement", "Resume", "Words in the resume", "Comment", "Likely question"), rows)]
    return "\n\n".join(part for part in out if part) + "\n"


def _md_question(number: int, q: Question) -> list[str]:
    # The heading is only the number, so the link to it is the same in every Markdown viewer.
    out = [f"### Question {number}", f"**{_plain(q.topic)}** ({q.difficulty})", _md_text(q.question)]
    if q.setup:
        out += ["Setup code:", _md_code(q.setup, q.language)]
    if q.hint:
        out += ["<details>\n<summary>Hint</summary>", _md_text(q.hint), "</details>"]
    out += ["<details>\n<summary>Answer</summary>", _md_text(q.answer)]
    if q.code:
        out += [f"Code ({_plain(_tested(q))}):" if q.tested else "Code:", _md_code(q.code, q.language)]
    if q.output:
        out += ["Output:", _md_code(q.output, "text")]
    if q.points:
        out += ["What an interviewer looks for:", "\n".join(f"- {_md_line(_line(p))}" for p in q.points)]
    return [*out, "</details>"]


def _md_source(title: str, url: str, published: str) -> str:
    link = f"[{_plain(title) or 'source'}]({_url(url)})" if _url(url) else _plain(title)
    details = ", ".join(part for part in (link, _plain(published)) if part)
    return f"({details})" if details else ""


def _md_table(head: tuple[str, ...], rows: list[tuple[str, ...]]) -> str:
    return "\n".join(f"| {' | '.join(row)} |" for row in (head, ("---",) * len(head), *rows))


def _md_code(text: str, language: str) -> str:
    text = _clean(text).strip("\n")
    fence = "`" * max([3, *(len(run) + 1 for run in re.findall(r"`+", text))])
    return f"{fence}{language}\n{text}\n{fence}"


def _plain(text: str) -> str:
    """One line in which nothing is Markdown or HTML. Also safe in a table cell."""
    text = re.sub(r"([\\`*_\[\]~$])", r"\\\1", escape(_line(text)).replace("|", "&#124;"))
    return re.sub(r"^(\d*)([-+=#.)])", r"\1\\\2", text)


def _md_text(text: str) -> str:
    """Markdown from Claude: lists, bold and code stay. HTML, links and headings become plain text."""
    out = []
    for is_code, language, body in _blocks(text):
        if is_code:
            out.append(_md_code(body, language))
        else:
            out.append("\n".join(_md_line(line) for line in body.split("\n")).strip("\n"))
    return "\n\n".join(part for part in out if part.strip())


# An escaped character, a code span that ends on the same line, or a character that could start something.
_TOKEN = re.compile(r"(?P<escaped>\\[!-/:-@\[-`{-~])|(?P<span>(?<!`)(?P<run>`+)(?!`).+?(?<!`)(?P=run)(?!`))|[&<\[`$]")


def _md_line(line: str) -> str:
    def safe(match: re.Match[str]) -> str:
        text = match[0]
        if match["escaped"]:
            return text
        if match["span"]:
            # In a table row a pipe ends the code span early, and the rest would be read as HTML.
            return _plain(text) if "|" in text and "<" in text else text
        return {"&": "&amp;", "<": "&lt;"}.get(text, "\\" + text)

    line = _TOKEN.sub(safe, line)
    # Headings would appear between the questions. A line of = or - turns the line above into a heading.
    return re.sub(r"^((?:[\s>]|[-*+]\s|\d+[.)]\s)*)(#{1,6}(?:\s|$)|=+\s*$|-+\s*$)", r"\1\\\2", line)


def _asked(requirement_id: str, groups: list[tuple[str, list[tuple[int, Question]]]]) -> list[int]:
    return [n for _, numbered in groups for n, q in numbered if requirement_id in q.requirement_ids]


def _requirement_texts(job: Job) -> dict[str, str]:
    return {r.id: r.text for r in job.details.requirements} if job.details else {}


# PDF

SYSTEM_FONTS = Path("/System/Library/Fonts")
OPEN_FONTS = Path(reportlab.__file__).parent / "fonts"
FONT_FILES = {  # the first that exists is used: the file, and the name of the font when the file has several
    "Title": [(SYSTEM_FONTS / "Supplemental/Iowan Old Style.ttc", "IowanOldStyle-Bold"), (OPEN_FONTS / "VeraBd.ttf", "")],
    "Text": [(SYSTEM_FONTS / "Avenir Next.ttc", "AvenirNext-Regular"), (OPEN_FONTS / "Vera.ttf", "")],
    "TextBold": [(SYSTEM_FONTS / "Avenir Next.ttc", "AvenirNext-DemiBold"), (OPEN_FONTS / "VeraBd.ttf", "")],
    "Code": [(SYSTEM_FONTS / "Menlo.ttc", ""), (SYSTEM_FONTS / "Supplemental/Courier New.ttf", "")],
    "Wide": [(SYSTEM_FONTS / "Supplemental/Arial Unicode.ttf", "")],  # Hindi and most other scripts
    "Rupee": [(SYSTEM_FONTS / "SFNS.ttf", "")],  # for fonts without a rupee sign
}
SPELLED = {"₹": "Rs ", "→": "->"}  # for computers without a font that has them
GREY, LINK, SHADE = HexColor("#555555"), "#1a5fb4", HexColor("#f3f4f6")
BRAND, WATERMARK = HexColor("#0a5f6d"), HexColor("#edf3f3")
WIDTH = A4[0] - 36 * mm - 12  # margins, and the 6 points that reportlab adds inside each of them


@lru_cache
def _fonts() -> dict[str, str]:
    """Register the fonts this computer has. Returns our name -> name in reportlab."""
    found = {"Code": "Courier"}  # built into every PDF viewer
    for name, files in FONT_FILES.items():
        for file, wanted in files:
            font = _font(f"Guide{name}", file, wanted)
            if font:
                pdfmetrics.registerFont(font)
                found[name] = f"Guide{name}"
                break
    return found


def _font(name: str, file: Path, wanted: str) -> TTFont | None:
    for index in range(20 if wanted else 1):
        try:
            font = TTFont(name, str(file), subfontIndex=index)
        except (TTFError, OSError):  # no such file, or no more fonts in it
            return None
        if not wanted or font.face.name in (wanted, wanted.encode()):
            return font
    return None


@lru_cache(maxsize=8192)
def _glyph(char: str, font: str) -> tuple[str, str]:
    """(font to use, text to show) for one character, so that no black boxes appear."""
    fonts = _fonts()
    for name in dict.fromkeys((font, "Text", "Wide", "Rupee")):
        if name not in fonts:
            continue
        glyphs = getattr(pdfmetrics.getFont(fonts[name]).face, "charToGlyph", None)
        if ord(char) in glyphs if glyphs is not None else char.isascii():
            return fonts[name], char
    if re.match(r"[\u200b-\u200f\u2060-\u206f\ufe00-\ufe0f\ufeff\u00ad]", char):  # invisible
        return fonts[font], ""
    return fonts[font], SPELLED.get(char, "?")


def _markup(text: str, font: str = "Text") -> str:
    """Plain text as reportlab markup, with a font that has the character for each part."""
    # reportlab does not shape Hindi: the short i has to stand before its consonant.
    text = re.sub(r"([\u0915-\u0939\u0958-\u095f]\u093c?)\u093f", "\u093f\\1", text)
    parts: list[tuple[str, str]] = []
    for char in text:
        name, shown = _glyph(char, font)
        if parts and parts[-1][0] == name:
            parts[-1] = (name, parts[-1][1] + shown)
        else:
            parts.append((name, shown))
    return "".join(f'<font name="{name}">{escape(shown)}</font>' for name, shown in parts if shown)


def _rich(text: str, font: str = "Text") -> str:
    """One paragraph of Markdown: bold and inline code."""
    out = []
    for part in re.split(r"(?<!`)(`[^`]+`)(?!`)|(\*\*(?=\S).+?(?<=\S)\*\*)", text):
        if not part:
            continue
        if part.startswith("`") and part.endswith("`") and len(part) > 2:
            out.append(f'<font size="9">{_markup(part[1:-1], "Code")}</font>')
        elif part.startswith("**") and part.endswith("**") and len(part) > 4:
            out.append(_rich(part[2:-2], "TextBold"))
        else:
            out.append(_markup(re.sub(r"\\([!-/:-@\[-`{-~])", r"\1", part), font))
    return "".join(out)


def _style(name: str, **changes: object) -> ParagraphStyle:
    fonts = _fonts()
    base = {
        "body": {"fontSize": 10, "leading": 14.5, "spaceAfter": 5},
        "title": {"fontName": fonts["Title"], "fontSize": 21, "leading": 24, "spaceAfter": 8},
        "h1": {"fontName": fonts["Title"], "fontSize": 15, "leading": 18, "spaceBefore": 14, "spaceAfter": 6},
        "h2": {"fontName": fonts["TextBold"], "fontSize": 11, "leading": 15, "spaceBefore": 11, "spaceAfter": 3},
        "label": {"fontName": fonts["TextBold"], "fontSize": 8.5, "leading": 12, "spaceBefore": 4, "spaceAfter": 2,
                  "textColor": GREY},
        "cell": {"fontSize": 8.5, "leading": 11.5},
        "code": {"fontName": fonts["Code"], "fontSize": 8, "leading": 11, "backColor": SHADE, "borderPadding": (4, 5, 5, 5),
                 "leftIndent": 5, "rightIndent": 5, "spaceBefore": 6, "spaceAfter": 11},
    }[name]
    return ParagraphStyle(name, **{"fontName": fonts["Text"], **base, **changes})


def to_pdf(job: Job, questions: list[Question], research: Research | None = None,
           match: ResumeMatch | None = None) -> bytes:
    groups = _by_round(questions)
    story: list[Flowable] = [_text(job.title, "title")]
    story += [Paragraph(f"{_markup(name + ': ', 'TextBold')}{_markup(value)}", _style("body", spaceAfter=1)) for name, value in _facts(job)]
    if job.details and job.details.requirements:
        rows = [(r.text, KINDS[r.kind], ", ".join(map(str, _asked(r.id, groups))) or "none") for r in job.details.requirements]
        story += [_text("Requirements and questions", "h1"), _pdf_table(("Requirement", "Kind", "Questions"), rows, (0.56, 0.22, 0.22))]
    if not groups:
        story += [Spacer(1, 8), _text(NO_QUESTIONS, "body")]
    for name, numbered in groups:
        story.append(_text(name, "h1"))
        for number, question in numbered:
            story += _pdf_question(number, question)
    if research:
        story.append(_text(_findings_title(research), "h1"))
        if research.note:
            story.append(_text(research.note, "body"))
        for f in research.findings:
            label = _markup(_line(f.title or f.site) or "source")
            link = f'<a href="{escape(_url(f.url), {chr(34): "%22"})}" color="{LINK}">{label}</a>' if _url(f.url) else label
            date = _markup(f", {_line(f.published)}") if f.published else ""
            story.append(_bullet(f"{_markup(_line(f.text))} ({link}{date})"))
    if match:
        texts = _requirement_texts(job)
        rows = [(texts.get(m.requirement_id, m.requirement_id), STATUS[m.status], m.quote,
                 f"{m.comment} {'Likely question: ' + m.question if m.question else ''}") for m in match.matches]
        story += [_text("Resume match", "h1"), _text(match.summary, "body"),
                  _pdf_table(("Requirement", "Resume", "Words in the resume", "Comment"), rows, (0.25, 0.12, 0.28, 0.35))]
    return _build(story, _line(job.title))


def _logo(canvas, x: float, y: float, height: float, colour: HexColor) -> None:
    """The letters of static/mark.svg, with the lower left corner at x and y."""
    canvas.saveState()
    canvas.translate(x, y + height)
    canvas.scale(height / 46, -height / 46)  # as in the SVG file, y goes down
    canvas.translate(-12, -11)
    canvas.setStrokeColor(colour)
    canvas.setLineWidth(8)
    j, d = canvas.beginPath(), canvas.beginPath()
    j.moveTo(27, 11)
    j.lineTo(27, 43.5)
    j.arcTo(8, 34, 27, 53, 0, 90)
    j.lineTo(12, 53)
    d.moveTo(34, 15)
    d.lineTo(36.5, 15)
    d.arcTo(22, 15, 51, 44, -90, 180)
    d.lineTo(34, 44)
    canvas.drawPath(j)
    canvas.drawPath(d)
    canvas.restoreState()


def _build(story: list[Flowable], title: str) -> bytes:
    def footer(canvas, doc) -> None:
        # Drawn before the text of the page, so the text is always on top.
        left, right = 18 * mm + 6, A4[0] - 18 * mm - 6  # the edges of the text
        _logo(canvas, right - 45 * mm, 22 * mm, 48 * mm, WATERMARK)
        _logo(canvas, left, 9.2 * mm, 4.2 * mm, BRAND)
        canvas.setFont(_fonts()["TextBold"], 8)
        canvas.setFillColor(GREY)
        canvas.drawString(left + 5.5 * mm, 10 * mm, "JD Agent")
        canvas.setFont(_fonts()["Text"], 8)
        canvas.setFillColor(GREY)
        canvas.drawRightString(right, 10 * mm, f"Page {doc.page}")

    # Headings stay with the first lines below them. keepWithNext would move a whole code block to the next page.
    space = {"h1": 120, "h2": 90, "label": 50}
    spaced: list[Flowable] = []
    for item in story:
        if isinstance(item, Paragraph) and item.style.name in space:
            spaced.append(CondPageBreak(space[item.style.name]))
        spaced.append(item)
    buffer = BytesIO()
    SimpleDocTemplate(buffer, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=18 * mm,
                      title=title, author="JD Agent").build(spaced, onFirstPage=footer, onLaterPages=footer)
    return buffer.getvalue()


def _text(text: str, style: str) -> Paragraph:
    font = "Title" if style in ("title", "h1") else "TextBold" if style in ("h2", "label") else "Text"
    return Paragraph(_markup(_line(text), font), _style(style))


def _bullet(markup: str, sign: str = "•", level: int = 0) -> Paragraph:
    left = 14 + 14 * level
    return Paragraph(markup, _style("body", leftIndent=left, bulletIndent=left - 11, spaceAfter=3), bulletText=sign)


def _pdf_question(number: int, q: Question) -> list[Flowable]:
    out = [_text(f"{number}. {q.topic} ({q.difficulty})", "h2"), *_pdf_text(q.question)]
    if q.setup:
        out += [_text("Setup code", "label"), *_pdf_code(q.setup)]
    if q.hint:
        out += [_text("Hint", "label"), *_pdf_text(q.hint)]
    out += [_text("Answer", "label"), *_pdf_text(q.answer)]
    if q.code:
        out += [_text(f"Code ({_tested(q)})" if q.tested else "Code", "label"), *_pdf_code(q.code)]
    if q.output:
        out += [_text("Output", "label"), *_pdf_code(q.output)]
    if q.points:
        out += [_text("What an interviewer looks for", "label"), *(_bullet(_rich(_line(p))) for p in q.points)]
    return out


def _pdf_table(head: tuple[str, ...], rows: list[tuple[str, ...]], shares: tuple[float, ...]) -> LongTable:
    cells = [[Paragraph(_markup(name, "TextBold"), _style("cell")) for name in head]]
    cells += [[Paragraph(_markup(_line(cell)), _style("cell")) for cell in row] for row in rows]
    # splitInRow: a row can be taller than a page
    return LongTable(cells, colWidths=[WIDTH * share for share in shares], repeatRows=1, splitInRow=1, style=TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"), ("BACKGROUND", (0, 0), (-1, 0), SHADE),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, HexColor("#d0d3d8")),
        ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))


def _pdf_text(text: str) -> list[Flowable]:
    """Simple Markdown: paragraphs, lists, bold, code. Tables are shown as they are written."""
    out: list[Flowable] = []
    for is_code, _, body in _blocks(text):
        out += _pdf_code(body) if is_code else _pdf_paragraphs(body)
    return out


def _pdf_paragraphs(text: str) -> list[Flowable]:
    out: list[Flowable] = []
    for block in re.split(r"\n\s*\n", text):
        # Each group is a list item, a heading, a table, or lines that belong to the paragraph above them.
        groups: list[list[str]] = []
        for line in filter(str.strip, block.split("\n")):
            table = line.lstrip().startswith("|")
            starts = re.match(r"\s*([-*+]|\d+[.)])\s|\s*#{1,6}\s", line) or table != (bool(groups) and groups[-1][0].lstrip().startswith("|"))
            after_heading = groups and re.match(r"\s*#{1,6}\s", groups[-1][0])
            if starts or after_heading or not groups:
                groups.append([line])
            else:
                groups[-1].append(line)
        for lines in groups:
            joined = " ".join(line.strip() for line in lines)
            if joined.startswith("|"):
                out += _pdf_code("\n".join(lines))
            elif item := re.match(r"([-*+]|\d+[.)])\s+(.*)", joined):
                indent = len(lines[0].expandtabs(4)) - len(lines[0].expandtabs(4).lstrip())
                out.append(_bullet(_rich(item[2]), item[1] if item[1][0].isdigit() else "•", min(indent // 2, 2)))
            elif heading := re.match(r"#{1,6}\s+(.*)", joined):
                out.append(Paragraph(_rich(heading[1], "TextBold"), _style("body", keepWithNext=1)))
            else:
                out.append(Paragraph(_rich(joined), _style("body")))
    return out


def _pdf_code(text: str) -> list[Flowable]:
    lines = [part for line in _clean(text).strip("\n").split("\n") for part in _wrap(line.expandtabs(4))]
    if not any(lines):
        return []
    return [XPreformatted("\n".join(_markup(line, "Code") or " " for line in lines), _style("code"))]


def _wrap(line: str) -> list[str]:
    """Break a line of code that is wider than the page, at a space if there is one near the end."""
    size, limit = _style("code").fontSize, WIDTH - 12
    out: list[str] = []
    start, width, position = 0, 0.0, 0
    while position < len(line):
        font, shown = _glyph(line[position], "Code")
        width += pdfmetrics.stringWidth(shown, font, size)
        if width > limit and position > start:
            space = line.rfind(" ", start + (position - start) // 2, position)
            position = space + 1 if space > 0 else position
            out.append(line[start:position])
            start, width = position, 0.0
        else:
            position += 1
    return [*out, line[start:]]
