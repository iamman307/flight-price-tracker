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
    assert text.count("secrets.") == 3  # SERPAPI_KEY here, NTFY_TOPIC and NTFY_SERVER in the notify step
    assert text.count("secrets.SERPAPI_KEY") == 1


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


# -- pages.yml (T011) -------------------------------------------------------------

PAGES_TEXT = (WF / "pages.yml").read_text(encoding="utf-8")


def test_pages_triggers():
    on = load("pages.yml")["on"]
    assert set(on) == {"push", "workflow_run", "workflow_dispatch"}
    assert on["push"]["branches"] == ["main"]
    assert "site/**" in on["push"]["paths"]
    assert on["workflow_run"] == {"workflows": ["fetch"], "types": ["completed"], "branches": ["main"]}


def test_pages_runs_after_a_successful_fetch_only():
    doc = load("pages.yml")
    (job,) = doc["jobs"].values()
    cond = job["if"]
    assert "github.event_name != 'workflow_run'" in cond
    assert "github.event.workflow_run.conclusion == 'success'" in cond
    assert job["environment"]["name"] == "github-pages"


def test_pages_least_privilege():
    doc = load("pages.yml")
    assert doc["permissions"] == {"contents": "read", "pages": "write", "id-token": "write"}
    assert "secrets." not in PAGES_TEXT
    assert "pull_request" not in PAGES_TEXT
    assert "git push" not in PAGES_TEXT and "git commit" not in PAGES_TEXT


def test_pages_deploys_site_and_three_data_files_only():
    st = steps(load("pages.yml"))
    (assemble,) = [s for s in st if "_site" in s.get("run", "") and "cp " in s.get("run", "")]
    run = assemble["run"]
    assert "cp -R site/. _site/" in run
    assert "for f in latest.json insights.json observations.csv" in run
    assert "cp data/usage.json" not in run and "usage.json _site" not in run
    assert "cp -R data" not in run and "cp data/*" not in run
    uploads = [s for s in st if s.get("uses", "").startswith("actions/upload-pages-artifact@")]
    assert [u["with"]["path"] for u in uploads] == ["_site"]
    assert any(s.get("uses", "").startswith("actions/deploy-pages@") for s in st)


