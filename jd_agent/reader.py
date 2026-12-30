"""Turns a pasted text, PDF, Word, text or email file into plain text."""

from __future__ import annotations

import io
import json
import logging
import re
import subprocess
import sys
import zipfile
from email import message_from_bytes
from email.header import decode_header
from email.message import Message
from html.parser import HTMLParser
from pathlib import PurePath
from typing import Literal
from xml.parsers import expat

from pypdf import PdfReader
from pypdf.errors import FileNotDecryptedError

from .models import Problem, Source

MAX_BYTES = 10 * 1024 * 1024
MAX_CHARS = 60_000
MAX_PAGES = 50
MAX_XML = 20 * 1024 * 1024  # unpacked size of the text part of a Word file
MIN_FILE, MIN_PASTE = 40, 80
SHORT_BODY = 1500  # below this, a job description is more likely in the attachment

TYPES = "Use a PDF, Word (.docx), text (.txt, .md) or email (.eml) file, or paste the text."
OLE = b"\xd0\xcf\x11\xe0"  # old Office files, and Office files with a password

SECONDS = 20


def read_apart(kind: Literal["file", "email"], name: str, data: bytes) -> Source:
    """Read a file or email in a process of its own, because a hostile one can keep Python busy for minutes.
    Blocking, the API calls it in a thread."""
    command = [sys.executable, "-m", "jd_agent.reader", kind, name]
    try:
        done = subprocess.run(command, input=data, capture_output=True, timeout=SECONDS, check=False)
        answer = json.loads(done.stdout)
    except subprocess.TimeoutExpired:
        raise Problem(f"The {kind} could not be read within {SECONDS} seconds. Paste the text instead.") from None
    except ValueError:  # it crashed, for example because parts are nested thousands of times
        raise Problem(f"The {kind} is damaged or too complicated. Paste the text instead.") from None
    if "problem" in answer:
        raise Problem(answer["problem"])
    return Source.model_validate(answer)


def _main(kind: str, name: str) -> None:
    data = sys.stdin.buffer.read()
    try:
        answer = (read_message(data) if kind == "email" else read_file(name, data)).model_dump()
    except Problem as exc:
        answer = {"problem": str(exc)}
    print(json.dumps(answer))


# Files


def read_file(name: str, data: bytes) -> Source:
    """Read an uploaded file. Raises Problem when there is no usable text."""
    if not data.strip():
        raise Problem("The file is empty.")
    if len(data) > MAX_BYTES:
        raise Problem("The file is larger than 10 MB.")
    if PurePath(name).suffix.lower() == ".eml" and not data.startswith((b"%PDF-", b"PK\x03\x04", OLE)):
        return read_message(data)
    text = tidy(_file_text(name, data))
    if len(text) < MIN_FILE:
        raise Problem("The file has almost no text. Check that it is the right file, or paste the text.")
    return Source(text=_limit(text), title=_line(PurePath(name).stem), kind="file")


def _file_text(name: str, data: bytes) -> str:
    suffix = PurePath(name).suffix.lower()
    if data.startswith(b"%PDF-") or (suffix == ".pdf" and b"%PDF-" in data[:1024]):
        return _pdf(data)
    if data.startswith(b"PK\x03\x04"):
        return _docx(data)
    if data.startswith(OLE):
        raise Problem("This is an old Word file (.doc) or a file with a password. "
                      "Save it as .docx or PDF without a password, then add it again.")
    if suffix in (".pdf", ".docx"):
        raise Problem(f"The file is damaged or is not a real {suffix} file. Save it again, or paste the text.")
    if suffix in (".txt", ".text", ".md", ".markdown") and not data.startswith(b"{\\rtf"):
        text = decode(data)
        if len(re.findall(r"[\x00-\x08\x0e-\x1f\ufffd]", text)) > len(text) / 100:
            raise Problem(f"The file does not contain readable text. {TYPES}")
        return text
    raise Problem(f"This type of file can't be read. {TYPES}")


