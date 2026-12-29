"""Reading files, pasted text and emails."""

from __future__ import annotations

import io
import zipfile
from email.message import EmailMessage

import pytest
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen.canvas import Canvas

from jd_agent import reader
from jd_agent.models import Problem

JOB = "Data Analyst at Northwind Bank in Pune. You have 4-6 years of experience with SQL and Python."
W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
MC = 'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"'


def docx(body: str, start: str = "") -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", f"{start}<w:document {W} {MC}><w:body>{body}</w:body></w:document>")
    return out.getvalue()


def par(text: str, props: str = "") -> str:
    return f"<w:p>{props}<w:r><w:t>{text}</w:t></w:r></w:p>"


def pdf(*pages: str, password: str = "", owner_only: bool = False) -> bytes:
    out = io.BytesIO()
    canvas = Canvas(out)
    for page in pages:
        canvas.drawString(50, 700, page)
        canvas.showPage()
    canvas.save()
    if not password:
        return out.getvalue()
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(out.getvalue())))
    writer.encrypt("" if owner_only else password, password, algorithm="RC4-128")
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def mail(plain: str = "", html: str = "", subject: str = "Data Analyst role") -> EmailMessage:
    message = EmailMessage()
    message["Subject"], message["From"] = subject, "Asha Rao <asha@talent.example>"
    message.set_content(plain)
    if html:
        message.add_alternative(html, subtype="html")
    return message


# Files


def test_pdf():
    source = reader.read_file("Data_Analyst.pdf", pdf(JOB, "Second page with more details"))
    assert "Northwind Bank in Pune" in source.text and "Second page" in source.text
    assert (source.kind, source.title) == ("file", "Data_Analyst")


def test_type_comes_from_the_content():
    assert "Northwind" in reader.read_file("upload", pdf(JOB)).text
    assert "Northwind" in reader.read_file("job.pdf", docx(par(JOB))).text


def test_pdf_that_only_restricts_printing_can_be_read():
    assert "Northwind" in reader.read_file("a.pdf", pdf(JOB, password="x", owner_only=True)).text


@pytest.mark.parametrize(("name", "data", "message"), [
    ("a.pdf", pdf(JOB, password="secret"), "password"),
    ("a.pdf", pdf(""), "scan"),
    ("a.pdf", pdf(JOB)[:300], "damaged"),
    ("a.pdf", b"hello " * 20, "damaged"),
    ("a.pdf", pdf(*["page"] * 51), "51 pages"),
    ("a.docx", b"hello " * 20, "damaged"),
    ("a.docx", docx(par(JOB))[:200], "damaged"),
    ("a.docx", docx("<w:p>"), "damaged"),
    ("a.docx", docx(""), "almost no text"),
    ("a.doc", b"\xd0\xcf\x11\xe0" + b"x" * 100, r"\.docx or PDF"),
    ("a.png", b"\x89PNG" + b"x" * 100, r"PDF, Word \(\.docx\), text"),
    ("a.rtf", b"{\\rtf1 " + JOB.encode(), "type of file"),
    ("a.txt", bytes(range(1, 30)) * 20, "readable text"),
    ("a.txt", b"", "empty"),
    ("a.txt", b"  \n ", "empty"),
    ("a.txt", b"Short text", "almost no text"),
    ("a.txt", b"word " * 13_000, "limit is 60,000"),
])
def test_files_that_cannot_be_used(name, data, message):
    with pytest.raises(Problem, match=message):
        reader.read_file(name, data)


def test_other_zip_file():
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr("xl/workbook.xml", "<x/>")
    with pytest.raises(Problem, match="not a Word file"):
        reader.read_file("a.xlsx", out.getvalue())


