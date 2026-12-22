"""Static checks of site/ and the Node unit tests of site/*.js (T011)."""

import os
import re
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
INDEX = (SITE / "index.html").read_text(encoding="utf-8")
JS_FILES = sorted(SITE.glob("*.js"))
TEXT_FILES = [p for p in SITE.rglob("*") if p.is_file() and p.suffix in {".html", ".css", ".js", ".webmanifest"}]


class _Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.lang = None
        self.scripts: list[dict] = []
        self.refs: list[str] = []
        self.metas: dict[str, str] = {}
        self.ids: set[str] = set()

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if a.get("id"):
            self.ids.add(a["id"])
        if tag == "html":
            self.lang = a.get("lang")
        if tag == "meta" and a.get("name"):
            self.metas[a["name"]] = a.get("content", "")
        if tag == "script":
            self.scripts.append(a)
        for key in ("src", "href"):
            if a.get(key) and tag in ("script", "link"):
                self.refs.append(a[key])


PAGE = _Page()
PAGE.feed(INDEX)


def test_page_basics():
    assert PAGE.lang == "zh-Hant-TW"
    assert PAGE.metas.get("viewport") == "width=device-width, initial-scale=1"  # mobile first


def test_robots_noindex():
    assert "noindex" in PAGE.metas.get("robots", "")


def test_local_references_exist():
    for ref in PAGE.refs:
        if "://" in ref:
            continue
        assert (SITE / ref.split("?")[0]).exists(), ref


def test_external_scripts_only_pinned_jsdelivr_with_integrity():
    # no CDN is used today; if one is added it must be pinned and carry integrity
    for s in PAGE.scripts:
        src = s.get("src", "")
        if "://" not in src:
            continue
        assert src.startswith("https://cdn.jsdelivr.net/npm/"), src
        assert re.search(r"@\d+\.\d+\.\d+/", src), f"unpinned: {src}"
        assert s.get("integrity", "").startswith("sha"), f"no integrity: {src}"
        assert s.get("crossorigin") == "anonymous"
    for ref in PAGE.refs:
        if "://" in ref:
            assert ref.startswith("https://cdn.jsdelivr.net/"), ref


def test_no_build_step_and_no_modules():
    assert not (SITE / "package.json").exists()
    for js in JS_FILES:
        text = js.read_text(encoding="utf-8")
        assert not re.search(r"^\s*(import|export)\s", text, re.M), f"{js.name} uses ES modules"


@pytest.mark.parametrize("js", JS_FILES, ids=lambda p: p.name)
def test_no_html_injection(js):
    # outside text only through textContent / text nodes (T011 rule 5)
    code = re.sub(r"/\*.*?\*/|//[^\n]*", "", js.read_text(encoding="utf-8"), flags=re.S)
    for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
        assert bad not in code, f"{js.name} uses {bad}"


def test_fixed_texts_on_the_page():
    assert "查詢價不等於結帳價；廉航行李、選位、刷卡手續費可能另計。回程航班未顯示。" in INDEX
    assert "來源：Google，所有航空最低價，不是星宇" in INDEX
    # the Google chart is hidden until the query has a price history
    assert re.search(r'<section id="google-panel"[^>]*\bhidden\b', INDEX)
    for id_ in ("summary", "chart", "google-panel", "gchart", "flights", "pick-one", "pick-group", "banners"):
        assert id_ in PAGE.ids, id_


def test_order_of_the_front_page():
    # PLAN §6: party size, lowest price, trend chart, flight list, Google chart, fixed notice
    order = [INDEX.index(s) for s in ('id="pick-group"', 'id="pick-one"', 'id="summary"', 'id="chart"', 'id="flights"',
                                      'id="google-panel"', 'class="fixed-notice')]
    assert order == sorted(order)


def test_the_group_is_chosen_before_anything_is_read():
    # six people travel: the 1-person price must never be the first thing on the page
    assert re.search(r'id="pick-group"[^>]*aria-pressed="true"', INDEX)
    assert re.search(r'id="pick-one"[^>]*aria-pressed="false"', INDEX)
    app = (SITE / "app.js").read_text(encoding="utf-8")
    assert 'which: "group"' in app
    assert '"fpt.which"' not in app  # the 0.4.0 choice, whose default was 1 person, is not carried over


def test_nothing_empty_is_shown_before_the_data():
    # .waiting hides every part marked "data"; only the loading text (or an error) is left
    assert re.search(r'<body class="waiting">', INDEX) and "讀取價格中" in INDEX
    css = (SITE / "style.css").read_text(encoding="utf-8")
    assert re.search(r"\.waiting \.data\s*\{\s*display:\s*none", css)
    for part in ("toggle", "card", "fixed-notice"):
        for cls in re.findall(rf'class="({part}[^"]*)"', INDEX):
            assert "data" in cls.split(), cls


# -- colours ------------------------------------------------------------------------

def _themes():
    css = (SITE / "style.css").read_text(encoding="utf-8")
    blocks = re.findall(r":root\s*\{(.*?)\}", css, re.S)
    assert len(blocks) == 2  # light, dark
    light, dark = (dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})", b)) for b in blocks)
    return {"light": light, "dark": {**light, **dark}}


def _contrast(a: str, b: str) -> float:
    def lum(c):
        parts = [int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b_ = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in parts]
        return 0.2126 * r + 0.7152 * g + 0.0722 * b_
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("text, on", [
    ("on-accent", "accent"),  # the chosen button; 0.4.0 had 2.35 in the dark theme
    ("fg", "card"), ("fg", "bg"), ("muted", "card"), ("muted", "bg"),
    ("high", "card"), ("low", "card"), ("suspect", "card"), ("warn", "card"),
])
def test_text_contrast_is_at_least_4_5(theme, text, on):
    c = _themes()[theme]
    assert _contrast(c[text], c[on]) >= 4.5, f"{theme}: --{text} on --{on} is {_contrast(c[text], c[on]):.2f}"


def test_special_case_texts_in_lib():
    lib = (SITE / "lib.js").read_text(encoding="utf-8")
    for text in ("查無直飛", "這次沒有星宇", "價格口徑未確認", "離線資料", "STALE_HOURS = 36"):
        assert text in lib, text


def test_no_personal_data_in_the_site():
    # the repo goes public: no account names, mail addresses or phone numbers
    for path in TEXT_FILES:
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", text), f"mail address in {path.name}"
        assert not re.search(r"[A-Za-z0-9-]+\.github\.io|github\.com/[A-Za-z0-9-]+", text), f"account link in {path.name}"
        assert not re.search(r"\b09\d{2}-?\d{3}-?\d{3}\b", text), f"phone number in {path.name}"


def test_js_unit_tests():
    node = shutil.which("node")
    if node is None:
        if os.environ.get("CI"):
            pytest.fail("node is needed in CI for tests/js")
        pytest.skip("node not installed")
    files = sorted(str(f) for f in (ROOT / "tests" / "js").glob("*.test.js"))
    assert len(files) >= 3
    proc = subprocess.run([node, "--test", *files], capture_output=True, text=True, cwd=ROOT, timeout=120)
    assert proc.returncode == 0, proc.stdout[-4000:] + proc.stderr[-2000:]
