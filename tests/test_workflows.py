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


def test_fetch_schedule_and_permissions():
    doc = load("fetch.yml")
    assert set(doc["on"]) == {"schedule", "workflow_dispatch"}
    assert doc["on"]["schedule"] == [{"cron": "43 0,12 * * *"}]
    assert doc["permissions"] == {"contents": "write", "issues": "write"}
    assert doc["concurrency"] == {"group": "fetch", "cancel-in-progress": False}
    assert python_versions(doc) == ["3.12"]


def test_fetch_key_only_in_the_fetch_step():
    st = steps(load("fetch.yml"))
    with_key = [s for s in st if "SERPAPI_KEY" in str(s.get("env", {}))]
    assert len(with_key) == 1
    (fetch,) = with_key
    assert fetch["id"] == "update" and "python -m tracker.update" in fetch["run"]
    assert fetch["env"] == {"SERPAPI_KEY": "${{ secrets.SERPAPI_KEY }}"}
    assert fetch["shell"] == "bash"  # pipefail: tee keeps the exit code
    assert "continue-on-error" not in fetch
    text = (WF / "fetch.yml").read_text(encoding="utf-8")
    assert text.count("secrets.") == 1


def test_fetch_commits_only_data_even_after_a_failure():
    st = steps(load("fetch.yml"))
    (commit,) = [s for s in st if "git commit" in s.get("run", "")]
    assert commit["if"] == "${{ !cancelled() }}"  # usage.json is committed when the fetch failed
    adds = [line.strip() for line in commit["run"].splitlines() if line.strip().startswith("git add")]
    assert adds == ["git add -- data"]


def test_fetch_broken_issue_is_opened_and_closed():
    st = steps(load("fetch.yml"))
    (opener,) = [s for s in st if "gh issue create" in s.get("run", "")]
    assert opener["if"] == "${{ failure() }}"
    assert "fetch-broken" in opener["run"] and "gh issue comment" in opener["run"]
    (closer,) = [s for s in st if "gh issue close" in s.get("run", "")]
    assert closer["if"] == "${{ success() && steps.update.outputs.fetched == 'true' }}"
    assert "labels=fetch-broken" in closer["run"]
    assert opener["env"]["GH_TOKEN"] == closer["env"]["GH_TOKEN"] == "${{ github.token }}"
