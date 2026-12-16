"""Checks for the GitHub Actions workflows."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
WF = ROOT / ".github" / "workflows"


def load(name: str) -> dict:
    doc = yaml.safe_load((WF / name).read_text(encoding="utf-8"))
    if True in doc:  # YAML 1.1 reads the bare key `on` as True
        doc["on"] = doc.pop(True)
    return doc


def steps(doc):
    (job,) = doc["jobs"].values()
    assert "permissions" not in job  # no job widens it
    return job["steps"]


def python_versions(doc):
    return [s["with"]["python-version"] for s in steps(doc) if s.get("uses", "").startswith("actions/setup-python@")]


def test_probe_is_manual_only_and_read_only():
    doc = load("probe.yml")
    assert list(doc["on"]) == ["workflow_dispatch"]
    assert doc["permissions"] == {"contents": "read"}
    assert python_versions(doc) == ["3.12"]


def test_probe_uses_only_the_serpapi_secret():
    doc = load("probe.yml")
    st = steps(doc)
    (run,) = [s for s in st if "tracker.probe" in s.get("run", "")]
    assert run["run"].strip() == "python -m tracker.probe"
    assert run["env"] == {"SERPAPI_KEY": "${{ secrets.SERPAPI_KEY }}"}
    assert "continue-on-error" not in run  # an API error must fail the job
    text = (WF / "probe.yml").read_text(encoding="utf-8")
    assert text.count("secrets.") == 1


def test_test_workflow():
    doc = load("test.yml")
    assert set(doc["on"]) == {"pull_request", "push"}
    assert doc["on"]["push"] == {"branches": ["main"]}
    assert doc["permissions"] == {"contents": "read"}
    assert python_versions(doc) == ["3.12"]
    runs = [s.get("run", "") for s in steps(doc)]
    assert "pip install -r requirements-dev.txt" in runs
    assert any(r.startswith("pytest") for r in runs)
    assert "secrets" not in (WF / "test.yml").read_text(encoding="utf-8")


def test_no_pull_request_target_anywhere():
    for path in WF.glob("*.yml"):
        assert "pull_request_target" not in path.read_text(encoding="utf-8"), path.name
