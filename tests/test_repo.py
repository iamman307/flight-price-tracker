"""Every PR bumps VERSION and adds a CHANGELOG entry (AGENTS.md)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_version_is_semver_and_in_changelog():
    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    assert re.fullmatch(r"\d+\.\d+\.\d+", version)
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    first = re.search(r"^## \[(\d+\.\d+\.\d+)\]", changelog, re.M)
    assert first and first.group(1) == version


def test_requirements_stay_small():
    req = (ROOT / "requirements.txt").read_text(encoding="utf-8").split()
    assert sorted(r.split(">=")[0] for r in req) == ["pyyaml", "requests"]
