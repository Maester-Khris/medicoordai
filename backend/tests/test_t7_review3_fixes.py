"""Tests for the three minor findings of the limited coordinator review. No network, no provider calls."""

import json
import time
from pathlib import Path
from typing import Any

import pytest

from scripts.symptom_eval import t7_cli
from scripts.symptom_eval.t7_arms import ARM_BY_ID
from scripts.symptom_eval.t7_clients import SpendLedger, largest_conversation_costs
from tests.test_t7_review2_fixes import DONE, _fake_worker

MINI = ARM_BY_ID["raw-gpt54-mini"]
LUNA = ARM_BY_ID["raw-gpt6-luna"]


# 1: a result that settled in the same wake-up counts before an arm is given up
def test_a_result_in_the_same_batch_keeps_the_arm_running(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    body = """
if job['case_id'] == '5' and not os.path.exists(TMP + '/stopped-once'):
    open(TMP + '/stopped-once', 'w').close()
    print(json.dumps({**job, 'status': 'error', 'error_type': 'SpendStopError', 'host_violation': False}), flush=True)
    continue
""" + DONE
    log = _fake_worker(monkeypatch, tmp_path, body)
    real_selector = t7_cli.selectors.DefaultSelector

    class BothReadyFinishedFirst(real_selector):  # type: ignore[valid-type, misc]
        def select(self, timeout: float | None = None) -> list[Any]:
            time.sleep(0.5)  # both results are waiting by now
            return sorted(super().select(timeout), key=lambda event: event[0].data, reverse=True)

    monkeypatch.setattr(t7_cli.selectors, "DefaultSelector", BothReadyFinishedFirst)
    _, failed, _, stopped = t7_cli._run_pool(
        str(tmp_path), "full", [LUNA], ["5", "13"], repeats=1, workers=2, dry_run=False)
    assert sorted(log.read_text().split()) == ["13", "5", "5"]
    assert (failed, stopped) == (0, False)


# 2: a conversation that is still running does not raise the expected cost
def test_running_attempts_are_left_out_of_the_largest_cost(tmp_path: Path) -> None:
    ledger = SpendLedger(str(tmp_path / "worker-0.jsonl"))
    tokens = int(0.01 / MINI.price_in * 1_000_000)
    ledger.settle("a", MINI, "5", 0, tokens, 0, 0, "stop", 1.0, None, None, attempt_id="finished")
    ledger.reserve("b", MINI, "13", 0, tokens * 5, attempt_id="running")
    assert largest_conversation_costs(str(tmp_path), exclude_attempts={"running"})[MINI.arm_id] == pytest.approx(
        0.01, rel=1e-3)


def test_the_coordinator_leaves_running_attempts_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_worker(monkeypatch, tmp_path, "if job['case_id'] == '5':\n    time.sleep(0.8)\n" + DONE)
    excluded: list[set[str]] = []

    def recording(ledger_dir: str, exclude_attempts: set[str] | None = None) -> dict[str, float]:
        excluded.append(set(exclude_attempts or ()))
        return {}

    monkeypatch.setattr(t7_cli, "largest_conversation_costs", recording)
    t7_cli._run_pool(str(tmp_path), "full", [LUNA], ["5", "13"], repeats=1, workers=2, dry_run=False)
    # The start-up read excludes nothing; the read after the first result leaves out the one still running.
    assert excluded[0] == set()
    assert len(excluded[1]) == 1


# 3: a setup error leaves no lock behind
def test_a_setup_error_releases_the_worker_lock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*args: Any, **kwargs: Any) -> dict[str, float]:
        raise json.JSONDecodeError("damaged ledger", "", 0)

    monkeypatch.setattr(t7_cli, "largest_conversation_costs", broken)
    with pytest.raises(json.JSONDecodeError) as kept:  # the kept traceback would keep an open handle alive
        t7_cli._run_pool(str(tmp_path), "full", [LUNA], ["5"], repeats=1, workers=1, dry_run=True)
    with t7_cli.run_lock(str(tmp_path)):
        pass
    assert kept.value.msg == "damaged ledger"
