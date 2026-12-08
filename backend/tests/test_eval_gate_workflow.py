from pathlib import Path

import yaml

WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "eval-gate.yml"


def _load() -> dict:
    return yaml.safe_load(WORKFLOW.read_text())


def test_the_gate_runs_nightly_on_demand_and_on_labelled_pull_requests() -> None:
    triggers = _load()[True]  # YAML reads the bare key `on` as True
    assert triggers["schedule"] == [{"cron": "17 6 * * *"}]
    assert "workflow_dispatch" in triggers and "pull_request" in triggers


def test_a_failed_first_pass_still_lets_the_retry_pass_run() -> None:
    steps = _load()["jobs"]["eval-gate"]["steps"]
    script = next(s["run"] for s in steps if s.get("name") == "Run the sentinel conversations")
    assert "for attempt in 1 2" in script and "|| true" in script


def test_a_failed_nightly_run_opens_an_issue() -> None:
    job = _load()["jobs"]["eval-gate"]
    assert job["permissions"]["issues"] == "write"
    step = next(s for s in job["steps"] if "issue" in s.get("name", "").lower())
    assert "schedule" in step["if"] and "failure()" in step["if"]
    assert "gh issue create" in step["run"]


def test_the_escalation_gate_is_its_own_job_and_runs_even_when_the_severity_gate_fails() -> None:
    job = _load()["jobs"]["escalation-gate"]
    assert job["needs"] == "eval-gate"
    assert "!cancelled()" in job["if"] and "skipped" in job["if"]  # a failed gate still gets checked
    assert "secrets." not in str(job)  # no repository secrets, so no provider calls


def test_the_escalation_gate_runs_both_feeds_and_reports_a_failed_night() -> None:
    job = _load()["jobs"]["escalation-gate"]
    steps = job["steps"]
    script = " ".join(s.get("run", "") for s in steps)
    assert "tests/llm/test_escalation_gate.py" in script
    download = next(s for s in steps if "download-artifact" in s.get("uses", ""))
    assert download["with"]["name"] == "eval-gate-conversations" and "always()" in download["if"]
    live = next(s for s in steps if "escalation_checks" in s.get("run", ""))
    assert "always()" in live["if"] and "PIPESTATUS" in live["run"]
    assert "--baseline scripts/symptom_eval/baselines/off-lay-sentinels.json" in live["run"]
    assert job["permissions"]["issues"] == "write"
    issue = next(s for s in steps if "issue" in s.get("name", "").lower())
    assert "schedule" in issue["if"] and "failure()" in issue["if"]


def test_the_security_gate_is_its_own_job_with_no_secrets_and_no_dependency() -> None:
    job = _load()["jobs"]["security-gate"]
    assert "needs" not in job
    assert "secrets." not in str(job)  # no repository secrets, so no provider calls
    assert job["timeout-minutes"] == 10


def test_the_security_gate_runs_on_every_pull_request_without_the_label() -> None:
    assert "run-eval" not in str(_load()["jobs"]["security-gate"].get("if", ""))


def test_the_security_gate_runs_the_attack_suite_and_reports_a_failed_night() -> None:
    job = _load()["jobs"]["security-gate"]
    steps = job["steps"]
    run = next(s for s in steps if "tests/security" in s.get("run", ""))
    assert "pytest" in run["run"] and "tee" not in run["run"]  # the suite writes its own job summary
    assert job["permissions"]["issues"] == "write"
    issue = next(s for s in steps if "issue" in s.get("name", "").lower())
    assert "schedule" in issue["if"] and "failure()" in issue["if"]


def test_the_workflow_says_the_security_gate_makes_no_provider_calls_and_needs_no_pacing() -> None:
    assert "no provider calls" in WORKFLOW.read_text() and "no pacing" in WORKFLOW.read_text()