def _pdf(data: bytes) -> str:
    logging.getLogger("pypdf").setLevel(logging.ERROR)  # it logs a line for each small defect
    try:
        pdf = PdfReader(io.BytesIO(data))
        if pdf.is_encrypted and not pdf.decrypt(""):
            raise FileNotDecryptedError
        pages = len(pdf.pages)
        parts: list[str] = []
        for page in pdf.pages if pages <= MAX_PAGES else []:
            parts.append(page.extract_text() or "")
            if sum(map(len, parts)) > 2 * MAX_CHARS:
                break  # too long already
    except FileNotDecryptedError:
        raise Problem("The PDF has a password. Save a copy without a password, or paste the text.") from None
    except Exception as exc:  # pypdf raises many kinds of errors for damaged files
        raise Problem("The PDF is damaged or can't be read. Save it again as a PDF, or paste the text.") from exc
    if pages > MAX_PAGES:
        raise Problem(f"The PDF has {pages} pages. The limit is {MAX_PAGES}. Add only the pages you need, or paste the text.")
    text = "\n".join(parts)
    if len(re.findall(r"\w", text)) < MIN_FILE / 2:
        raise Problem("The PDF has no readable text. It is probably a scan or an image. Paste the text instead.")
    return text


def _docx(data: bytes) -> str:
    damaged = "The Word file is damaged. Save it again, or paste the text."
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if "word/document.xml" not in archive.namelist():
                raise Problem(f"This is not a Word file. {TYPES}")
            with archive.open("word/document.xml") as part:
                xml = part.read(MAX_XML + 1)
    except Problem:
        raise
    except Exception as exc:  # zipfile and zlib raise many kinds of errors for damaged files
        raise Problem(damaged) from exc
    if len(xml) > MAX_XML:
        raise Problem("The Word file is too large when unpacked. Paste the text instead.")
    try:
        return _WordText().read(xml)
    except expat.ExpatError as exc:
        raise Problem(damaged) from exc


class _WordText:
    """Collects the text of word/document.xml. Text boxes and tables can be nested, so output goes to a stack."""

    SKIP = {"Fallback", "moveFrom"}  # second copies of text that is elsewhere in the file

    def __init__(self) -> None:
        self.out: list[list[str]] = [[]]
        self.rows: list[list[str]] = []
        self.skip = 0
        self.in_text = False

    def read(self, xml: bytes) -> str:
        parser = expat.ParserCreate(namespace_separator=" ")
        parser.StartDoctypeDeclHandler = self._doctype
        parser.StartElementHandler = self._start
        parser.EndElementHandler = self._end
        parser.CharacterDataHandler = self._chars
        parser.Parse(xml, True)
        return "".join(self.out[0])

    def _doctype(self, *_: object) -> None:
        # Word never writes one. It could define entities that expand to gigabytes.
        raise Problem("The Word file has content that is not allowed. Save it again in Word, or paste the text.")

    def _start(self, tag: str, _: dict) -> None:
        name = tag.rpartition(" ")[2]
        if self.skip or name in self.SKIP:
            self.skip += 1
        elif name == "t":
            self.in_text = True
        elif name == "tab":
            self.out[-1].append(" ")
        elif name in ("br", "cr"):
            self.out[-1].append("\n")
        elif name == "noBreakHyphen":
            self.out[-1].append("-")
        elif name == "numPr":
            self.out[-1].append("- ")
        elif name == "tr":
            self.rows.append([])
        elif name in ("tc", "txbxContent"):
            self.out.append([])

    def _end(self, tag: str) -> None:
        name = tag.rpartition(" ")[2]
        if self.skip:
            self.skip -= 1
        elif name == "t":
            self.in_text = False
        elif name == "p":
            self.out[-1].append("\n")
        elif name == "tc":
            cell = "".join(self.out.pop()).strip()
            if cell and self.rows:
                self.rows[-1].append(cell)
        elif name == "tr":
            cells = self.rows.pop()
            # Cells with several lines come from tables that are used for page layout.
            self.out[-1].append(("\n" if any("\n" in c for c in cells) else " | ").join(cells) + "\n")
        elif name == "txbxContent":
            box = "".join(self.out.pop())
            self.out[-1].append(f"\n{box}\n")

    def _chars(self, text: str) -> None:
        if self.in_text and not self.skip:
            self.out[-1].append(text)


# Pasted text


def read_paste(text: str, title: str = "") -> Source:
    """Clean pasted text. Raises Problem when it is too short to be a job description."""
    text = tidy(text)
    if len(text) < MIN_PASTE:
        raise Problem(f"The text is too short. Paste the whole job description, at least {MIN_PASTE} characters.")
    return Source(text=_limit(text), title=_line(title), kind="paste")


# Email