def test_docx_paragraphs_lists_tables_and_text_boxes():
    row = "<w:tr>" + "".join(f"<w:tc>{par(c)}</w:tc>" for c in ("Location", "Pune")) + "</w:tr>"
    layout = f"<w:tr><w:tc>{par('Skills')}{par('SQL')}</w:tc><w:tc>{par('Python')}</w:tc></w:tr>"
    box = (f"<w:p><w:r><mc:AlternateContent><mc:Choice><w:txbxContent>{par('In a box')}</w:txbxContent></mc:Choice>"
           f"<mc:Fallback><w:txbxContent>{par('In a box')}</w:txbxContent></mc:Fallback></mc:AlternateContent></w:r></w:p>")
    numbered = par("Write SQL", "<w:pPr><w:numPr/></w:pPr>")
    deleted = "<w:p><w:del><w:r><w:delText>Old text</w:delText></w:r></w:del></w:p>"
    text = reader.read_file("a.docx", docx(par(JOB) + numbered + f"<w:tbl>{row}{layout}</w:tbl>" + box + deleted)).text
    lines = text.splitlines()
    assert JOB in lines and "- Write SQL" in lines and "Location | Pune" in lines
    assert "Skills" in lines and "SQL" in lines and "Python" in lines
    assert text.count("In a box") == 1 and "Old text" not in text


def test_docx_zip_bomb(monkeypatch):
    monkeypatch.setattr(reader, "MAX_XML", 10_000)
    with pytest.raises(Problem, match="too large"):
        reader.read_file("a.docx", docx(par("a" * 50_000)))


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16"])
def test_docx_entity_expansion(encoding):
    start = '<!DOCTYPE x [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;">]>'
    document = f'<?xml version="1.0" encoding="{encoding}"?>{start}<w:document {W}>{par("&b;")}</w:document>'
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr("word/document.xml", document.encode(encoding))
    with pytest.raises(Problem, match="not allowed"):
        reader.read_file("a.docx", out.getvalue())


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "utf-16-le", "utf-16-be", "cp1252"])
def test_text_encodings(encoding):
    text = f"{JOB} The café team’s budget is €5 million."
    assert reader.read_file("job.txt", text.encode(encoding)).text == text


def test_resume_does_not_need_job_words():
    assert reader.read_file("cv.md", b"Asha Rao, data analyst since 2019. Lives in Pune.").text


# Pasted text


def test_paste_is_cleaned():
    text = "4\u20116\u00a0years\u202fof  SQL\u200b\r\n\r\n\r\n\r\n•\tLives in Pune\ud800\x00\n" + JOB
    assert reader.read_paste(text, " My  job ").text == f"4-6 years of SQL\n\n• Lives in Pune\n{JOB}"
    assert reader.read_paste(text, " My  job ").title == "My job"


def test_paste_limits():
    with pytest.raises(Problem, match="too short"):
        reader.read_paste("Data Analyst, Pune" + " " * 100)
    with pytest.raises(Problem, match="60,000"):
        reader.read_paste("a" * 60_001)


# Email


def test_plain_email():
    source = reader.read_file("mail.eml", mail(JOB * 3, f"<p>{JOB * 3}</p>").as_bytes())
    assert source.text == JOB * 3
    assert (source.kind, source.title, source.sender) == ("email", "Data Analyst role", "Asha Rao <asha@talent.example>")


def test_html_is_used_when_the_plain_part_is_useless():
    html = f"""<html><head><title>x</title><style>p {{color: red}}</style></head><body>
      <div style="display: none">Preview text</div><script>var a = "<p>no</p>";</script>
      <h1>Data&nbsp;Analyst</h1><p>{JOB}<br>Second
      line</p><ul><li>Write SQL</li><li><p>Explain results</p></li></ul>
      <table><tr><td>Location</td><td>Pune</td></tr><tr><td><p>Salary</p></td><td><p>20 LPA</p></td></tr></table>
      <a href="https://track.example/{"x" * 200}">Apply</a></body></html>"""
    text = reader.read_message(mail("Your email program can't show this message.", html).as_bytes()).text
    lines = text.splitlines()
    for line in ("Data Analyst", JOB, "Second line", "- Write SQL", "- Explain results", "Location | Pune", "Salary", "20 LPA", "Apply"):
        assert line in lines
    for word in ("color", "Preview", "var a", "track.example", "can't show"):
        assert word not in text


def test_hidden_element_without_end_does_not_hide_the_job():
    assert JOB in reader.html_to_text(f'<div style="display:none">Preview<p>{JOB}</p>')


