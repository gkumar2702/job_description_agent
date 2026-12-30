"""Checks the files of the page without a browser."""

from __future__ import annotations

import re
from html.parser import HTMLParser

import pytest
from fastapi.testclient import TestClient

from jd_agent.api import STATIC, create_app

from .conftest import FakeLLM

SCRIPTS = sorted(STATIC.glob("*.js"))
STYLE = (STATIC / "style.css").read_text()


class Tags(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tags: list[tuple[str, dict]] = []
        self.script_text = ""
        self.feed((STATIC / "index.html").read_text())

    def handle_starttag(self, tag, attrs) -> None:
        self.tags.append((tag, dict(attrs)))

    def handle_data(self, data) -> None:
        if self.tags and self.tags[-1][0] in ("script", "style"):
            self.script_text += data.strip()


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings, FakeLLM()), base_url="http://localhost") as client:
        yield client


def imports(text: str) -> set[str]:
    return set(re.findall(r"""^import .*?from ["'](.+?)["']""", text, re.M))


def test_the_page_and_all_its_files_are_served_with_the_policy(client):
    paths = {"/"} | {a.get("src") or a.get("href") for tag, a in Tags().tags if tag in ("script", "link")}
    for script in SCRIPTS:
        paths |= {f"/static/{name.removeprefix('./')}" for name in imports(script.read_text())}
    paths |= {f"/static/{name}" for name in re.findall(r'url\("(.+?)"\)', STYLE)}
    assert {"/static/main.js", "/static/style.css", "/static/practice.js"} <= paths
    for path in paths:
        answer = client.get(path)
        assert answer.status_code == 200, path
        assert answer.headers["content-security-policy"].startswith("default-src 'self'")
    assert "javascript" in client.get("/static/main.js").headers["content-type"]
    assert {client.get(path).headers["content-type"] for path in paths if path.endswith(".svg")} == {"image/svg+xml"}


def test_every_script_is_used():
    used = {name.removeprefix("./") for script in SCRIPTS for name in imports(script.read_text())}
    used |= {a["src"].removeprefix("/static/") for tag, a in Tags().tags if tag == "script"}
    assert {s.name for s in SCRIPTS} == used


def test_every_imported_name_is_exported():
    for script in SCRIPTS:
        for names, file in re.findall(r"""^import \{(.*?)\} from ["']\./(.+?)["']""", script.read_text(), re.M | re.S):
            exported = set(re.findall(r"^export (?:async )?(?:const|function|class) (\w+)", (STATIC / file).read_text(), re.M))
            assert {n.strip() for n in names.split(",")} <= exported, f"{script.name} from {file}"


def test_no_inline_scripts_or_styles():
    page = Tags()
    assert page.script_text == ""
    for tag, attributes in page.tags:
        assert tag != "style"
        assert not [name for name in attributes if name == "style" or name.startswith("on")], tag
    for script in SCRIPTS:
        assert not re.search(r"""\bstyle: |setAttribute\(["']style""", script.read_text()), script.name


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda s: s.name)
def test_scripts_never_turn_text_into_markup(script):
    unsafe = r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|setHTMLUnsafe|parseFromString|createContextualFragment|srcdoc|\beval\(|new Function"
    assert not re.search(unsafe, script.read_text())


def test_nothing_is_loaded_from_other_websites():
    for tag, attributes in Tags().tags:
        for name in ("src", "href"):
            assert re.match(r"/static/|#", attributes.get(name) or "#"), tag
    assert not re.search(r"@import|https?:", STYLE)
    assert all(re.fullmatch(r'"[a-z]+\.svg"', address) for address in re.findall(r"url\((.*?)\)", STYLE))
    for script in SCRIPTS:
        text = script.read_text()
        assert all(name.startswith("./") for name in imports(text))
        # Other websites appear only as links that the user can choose.
        without_links = re.sub(r'external\("https://[^"]+"', "", text)
        assert not re.search(r"""["'`]https?://""", without_links), script.name


def test_links_from_data_are_checked_in_one_place():
    text = (STATIC / "dom.js").read_text()
    assert 'parsed.protocol !== "https:" && parsed.protocol !== "http:"' in text
    assert 'rel: "noopener noreferrer"' in text
    assert not [s.name for s in SCRIPTS if s.name != "dom.js" and "_blank" in s.read_text()]


def test_colours_have_enough_contrast():
    def luminance(colour: str) -> float:
        parts = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = (p / 12.92 if p <= 0.04045 else ((p + 0.055) / 1.055) ** 2.4 for p in parts)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    colours = {name: pair for name, *pair in re.findall(r"--([\w-]+): light-dark\((#\w{6}), (#\w{6})\)", STYLE)}
    text_on = [(text, back) for text in ("ink", "soft", "accent", "yes", "partly", "no") for back in ("paper", "field", "wash")]
    text_on += [(text, "code") for text in ("soft", "accent", "yes", "partly")]  # coloured code
    text_on += [(text, back) for text in ("side-ink", "side-soft") for back in ("side", "side-on")]
    for text, back in [*text_on, ("on-accent", "accent"), ("ink", "marker"), ("ink", "code"), ("paper", "no")]:
        for theme in (0, 1):
            low, high = sorted((luminance(colours[text][theme]), luminance(colours[back][theme])))
            assert (high + 0.05) / (low + 0.05) >= 4.5, (text, back, ("light", "dark")[theme])

    # Text directly on the page: the strongest possible mix of the pattern, a marked line and the logo behind it.
    layers = {name: pair for name, *pair in re.findall(r"--([\w-]+): light-dark\((#\w{8}), (#\w{8})\)", STYLE)}
    assert set(layers) == {"lines", "marks", "watermark"}
    for theme in (0, 1):
        for back in (colours["paper"][theme], colours["glow"][theme]):
            for layer in ([], ["lines"], ["lines", "marks"], ["lines", "marks", "watermark"]):
                mixed = [int(back[i:i + 2], 16) for i in (1, 3, 5)]
                for colour in (layers[name][theme] for name in layer):
                    alpha = int(colour[7:], 16) / 255
                    mixed = [old * (1 - alpha) + int(colour[i:i + 2], 16) * alpha for old, i in zip(mixed, (1, 3, 5), strict=True)]
                ground = luminance("#" + "".join(f"{round(value):02x}" for value in mixed))
                for text in ("ink", "soft", "accent"):
                    low, high = sorted((luminance(colours[text][theme]), ground))
                    assert (high + 0.05) / (low + 0.05) >= 4.5, (text, layer, ("light", "dark")[theme], round((high + 0.05) / (low + 0.05), 2))