def read_message(raw: bytes) -> Source:
    """Read a complete email (RFC 822 bytes), from an .eml file or from Gmail."""
    message = message_from_bytes(raw)
    body, files = _body(message)
    unread = ""
    if len(body) < SHORT_BODY:
        for name, data in files:
            try:
                body += f"\n\nAttachment: {name}\n{tidy(_file_text(name, data))}"
            except Problem as exc:
                unread = f"The attachment {name} could not be read. {exc}"
                body += f"\n\n[{unread}]"
    text = tidy(body)
    if len(text) - (len(unread) + 2 if unread else 0) < MIN_FILE:
        raise Problem(unread or "The email has almost no text. Open it, copy the job description and paste it.")
    return Source(text=_limit(text), title=header(message["subject"]), sender=header(message["from"]), kind="email")


def read_mail_text(text: str, subject: str, sender: str, files: list[str]) -> Source:
    """Read an email whose text Gmail has already taken out. Attached files are only named."""
    text = re.sub(r"!\[[^\]\n]*\]\([^)\s]*\)", " ", text)  # pictures
    text = _mail_text(re.sub(r"\[([^\]\n]*)\]\((https?://[^)\s]+)\)", lambda m: m[1] if len(m[2]) > 90 or m[1] == m[2] else f"{m[1]} {m[2]}", text))
    note = f"This way does not read attached files ({', '.join(files)[:200]}). Download the file in Gmail, then use “Choose a file”." if files else ""
    if len(text) < MIN_FILE:
        raise Problem(note or "The email has almost no text. Open it, copy the job description and paste it.")
    if note and len(text) < SHORT_BODY:
        text += f"\n\n[{note}]"
    return Source(text=_limit(text), title=header(subject), sender=header(sender), kind="gmail")


def header(value: object) -> str:
    """A readable subject or sender, also when it is encoded (=?UTF-8?...)."""
    try:
        parts = decode_header(value or "")
    except ValueError:  # damaged encoding: show it as it is
        return _line(str(value))
    return _line("".join(decode(part, charset) if isinstance(part, bytes) else part for part, charset in parts))


def _body(message: Message) -> tuple[str, list[tuple[str, bytes]]]:
    """The text of the email, and the attached files that may hold a job description."""
    plain, html, files, forwarded = [], [], [], []
    parts = [message]
    while parts:
        part = parts.pop(0)
        if part.get_content_type() == "message/rfc822":
            forwarded.append(part)
            continue
        if part.is_multipart():
            parts[:0] = part.get_payload()
            continue
        data, kind = part.get_payload(decode=True) or b"", part.get_content_type()
        name = header(part.get_filename())
        if name or part.get_content_disposition() == "attachment":
            name = name or ("attachment.pdf" if kind == "application/pdf" else "attachment")
            if PurePath(name).suffix.lower() in (".pdf", ".doc", ".docx", ".txt", ".md") or data.startswith(b"%PDF-"):
                files.append((name, data))
        elif kind == "text/plain":
            plain.append(decode(data, part.get_content_charset()))
        elif kind == "text/html":
            html.append(html_to_text(decode(data, part.get_content_charset())))
    text, rich = _mail_text("\n".join(plain)), _mail_text("\n".join(html))
    # Many recruiting systems send a full HTML part and a plain part that only says "view this in a browser".
    body = text if len(text) >= 200 and len(text) >= len(rich) / 2 else max(text, rich, key=len)
    for part in forwarded:  # emails that were forwarded as an attachment
        for inner in part.get_payload() if part.is_multipart() else []:
            inner_body, inner_files = _body(inner)
            body += f"\n\n{header(inner['subject'])}\n{inner_body}"
            files += inner_files
    return body, files


FOOTER = re.compile(
    r"^\W*(unsubscribe\W*$|unsubscribe (here|from|instantly)\b|(click here )?to unsubscribe\b|"
    r"manage (your )?(email )?(preferences|notifications|subscriptions?)\W*$|"
    r"(view|open|read|see) (this |the )?(e-?mail |message )?(online|in (your|a|the) (web ?)?browser)\b|"
    r"(this (e-?mail|message) was (sent|intended) (to|for)|you (are|'re) receiving|you received) .*(because|e-?mail|@)|"
    r"(privacy policy|terms of (use|service)|help cent(er|re))(\W+(privacy policy|terms of (use|service)|help cent(er|re)|unsubscribe))*\W*$|"
    r"(©|copyright\b).*\d{4}|\(c\) ?\d{4})", re.IGNORECASE)
URL = re.compile(r"(?:[<(\[]\s*)?(https?://[^\s<>\")\]]+)(?:\s*[>)\]])?")