def test_footer_and_tracking_links_go_and_job_text_stays():
    body = f"""{JOB}
Own the unsubscribe page and the email preference centre.
(c) Finished a degree after 2019
Apply: https://jobs.example.com/123
Track <https://click.example/{"a" * 150}>
> Quoted line about SQL
Unsubscribe
Click here to unsubscribe from these emails
You are receiving this email because you have an account
View this email in your browser
Privacy Policy | Terms of Service
© Talent Example 2026"""
    assert reader.read_message(mail(body).as_bytes()).text == f"""{JOB}
Own the unsubscribe page and the email preference centre.
(c) Finished a degree after 2019
Apply: https://jobs.example.com/123
Track
Quoted line about SQL"""


def test_encoded_headers():
    raw = "Subject: =?UTF-8?B?UsO0bGU=?= =?UTF-8?Q?_f=C3=BCr_SQL?=\r\nFrom: Zoë <z@a.example>\r\n\r\n".encode() + JOB.encode()
    source = reader.read_message(raw)
    assert (source.title, source.sender) == ("Rôle für SQL", "Zoë <z@a.example>")


def test_unknown_charset():
    raw = b"Subject: x\r\nContent-Type: text/plain; charset=made-up\r\nContent-Transfer-Encoding: 8bit\r\n\r\n" + f"{JOB} café".encode()
    assert reader.read_message(raw).text == f"{JOB} café"


def test_attachment_is_read_when_the_body_is_short():
    message = mail("Hi, please see the attached job description.")
    message.add_attachment(docx(par(JOB)), maintype="application", subtype="octet-stream", filename="JD.docx")
    message.add_attachment(b"GIF89a", maintype="image", subtype="gif", filename="logo.gif")
    text = reader.read_message(message.as_bytes()).text
    assert text.startswith("Hi, please see") and f"Attachment: JD.docx\n{JOB}" in text and "logo" not in text


def test_attachment_is_left_out_when_the_body_is_long():
    message = mail("\n".join([JOB] * 20))
    message.add_attachment(b"Our brochure " * 20, maintype="text", subtype="plain", filename="brochure.txt")
    assert "brochure" not in reader.read_message(message.as_bytes()).text


def test_unreadable_attachment_is_mentioned():
    message = mail("Hi, please see the attached job description for the analyst role.")
    message.add_attachment(pdf(JOB, password="x"), maintype="application", subtype="pdf", filename="JD.pdf")
    assert "[The attachment JD.pdf could not be read. The PDF has a password." in reader.read_message(message.as_bytes()).text
    message = mail("See attached.")
    message.add_attachment(pdf(JOB, password="x"), maintype="application", subtype="pdf", filename="JD.pdf")
    with pytest.raises(Problem, match=r"JD\.pdf could not be read"):
        reader.read_message(message.as_bytes())


def test_forwarded_as_attachment():
    message = mail("FYI")
    message.add_attachment(mail(JOB, subject="Analyst at Northwind"))
    text = reader.read_message(message.as_bytes()).text
    assert "Analyst at Northwind" in text and JOB in text


def test_email_without_text():
    with pytest.raises(Problem, match="almost no text"):
        reader.read_message(mail("Hi").as_bytes())


def test_reading_apart_gives_the_same_result():
    text = b"We need an analyst in Pune with SQL and Python for the payments team."
    assert reader.read_apart("file", "job.txt", text) == reader.read_file("job.txt", text)
    with pytest.raises(Problem, match="can't be read"):
        reader.read_apart("file", "job.png", b"x" * 100)


@pytest.mark.parametrize("email", [
    b"Subject: x\n\n" + b" " * 200_000 + b"end",
    b"Content-Type: text/html\n\n" + b"<!--" * 200_000,
    b"Content-Type: message/rfc822\n\n" * 5000 + b"text",
])
def test_hostile_emails_are_stopped(email, monkeypatch):
    monkeypatch.setattr(reader, "SECONDS", 2)
    with pytest.raises(Problem):
        reader.read_apart("email", "", email)