def test_pages_assembly_keeps_usage_json_out(tmp_path):
    # run the assembly script on a fake checkout
    import subprocess
    st = steps(load("pages.yml"))
    (assemble,) = [s for s in st if "_site" in s.get("run", "") and "cp " in s.get("run", "")]
    (tmp_path / "site").mkdir()
    (tmp_path / "site" / "index.html").write_text("x", encoding="utf-8")
    (tmp_path / "data").mkdir()
    for name in ("latest.json", "insights.json", "observations.csv", "usage.json", "notes.txt"):
        (tmp_path / "data" / name).write_text("x", encoding="utf-8")
    proc = subprocess.run(["bash", "-e", "-c", assemble["run"]], cwd=tmp_path, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    deployed = sorted(p.name for p in (tmp_path / "_site" / "data").iterdir())
    assert deployed == ["insights.json", "latest.json", "observations.csv"]
    assert (tmp_path / "_site" / "index.html").exists()


def test_pages_stamps_the_service_worker_version():
    assert "s/__FPT_VERSION__/" in PAGES_TEXT and "< VERSION" in PAGES_TEXT


def test_fetch_is_not_changed_by_pages():
    # pages follows fetch through workflow_run; fetch.yml itself has no deploy step
    text = (WF / "fetch.yml").read_text(encoding="utf-8")
    assert "pages" not in text.lower()


# -- ntfy notifications (T012) ----------------------------------------------------

def test_fetch_notify_step_runs_after_the_query_and_before_the_commit():
    st = steps(load("fetch.yml"))
    names = [s.get("id") or s.get("name") or s.get("run", "") for s in st]
    (notify,) = [s for s in st if "tracker.notify" in s.get("run", "")]
    i_update = next(i for i, s in enumerate(st) if s.get("id") == "update")
    i_notify = st.index(notify)
    i_commit = next(i for i, s in enumerate(st) if "git commit" in s.get("run", ""))
    assert i_update < i_notify < i_commit, names
    assert notify["if"] == "${{ !cancelled() }}"      # also after a failed query
    assert notify["continue-on-error"] is True        # never fails the job or blocks the commit
    assert notify["run"].strip() == 'python -m tracker.notify --fetch-result "$FETCH_RESULT"'
    assert notify["env"] == {
        "NTFY_TOPIC": "${{ secrets.NTFY_TOPIC }}",
        "NTFY_SERVER": "${{ secrets.NTFY_SERVER }}",
        "FETCH_RESULT": "${{ steps.update.outputs.result || 'failed' }}",
    }
    assert "timeout-minutes" in notify


def test_ntfy_secrets_only_in_the_notify_steps():
    for path in WF.glob("*.yml"):
        doc = load(path.name)
        for job in doc["jobs"].values():
            for s in job["steps"]:
                if "NTFY" in str(s.get("env", {})):
                    assert "tracker.notify" in s.get("run", ""), (path.name, s)
        if path.name not in ("fetch.yml", "ntfy-test.yml"):
            assert "NTFY" not in path.read_text(encoding="utf-8"), path.name
    # env at workflow or job level would hand the topic to every step
    for name in ("fetch.yml", "ntfy-test.yml"):
        doc = load(name)
        assert "env" not in doc
        assert all("env" not in job for job in doc["jobs"].values())


def test_ntfy_test_is_manual_read_only_and_fails_on_errors():
    doc = load("ntfy-test.yml")
    assert list(doc["on"]) == ["workflow_dispatch"]
    assert doc["permissions"] == {"contents": "read"}
    assert python_versions(doc) == ["3.12"]
    st = steps(doc)
    (send,) = [s for s in st if "tracker.notify" in s.get("run", "")]
    assert send["run"].strip() == "python -m tracker.notify --test"
    assert send["env"] == {"NTFY_TOPIC": "${{ secrets.NTFY_TOPIC }}", "NTFY_SERVER": "${{ secrets.NTFY_SERVER }}"}
    assert "continue-on-error" not in send and "if" not in send  # a missing topic or failed send fails the job
    text = (WF / "ntfy-test.yml").read_text(encoding="utf-8")
    assert text.count("secrets.") == 2


def test_pages_retries_deploy_once_after_30_seconds():
    st = steps(load("pages.yml"))
    deploys = [s for s in st if s.get("uses", "").startswith("actions/deploy-pages@")]
    assert [d["id"] for d in deploys] == ["deploy", "deploy_retry"]
    first, retry = deploys
    assert first["continue-on-error"] is True
    assert "if" not in first
    assert retry["if"] == "${{ steps.deploy.outcome == 'failure' }}"
    assert "continue-on-error" not in retry  # the second failure fails the job
    (wait,) = [s for s in st if s.get("run", "").strip() == "sleep 30"]
    assert wait["if"] == retry["if"]
    assert st.index(first) < st.index(wait) < st.index(retry)
    (job,) = load("pages.yml")["jobs"].values()
    assert job["environment"]["url"] == "${{ steps.deploy.outputs.page_url || steps.deploy_retry.outputs.page_url }}"


def test_alert_state_is_not_deployed(tmp_path):
    import subprocess
    st = steps(load("pages.yml"))
    (assemble,) = [s for s in st if "_site" in s.get("run", "") and "cp " in s.get("run", "")]
    (tmp_path / "site").mkdir()
    (tmp_path / "site" / "index.html").write_text("x", encoding="utf-8")
    (tmp_path / "data").mkdir()
    for name in ("latest.json", "insights.json", "observations.csv", "alert_state.json"):
        (tmp_path / "data" / name).write_text("{}", encoding="utf-8")
    proc = subprocess.run(["bash", "-e", "-c", assemble["run"]], cwd=tmp_path, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    assert not (tmp_path / "_site" / "data" / "alert_state.json").exists()