def _mail_text(text: str) -> str:
    """Drop long tracking links, quote marks and footer lines. Only short lines that are clearly a footer go."""
    text = URL.sub(lambda m: " " if len(m[1]) > 90 else m[0], text)
    lines = [re.sub(r"^\s*(> ?)+", "", line) for line in tidy(text).splitlines()]
    return tidy("\n".join(line for line in lines if len(line) > 200 or not FOOTER.match(line.strip())))


class _HtmlText(HTMLParser):
    SKIP = {"script", "style", "title", "template"}
    VOID = {"br", "img", "hr", "input", "meta", "link", "area", "base", "col", "embed", "source", "track", "wbr"}
    BLOCK = {"p", "div", "tr", "table", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article",
             "header", "footer", "blockquote", "pre", "dt", "dd", "br", "hr", "li"}

    def __init__(self, show_hidden: bool = False) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.show_hidden = show_hidden
        self.skip = ""  # the tag whose content is left out
        self.depth = 0
        self.pre = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.skip:
            self.depth += tag == self.skip
            return
        style = re.sub(r"\s", "", dict(attrs).get("style") or "").lower()
        hidden = "display:none" in style and not self.show_hidden
        if tag not in self.VOID and (tag in self.SKIP or hidden):
            self.skip, self.depth = tag, 1
            return
        self.pre += tag == "pre"
        if tag in self.BLOCK:
            self.out.append("\n- " if tag == "li" else "\n")
        elif tag in ("td", "th"):
            self.out.append("\t")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.VOID:  # browsers ignore the slash in <div/>
            self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        if self.skip:
            self.depth -= tag == self.skip
            if not self.depth:
                self.skip = ""
            return
        self.pre = max(0, self.pre - (tag == "pre"))
        if tag in self.BLOCK:
            self.out.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.skip:
            self.out.append(data if self.pre else re.sub(r"\s+", " ", data))


def html_to_text(html: str, show_hidden: bool = False) -> str:
    parser = _HtmlText(show_hidden)
    parser.feed(html)
    parser.close()
    if parser.skip and not show_hidden:  # a hidden element that is never closed would hide the rest of the email
        return html_to_text(html, show_hidden=True)
    text = re.sub(r" *\n[ \n]*", "\n", "".join(parser.out))
    text = re.sub(r"^[ \t]+|[ \t]+$", "", text, flags=re.MULTILINE)
    return re.sub(r"^- *\n+", "- ", re.sub(r" *\t[ \t]*", " | ", text), flags=re.MULTILINE)


# Text


def decode(data: bytes, charset: str | None = None) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    nulls = data[:2000].count(0)
    if nulls > len(data[:2000]) / 4:  # UTF-16 without a mark at the start
        return data.decode("utf-16-le" if data[1:2000:2].count(0) > nulls / 2 else "utf-16-be", errors="replace")
    for name in (charset, "utf-8-sig", "cp1252"):
        try:
            if name and name.lower() not in ("us-ascii", "ascii"):
                return data.decode(name)
        except (LookupError, ValueError):
            continue
    return data.decode("cp1252", errors="replace")


ODD = {
    **dict.fromkeys([0xA0, 0x1680, *range(0x2000, 0x200B), 0x202F, 0x205F, 0x3000, 0x09], " "),
    **dict.fromkeys([0xAD, 0x34F, *range(0x200B, 0x2010), *range(0x202A, 0x202F), *range(0x2060, 0x2070), 0xFEFF], ""),
    **dict.fromkeys([0x0B, 0x0C, 0x85, 0x2028, 0x2029], "\n"),
    **dict.fromkeys([0x2010, 0x2011], "-"),
    0xFB00: "ff", 0xFB01: "fi", 0xFB02: "fl", 0xFB03: "ffi", 0xFB04: "ffl",
}


def tidy(text: str) -> str:
    """Replace odd spaces, hyphens and joined letters, and drop invisible characters. Lines stay."""
    text = re.sub(r"\r\n?", "\n", text).translate(ODD)
    text = re.sub(r"[\x00-\x08\x0e-\x1f\x7f\ud800-\udfff]", "", text)
    text = re.sub(r" *\n *", "\n", re.sub(r" {2,}", " ", text))
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _line(text: str) -> str:
    return re.sub(r"\s+", " ", tidy(text))[:200]


def _limit(text: str) -> str:
    if len(text) > MAX_CHARS:
        raise Problem(f"The text has {len(text):,} characters. The limit is {MAX_CHARS:,}. Paste only the part you need.")
    return text


if __name__ == "__main__":
    _main(*sys.argv[1:])
