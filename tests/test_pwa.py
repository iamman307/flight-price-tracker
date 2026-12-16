"""PWA checks: manifest, icons, <head> tags, service worker wiring (T011)."""

import json
import re
import struct
from html.parser import HTMLParser
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
PAGES = sorted(SITE.glob("*.html"))
MANIFEST = json.loads((SITE / "manifest.webmanifest").read_text(encoding="utf-8"))
CSS = (SITE / "style.css").read_text(encoding="utf-8")


def png_info(path: Path) -> tuple[int, int, int]:
    """(width, height, colour type) from the PNG header; no Pillow needed."""
    data = path.read_bytes()[:33]
    assert data[:8] == b"\x89PNG\r\n\x1a\n", f"{path.name} is not a PNG"
    assert data[12:16] == b"IHDR"
    w, h, _depth, colour = struct.unpack(">IIBB", data[16:26])
    return w, h, colour


def css_var(name: str) -> str:
    m = re.search(rf"--{name}:\s*(#[0-9a-fA-F]{{3,6}})", CSS)  # first match = light theme
    assert m, name
    return m.group(1).lower()


def expand(c: str) -> str:
    c = c.lower()
    return "#" + "".join(ch * 2 for ch in c[1:]) if len(c) == 4 else c


def is_relative(ref: str) -> bool:
    return not ref.startswith("/") and "://" not in ref


# -- manifest -------------------------------------------------------------------

def test_manifest_fields():
    m = MANIFEST
    assert m["name"] == "機票價格追蹤"
    assert m["short_name"] == "機票價"
    assert m["start_url"] == "./" and m["scope"] == "./"
    assert m["display"] == "standalone"
    assert m["lang"] == "zh-TW"


def test_manifest_colours_match_style_css():
    assert expand(MANIFEST["theme_color"]) == expand(css_var("accent"))
    assert expand(MANIFEST["background_color"]) == expand(css_var("bg"))


def test_manifest_icons():
    icons = {(i["sizes"], i.get("purpose", "any")): i for i in MANIFEST["icons"]}
    assert set(icons) >= {("192x192", "any"), ("512x512", "any"), ("512x512", "maskable")}
    for (sizes, _), icon in icons.items():
        assert is_relative(icon["src"]), icon["src"]
        assert icon["type"] == "image/png"
        path = SITE / icon["src"]
        assert path.exists(), icon["src"]
        w, h, _ = png_info(path)
        assert f"{w}x{h}" == sizes, icon["src"]


def test_apple_touch_icon_is_180_and_opaque():
    w, h, colour = png_info(SITE / "icons" / "apple-touch-icon.png")
    assert (w, h) == (180, 180)
    assert colour in (0, 2), "apple-touch-icon must have no alpha channel (iOS shows it black)"


# -- every page -------------------------------------------------------------------

class _Head(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links: dict[str, str] = {}
        self.metas: dict[str, str] = {}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "link" and a.get("rel"):
            self.links[a["rel"]] = a.get("href", "")
        if tag == "meta" and a.get("name"):
            self.metas[a["name"]] = a.get("content", "")


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_page_has_pwa_head(page):
    text = page.read_text(encoding="utf-8")
    h = _Head()
    h.feed(text)
    assert h.links.get("manifest") == "manifest.webmanifest"
    assert h.links.get("apple-touch-icon") == "icons/apple-touch-icon.png"
    for ref in h.links.values():
        assert is_relative(ref) or ref.startswith("https://cdn.jsdelivr.net/"), ref
    assert expand(h.metas.get("theme-color", "")) == expand(css_var("accent"))
    assert h.metas.get("apple-mobile-web-app-capable") == "yes"
    assert h.metas.get("apple-mobile-web-app-title") == MANIFEST["short_name"]
    assert h.metas.get("apple-mobile-web-app-status-bar-style")
    assert "app.js" in text  # registers the service worker
    # install hint in the footer
    footer = text[text.index("<footer"):text.index("</footer>")]
    assert "安裝應用程式" in footer and "加入主畫面" in footer


# -- service worker ---------------------------------------------------------------

SW_JS = (SITE / "sw.js").read_text(encoding="utf-8")
APP_JS = (SITE / "app.js").read_text(encoding="utf-8")
PAGES_YML = (ROOT / ".github" / "workflows" / "pages.yml").read_text(encoding="utf-8")


def test_service_worker_registered_relatively_and_safely():
    m = re.search(r'navigator\.serviceWorker\.register\(\s*"([^"]+)"', APP_JS)
    assert m and m.group(1) == "sw.js"
    # a failure must never break the site: inside try/catch and .catch()
    block = APP_JS[APP_JS.index('"serviceWorker" in navigator'):]
    assert "try {" in block and ".catch(" in block


def test_service_worker_uses_relative_paths_only():
    assert 'importScripts("sw-lib.js")' in SW_JS
    lib = (SITE / "sw-lib.js").read_text(encoding="utf-8")
    for src in (SW_JS, lib):
        for s in re.findall(r'"([^"\n]*)"', src):
            assert not s.startswith("/"), f"absolute path {s!r}"


def test_version_comes_from_version_file():
    # one placeholder in sw.js, stamped by pages.yml from VERSION; nothing hard-coded
    assert SW_JS.count("__FPT_VERSION__") == 1
    assert 'const VERSION = "__FPT_VERSION__";' in SW_JS
    assert "s/__FPT_VERSION__/" in PAGES_YML and "< VERSION" in PAGES_YML
    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    assert version not in SW_JS
    assert '"VERSION"' in PAGES_YML  # a version bump redeploys the site


def test_stamping_produces_a_valid_worker(tmp_path):
    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    stamped = SW_JS.replace("__FPT_VERSION__", version, 1)
    assert f'const VERSION = "{version}";' in stamped


def test_icon_script_is_dev_only():
    runtime = (ROOT / "requirements.txt").read_text(encoding="utf-8").lower()
    dev = (ROOT / "requirements-dev.txt").read_text(encoding="utf-8").lower()
    assert "pillow" not in runtime
    assert "pillow" in dev
    assert (ROOT / "scripts" / "make_icons.py").exists()


def test_icons_are_new_not_copied():
    # T011: the icons are redrawn for this site, not reused from pc-price-tracker
    script = (ROOT / "scripts" / "make_icons.py").read_text(encoding="utf-8")
    assert "plane" in script.lower()


def test_service_worker_precaches_every_page_file():
    lib = (SITE / "sw-lib.js").read_text(encoding="utf-8")
    for f in ["index.html", "style.css", "lib.js", "app.js", "sw-lib.js", "manifest.webmanifest"]:
        assert f'"{f}"' in lib, f
    for icon in MANIFEST["icons"]:
        assert f'"{icon["src"]}"' in lib, icon["src"]
