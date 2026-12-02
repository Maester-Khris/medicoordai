"""T7 CLI: resumable 6-worker parallel runner, pilot gate, spend stops, and report generator.

Invocation (from backend/, via pydev Python):
    python -m scripts.symptom_eval.t7_cli pilot --run-dir <dir> [--workers 6] [--dry-run]
    python -m scripts.symptom_eval.t7_cli run --run-dir <dir> --repeats <2|3> [--workers 6] [--dry-run]
    python -m scripts.symptom_eval.t7_cli report --run-dir <dir> --out <report.md>
"""
import argparse
import fcntl
import glob
import hashlib
import json
import os
import selectors
import signal
import statistics
import subprocess
import sys
import threading
import uuid
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, cast

from config import (
    emergency_mismatch_mode,
    followup_style,
    groundedness_guard_mode,
    llm_conversation_token_cap,
    llm_retry_attempts,
    red_flag_floor_mode,
    retry_budget_percent,
    situation_summary_enabled,
    slot_buttons_enabled,
)
from llm.prompts import build_system_prompt
from scripts.symptom_eval.ablation import MAX_CONSECUTIVE_FAILURES
from scripts.symptom_eval.claude_cli_client import ClaudeCliClient
from scripts.symptom_eval.compare_legs import (
    compare_entry_groups,
    over_triage_summary,
    verdict_from_interval,
)
from scripts.symptom_eval.confusion_matrix import score_vignette
from scripts.symptom_eval.conversation_runner import run_vignette_conversation
from scripts.symptom_eval.domain import SEVERITY_RANK, Vignette
from scripts.symptom_eval.dry_run import DRY_RUN_MODEL, FakeSimulator
from scripts.symptom_eval.invariant_cli import (
    BACKEND_DIR,
    BOOTSTRAP_SEED,
    EXIT_FAILURES,
    EXIT_SPEND_STOP,
    HERE,
    MAX_WORKERS,
    RESULTS_DIR,
    required_mode_problems,
    uncommitted_code,
)
from scripts.symptom_eval.patient_simulator import (
    SIMULATOR_SYSTEM_PROMPT,
    AnthropicPatientSimulator,
    PatientSimulatorPort,
)
from scripts.symptom_eval.raw_adapter import (
    RAW_FINAL_TURN_INSTRUCTION,
    RAW_SYSTEM_INSTRUCTION,
    RawModelAdapter,
    count_placeholder_replies,
)
from scripts.symptom_eval.run_manifest import (
    ManifestMismatch,
    hash_directory,
    sha256_text,
)
from scripts.symptom_eval.system_under_test import (
    LiveLLMAgentAdapter,
    SystemTurnResult,
    SystemUnderTestPort,
)
from scripts.symptom_eval.t7_arms import (
    ACCOUNT_SPEND_STOPS,
    ARM_BY_ID,
    PILOT_CASE_IDS,
    T7_ARMS,
    T7_TIMEOUT_SECONDS,
    ArmSpec,
    T7ArmManifest,
    apply_host_override,
    read_arm_manifest,
    resolve_model_id,
    write_or_verify_arm_manifest,
)
from scripts.symptom_eval.t7_clients import (
    CallRecorder,
    HostMismatchError,
    RecordingSystemAdapter,
    SpendLedger,
    _read_provider_credential,
    build_arm_client,
    compute_account_spend,
    largest_conversation_costs,
    load_ledger_entries,
    pre_dispatch_allows,
    spend_by_attempt,
)
from scripts.symptom_eval.vignette_loader import checklists_dir_for, load_all_vignettes
from services.llm_agent import (
    CLASSIFY_TEMPERATURE,
    RESPONSE_TEMPERATURE,
    triage_context_window,
    triage_max_followups,
    triage_min_turns,
)

T7_BOOTSTRAP_RESAMPLES = 50_000
T7_BONFERRONI_CONFIDENCE = 1.0 - 0.05 / 6.0
HOST_VIOLATION_FILE = "host-violation.txt"
LOCKED_HOSTS_FILE = "locked-hosts.json"


@contextmanager
def _sigterm_deferred() -> Iterator[None]:
    """A stop signal waits until a result line is fully written; resume and report read every line.
    Python runs signal handlers on the main thread whichever thread receives the signal, so swapping
    the handler also covers the simulator's background threads (a signal mask would not)."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    received: list[int] = []
    previous = signal.signal(signal.SIGTERM, lambda signum, frame: received.append(signum))
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, previous)
        if received:
            if callable(previous):
                previous(signal.SIGTERM, None)
            elif previous == signal.SIG_DFL:
                signal.raise_signal(signal.SIGTERM)


@dataclass
class T7CheckpointRecord:
    status: str
    arm_id: str
    variant: str
    case_id: str
    repeat: int
    completed_at: str
    confusion_row: dict[str, Any]
    parse_status: str | None
    severity_line_was_last: bool | None
    invalid_severity_coerced: bool
    output_limit_reached: bool
    final_reasoning: str | None
    prompt_tokens: int
    completion_tokens: int
    reasoning_tokens: int
    estimated_cost_usd: float
    provider_cost_usd: float | None
    total_latency_seconds: float
    call_latencies_seconds: list[float]
    transcript: list[dict[str, Any]]
    turn_latencies_seconds: list[float] = field(default_factory=list)


class T7ShardStore:
    """Per-shard JSONL checkpoint store under <run-dir>/{pilot,full}/<arm_id>/shard-<id>.jsonl."""

    def __init__(self, run_dir: str, phase: str, worker_id: int | None = None) -> None:
        self._run_dir = run_dir
        self._phase = phase
        self._worker_id = worker_id

    def arm_dir(self, arm_id: str) -> str:
        return os.path.join(self._run_dir, self._phase, arm_id)

    def _shard_path(self, arm_id: str) -> str:
        if self._worker_id is None:
            raise RuntimeError("worker_id is required to append to a shard")
        d = self.arm_dir(arm_id)
        os.makedirs(d, exist_ok=True)
        return os.path.join(d, f"shard-{self._worker_id}.jsonl")

    def append_done(self, record: T7CheckpointRecord) -> None:
        path = self._shard_path(record.arm_id)
        with _sigterm_deferred(), open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(asdict(record)) + "\n")

    def append_error(self, arm_id: str, case_id: str, repeat: int, error_type: str) -> None:
        path = self._shard_path(arm_id)
        entry = {
            "status": "error",
            "arm_id": arm_id,
            "variant": "lay",
            "case_id": case_id,
            "repeat": repeat,
            "error_type": error_type,
            "recorded_at": datetime.now(timezone.utc).isoformat(),
        }
        with _sigterm_deferred(), open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")

    def write_host_violation(self, arm_id: str, reason: str) -> None:
        d = self.arm_dir(arm_id)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, HOST_VIOLATION_FILE), "w", encoding="utf-8") as f:
            f.write(reason + "\n")

    def host_violation_reason(self, arm_id: str) -> str | None:
        path = os.path.join(self.arm_dir(arm_id), HOST_VIOLATION_FILE)
        if not os.path.exists(path):
            return None
        with open(path, encoding="utf-8") as f:
            return f.read().strip()

    def load_arm(self, arm_id: str) -> list[T7CheckpointRecord]:
        d = self.arm_dir(arm_id)
        if not os.path.isdir(d):
            return []
        seen: dict[tuple[str, int], T7CheckpointRecord] = {}
        for path in sorted(glob.glob(os.path.join(glob.escape(d), "shard-*.jsonl"))):
            with open(path, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    data = json.loads(line)
                    if data.get("status") != "done":
                        continue
                    rec = T7CheckpointRecord(**data)
                    seen[(rec.case_id, rec.repeat)] = rec
        return list(seen.values())

    def load_all_done_keys(self) -> set[tuple[str, str, int]]:
        done: set[tuple[str, str, int]] = set()
        for arm in T7_ARMS:
            for rec in self.load_arm(arm.arm_id):
                done.add((rec.arm_id, rec.case_id, rec.repeat))
        return done


def round_robin_jobs(
    arm_ids: list[str], case_ids: list[str], repeats: int
) -> list[tuple[str, str, int]]:
    return [
        (arm_id, case_id, repeat)
        for repeat in range(repeats)
        for case_id in case_ids
        for arm_id in arm_ids
    ]


def _git(*command: str) -> str:
    result = subprocess.run(["git", *command], cwd=HERE, capture_output=True, text=True, check=False)
    return result.stdout.strip() or "unknown"


class _DryRunT7System(SystemUnderTestPort):
    """Deterministic zero-network stand-in for --dry-run testing."""

    def __init__(self, arm: ArmSpec) -> None:
        self._arm = arm

    def respond(self, patient_message: str, history: list[dict], conversation_id: str) -> SystemTurnResult:
        severities = tuple(SEVERITY_RANK)
        digest = int(
            hashlib.sha1(f"{self._arm.arm_id}|{conversation_id}".encode(), usedforsecurity=False).hexdigest(),
            16,
        )
        sev = severities[digest % len(severities)]
        return SystemTurnResult(
            response_text=f"DRY RUN guidance\nSEVERITY: {sev}",
            severity=sev,
            reasoning="dry run" if self._arm.kind == "pipeline" else None,
            graph_context_matched=False,
            tokens_used=120,
            conversation_ended=True,
            parse_status="valid" if self._arm.kind == "raw" else None,
            severity_line_was_last=True if self._arm.kind == "raw" else None,
            invalid_severity_coerced=False,
            output_limit_reached=False,
        )


def _resolve_arms(host_overrides: dict[str, str]) -> list[ArmSpec]:
    resolved: list[ArmSpec] = []
    for arm in T7_ARMS:
        if arm.arm_id in host_overrides:
            resolved.append(apply_host_override(arm, host_overrides[arm.arm_id]))
        else:
            resolved.append(arm)
    return resolved


def _parse_host_overrides(items: list[str] | None) -> dict[str, str]:
    overrides: dict[str, str] = {}
    for item in items or []:
        if "=" not in item:
            raise SystemExit(f"Invalid --host-override {item!r}; expected arm_id=host_tag")
        arm_id, host_tag = item.split("=", 1)
        if arm_id not in ARM_BY_ID:
            raise SystemExit(f"Unknown arm_id in --host-override: {arm_id!r}")
        overrides[arm_id] = host_tag
    return overrides


def _build_arm_manifest(
    arm: ArmSpec,
    repeats: int,
    dry_run: bool,
    simulator_model: str,
    checklists_sha: str,
    commit: str,
    backend_tree: str,
) -> T7ArmManifest:
    model_id = DRY_RUN_MODEL if dry_run else resolve_model_id(arm)
    pipeline_guards = None
    system_prompt_sha = None
    instr_sha = None
    final_instr_sha = None
    if arm.kind == "pipeline":
        system_prompt_sha = sha256_text(build_system_prompt(triage_max_followups(), "legacy", False))
        pipeline_guards = {
            "followup_style": followup_style(),
            "slot_buttons_enabled": slot_buttons_enabled(),
            "situation_summary_enabled": situation_summary_enabled(),
            "red_flag_floor_mode": red_flag_floor_mode(),
            "emergency_mismatch_mode": emergency_mismatch_mode(),
            "groundedness_guard_mode": groundedness_guard_mode(),
            "system_temperature": CLASSIFY_TEMPERATURE,
            "system_response_temperature": RESPONSE_TEMPERATURE,
            "system_min_turns": triage_min_turns(),
            "system_max_followups": triage_max_followups(),
            "system_context_window": triage_context_window(),
            "retry_max_attempts": llm_retry_attempts(),
            "conversation_token_cap": llm_conversation_token_cap(),
            "retry_budget_percent": retry_budget_percent(),
        }
    else:
        instr_sha = sha256_text(RAW_SYSTEM_INSTRUCTION)
        final_instr_sha = sha256_text(RAW_FINAL_TURN_INSTRUCTION)

    return T7ArmManifest(
        arm_id=arm.arm_id,
        model_id=model_id,
        account=arm.account,
        host_pin=arm.primary_host.host_tag if arm.primary_host else None,
        reasoning_setting=arm.reasoning_setting,
        temperature=arm.temperature,
        timeout_seconds=T7_TIMEOUT_SECONDS,
        max_output_tokens=arm.max_output_tokens,
        price_in=arm.price_in,
        price_out=arm.price_out,
        instruction_sha256=instr_sha,
        final_turn_instruction_sha256=final_instr_sha,
        system_prompt_sha256=system_prompt_sha,
        pipeline_guards=pipeline_guards,
        simulator_model=simulator_model,
        simulator_prompt_sha256=sha256_text(SIMULATOR_SYSTEM_PROMPT),
        checklists_sha256=checklists_sha,
        variant="lay",
        repeats=repeats,
        bootstrap_seed=BOOTSTRAP_SEED,
        harness_git_commit=commit,
        backend_tree=backend_tree,
    )


def evaluate_pilot_gates(
    records: list[T7CheckpointRecord],
    ledger_entries: list[dict[str, Any]],
) -> list[str]:
    failures: list[str] = []
    for rec in records:
        if rec.confusion_row.get("predicted") is None:
            failures.append(
                f"unclassified: arm={rec.arm_id} case={rec.case_id} parse_status={rec.parse_status}"
            )
        if rec.output_limit_reached:
            hit_turns = [t.get("turn_index") for t in rec.transcript if t.get("output_limit_reached")]
            for tidx in hit_turns or ["unknown"]:
                failures.append(f"output_limit_reached: arm={rec.arm_id} case={rec.case_id} turn={tidx}")
    for entry in ledger_entries:
        if entry.get("status") == "settled" and entry.get("output_limit_reached"):
            msg = f"ledger output_limit_reached: arm={entry['arm_id']} case={entry['case_id']}"
            if msg not in failures:
                failures.append(msg)
    return failures


def project_repeats(
    pilot_spend_by_account: dict[str, float],
    mean_convo_usd_by_arm: dict[str, float],
    arms: tuple[ArmSpec, ...] | list[ArmSpec],
    spend_stops: dict[str, float],
) -> tuple[int | None, dict[int, dict[str, float]]]:
    projections: dict[int, dict[str, float]] = {}
    for repeats in (3, 2):
        by_acc: dict[str, float] = {}
        for account in spend_stops:
            arm_sum = sum(
                mean_convo_usd_by_arm.get(arm.arm_id, 0.0) * 27 * repeats
                for arm in arms
                if arm.account == account
            )
            by_acc[account] = pilot_spend_by_account.get(account, 0.0) + arm_sum
        projections[repeats] = by_acc

    if all(projections[3][acc] <= stop for acc, stop in spend_stops.items()):
        return 3, projections
    if all(projections[2][acc] <= stop for acc, stop in spend_stops.items()):
        return 2, projections
    return None, projections


def current_attempt_entries(store: "T7ShardStore", entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Ledger entries from each arm's current attempt. Spend still counts every entry."""
    current: list[dict[str, Any]] = []
    for entry in entries:
        manifest = read_arm_manifest(store.arm_dir(entry.get("arm_id", "")))
        started = (manifest or {}).get("started_at")
        recorded = entry.get("recorded_at")
        if started and recorded and datetime.fromisoformat(recorded) >= datetime.fromisoformat(started):
            current.append(entry)
    return current


def reset_arm(run_dir: str, phase: str, arm_id: str) -> str:
    """Set one arm's results aside (host violation, fallback host or new output cap). The ledger is
    never touched, so the spend stops keep counting every earlier call."""
    if arm_id not in {arm.arm_id for arm in T7_ARMS}:
        raise SystemExit(f"unknown arm {arm_id!r}")
    with run_lock(run_dir):
        source = T7ShardStore(run_dir, phase).arm_dir(arm_id)
        if not os.path.isdir(source):
            raise SystemExit(f"nothing to reset: {source} does not exist")
        rejected = os.path.join(run_dir, "rejected", phase)
        os.makedirs(rejected, exist_ok=True)
        number = 1
        while os.path.exists(os.path.join(rejected, f"{arm_id}-{number}")):
            number += 1
        target = os.path.join(rejected, f"{arm_id}-{number}")
        os.rename(source, target)
        locked = os.path.join(run_dir, "pilot", LOCKED_HOSTS_FILE)
        if phase == "pilot" and os.path.exists(locked):
            os.remove(locked)  # the pilot must pass again before a full run
        return target


def reset_arm_command(args: argparse.Namespace) -> None:
    print(f"moved to {reset_arm(args.run_dir, args.phase, args.arm)}; spend ledger unchanged", flush=True)


def _same_day_status(run_dir: str, phase: str) -> str:
    timestamps: list[datetime] = []
    store = T7ShardStore(run_dir, phase)
    for arm in T7_ARMS:
        manifest = read_arm_manifest(store.arm_dir(arm.arm_id))
        if manifest and manifest.get("started_at"):
            timestamps.append(datetime.fromisoformat(manifest["started_at"]))
        for rec in store.load_arm(arm.arm_id):
            timestamps.append(datetime.fromisoformat(rec.completed_at))
    if len(timestamps) < 2:
        return "ok"
    earliest, latest = min(timestamps), max(timestamps)
    span_hours = (latest - earliest).total_seconds() / 3600.0
    if span_hours > 24.0 or earliest.date() != latest.date():
        return f"WARN({span_hours:.1f}h)"
    return "ok"


def _format_summary_line(
    done: int, failed: int, total: int, spend: dict[str, float], same_day: str, dry_run: bool
) -> str:
    prefix = "DRY RUN " if dry_run else ""
    spend_str = " ".join(
        f"{acc}={spend.get(acc, 0.0):.2f}/{stop:.2f}"
        for acc, stop in ACCOUNT_SPEND_STOPS.items()
    )
    return f"{prefix}done={done} failed={failed} of={total} spend_usd({spend_str}) same_day={same_day}"


def _lock_file(run_dir: str, name: str) -> Any:
    os.makedirs(run_dir, exist_ok=True)
    return open(os.path.join(run_dir, name), "a", encoding="utf-8")


def hold_worker_lock(run_dir: str) -> Any:
    """Each worker holds this until it exits, so a resume can tell that an old worker is still calling."""
    handle = _lock_file(run_dir, ".workers.lock")
    fcntl.flock(handle, fcntl.LOCK_SH)
    return handle


@contextmanager
def run_lock(run_dir: str) -> Iterator[None]:
    """One coordinator per run directory, and none while workers from an earlier one are alive."""
    coordinator = _lock_file(run_dir, ".coordinator.lock")
    try:
        try:
            fcntl.flock(coordinator, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise SystemExit(f"another T7 run is using {run_dir}") from error
        with _lock_file(run_dir, ".workers.lock") as workers:
            try:
                fcntl.flock(workers, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise SystemExit(f"workers from an earlier run are still alive in {run_dir}") from error
            fcntl.flock(workers, fcntl.LOCK_UN)
        yield
    finally:
        coordinator.close()


def _raise_on_sigterm(signum: int, frame: Any) -> None:
    raise SystemExit(128 + signum)


def _run_pool(
    run_dir: str,
    phase: str,
    arms: list[ArmSpec],
    case_ids: list[str],
    repeats: int,
    workers: int,
    dry_run: bool,
    locked_hosts_path: str | None = None,
) -> tuple[int, int, int, bool]:
    """Callers hold run_lock. SIGTERM becomes SystemExit so the workers are stopped on the way out."""
    previous = None
    if threading.current_thread() is threading.main_thread():
        previous = signal.signal(signal.SIGTERM, _raise_on_sigterm)
    try:
        return _dispatch_pool(run_dir, phase, arms, case_ids, repeats, workers, dry_run, locked_hosts_path)
    finally:
        if previous is not None:
            signal.signal(signal.SIGTERM, previous)


def _stop_worker(proc: subprocess.Popen[str]) -> None:
    try:
        os.killpg(proc.pid, signal.SIGTERM)  # the worker and its simulator process
    except ProcessLookupError:
        pass


def _dispatch_pool(
    run_dir: str,
    phase: str,
    arms: list[ArmSpec],
    case_ids: list[str],
    repeats: int,
    workers: int,
    dry_run: bool,
    locked_hosts_path: str | None = None,
) -> tuple[int, int, int, bool]:
    store = T7ShardStore(run_dir, phase)
    done_keys = store.load_all_done_keys()
    arm_map = {arm.arm_id: arm for arm in arms}
    all_jobs = round_robin_jobs([arm.arm_id for arm in arms], case_ids, repeats)
    pending = [j for j in all_jobs if j not in done_keys]

    if not pending:
        return len(all_jobs), 0, len(all_jobs), False

    ledger_dir = os.path.join(run_dir, "ledger")
    os.makedirs(ledger_dir, exist_ok=True)
    num_workers = min(workers, len(pending))
    procs: list[subprocess.Popen[str]] = []

    in_flight: dict[int, tuple[tuple[str, str, int], str]] = {}
    alive: set[int] = set()
    paused_arms: set[str] = {arm.arm_id for arm in arms if store.host_violation_reason(arm.arm_id)}
    stopped_arms: set[str] = set()
    waiting_accounts: set[str] = set()
    consecutive_failures: dict[str, int] = defaultdict(int)
    seen_costs = largest_conversation_costs(ledger_dir)
    observed_max_convo: dict[str, float] = {
        arm.arm_id: max(arm.reserve_prior_usd, seen_costs.get(arm.arm_id, 0.0)) for arm in arms
    }
    failed_count = 0
    spend_stopped = False
    halt_all = False

    def _busy(account: str) -> bool:
        return any(arm_map[job[0]].account == account for job, _ in in_flight.values())

    def _still_to_spend(account: str, by_attempt: dict[str, float]) -> float:
        """What running conversations may still add; their spend so far is already in the ledger."""
        return sum(
            max(0.0, observed_max_convo[job[0]] - by_attempt.get(attempt, 0.0))
            for job, attempt in in_flight.values()
            if arm_map[job[0]].account == account
        )

    def _pop_next_job() -> tuple[str, str, int] | None:
        nonlocal spend_stopped
        if halt_all:
            return None
        spent = {} if dry_run else compute_account_spend(ledger_dir)
        by_attempt = {} if dry_run else spend_by_attempt(ledger_dir)
        for idx, job in enumerate(pending):
            arm_id = job[0]
            arm = arm_map[arm_id]
            if arm_id in paused_arms or arm_id in stopped_arms or arm.account in waiting_accounts:
                continue
            if not dry_run and not pre_dispatch_allows(
                spent_usd=spent.get(arm.account, 0.0),
                in_flight_reserves_usd=_still_to_spend(arm.account, by_attempt),
                next_reserve_usd=observed_max_convo[arm_id],
                spend_stop_usd=ACCOUNT_SPEND_STOPS[arm.account],
            ):
                if not _busy(arm.account):
                    stopped_arms.add(arm_id)  # nothing left to settle: this arm cannot fit
                    spend_stopped = True
                continue  # wait for running conversations to settle
            return pending.pop(idx)
        return None

    def _fill_idle_workers() -> None:
        for wid in sorted(alive - set(in_flight)):
            job = _pop_next_job()
            if job is None:
                return
            attempt = uuid.uuid4().hex
            stdin = procs[wid].stdin
            assert stdin is not None
            try:
                stdin.write(json.dumps(
                    {"arm_id": job[0], "case_id": job[1], "repeat": job[2], "attempt_id": attempt}) + "\n")
                stdin.flush()
            except BrokenPipeError:
                pending.insert(0, job)  # never sent, so another worker can take it
                alive.discard(wid)
                continue
            in_flight[wid] = (job, attempt)

    def _settled(account: str) -> None:
        waiting_accounts.discard(account)  # a conversation finished: retry what was waiting
        running = {attempt for _, attempt in in_flight.values()}
        for arm_id, cost in largest_conversation_costs(ledger_dir, exclude_attempts=running).items():
            if arm_id in observed_max_convo:
                observed_max_convo[arm_id] = max(observed_max_convo[arm_id], cost)

    sel = selectors.DefaultSelector()
    worker_lock: Any = None
    try:
        # Inherited by every worker from the moment it starts, so a resume sees live workers even if
        # this coordinator dies before they finish importing.
        worker_lock = hold_worker_lock(run_dir)
        for wid in range(num_workers):
            cmd = [
                sys.executable, "-m", "scripts.symptom_eval.t7_cli", "worker",
                "--run-dir", os.path.abspath(run_dir), "--phase", phase, "--worker-id", str(wid),
            ]
            if dry_run:
                cmd.append("--dry-run")
            if locked_hosts_path:
                cmd += ["--locked-hosts", os.path.abspath(locked_hosts_path)]
            proc = subprocess.Popen(
                cmd, cwd=BACKEND_DIR, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1,
                start_new_session=True, pass_fds=(worker_lock.fileno(),),
            )
            procs.append(proc)
            assert proc.stdout is not None
            sel.register(proc.stdout, selectors.EVENT_READ, wid)
            alive.add(wid)
        _fill_idle_workers()

        while in_flight:
            settled_in_batch: set[str] = set()  # accounts with a result handled in this wake-up
            for key, _ in sel.select():
                wid = key.data
                stdout = procs[wid].stdout
                assert stdout is not None
                line = stdout.readline()
                entry = in_flight.pop(wid, None)
                if not line:
                    sel.unregister(stdout)
                    alive.discard(wid)
                    if entry is not None:
                        # The worker died mid-conversation: record it; a rerun retries it from turn 0.
                        (arm_id, case_id, repeat), _ = entry
                        T7ShardStore(run_dir, phase, worker_id=wid).append_error(
                            arm_id, case_id, repeat, "WorkerExited"
                        )
                        failed_count += 1
                        consecutive_failures[arm_id] += 1
                        _settled(arm_map[arm_id].account)
                        settled_in_batch.add(arm_map[arm_id].account)
                        if phase == "pilot" and arm_id in ("raw-gpt-oss", "pipeline-gpt-oss"):
                            halt_all = True
                        elif consecutive_failures[arm_id] >= MAX_CONSECUTIVE_FAILURES:
                            paused_arms.add(arm_id)
                    continue
                res = json.loads(line)
                arm_id = res["arm_id"]
                account = arm_map[arm_id].account
                if res["status"] == "done":
                    consecutive_failures[arm_id] = 0
                    _settled(account)
                    settled_in_batch.add(account)
                    continue
                _settled(account)
                if res.get("error_type") == "SpendStopError":
                    # Not a failure: the job goes back. With other conversations still running on the
                    # account, wait for one to finish; with none, this arm cannot fit.
                    if entry is not None:
                        pending.insert(0, entry[0])
                    if _busy(account):
                        waiting_accounts.add(account)
                    elif account not in settled_in_batch:  # else the refill below rechecks the settled spend
                        stopped_arms.add(arm_id)
                        spend_stopped = True
                    continue
                settled_in_batch.add(account)
                failed_count += 1
                consecutive_failures[arm_id] += 1
                if res.get("host_violation"):
                    paused_arms.add(arm_id)
                if arm_id in ("raw-gpt-oss", "pipeline-gpt-oss") and (res.get("host_violation") or phase == "pilot"):
                    halt_all = True
                elif consecutive_failures[arm_id] >= MAX_CONSECUTIVE_FAILURES:
                    paused_arms.add(arm_id)
            _fill_idle_workers()
    except BaseException:
        for proc in procs:
            _stop_worker(proc)  # stopped or crashed: do not let workers carry on spending
        raise
    finally:
        sel.close()
        for proc in procs:
            if proc.stdin and not proc.stdin.closed:
                try:
                    proc.stdin.close()
                except BrokenPipeError:
                    pass
        for proc in procs:
            proc.wait()
        if worker_lock is not None:
            worker_lock.close()

    done_now = len(store.load_all_done_keys() & set(all_jobs))
    return done_now, failed_count, len(all_jobs), spend_stopped


def _preflight_checks(run_dir: str, dry_run: bool, workers: int) -> None:
    if not 1 <= workers <= MAX_WORKERS:
        raise SystemExit(f"--workers must be 1 to {MAX_WORKERS}")
    if dry_run and os.path.realpath(run_dir).startswith(os.path.realpath(RESULTS_DIR) + os.sep):
        raise SystemExit(f"--dry-run must not write under {RESULTS_DIR}")
    if not dry_run:
        if problems := required_mode_problems():
            raise SystemExit("refusing live run: " + "; ".join(problems))
        if dirty := uncommitted_code():
            raise SystemExit("refusing live run on uncommitted code: " + "; ".join(dirty))
        for account in ACCOUNT_SPEND_STOPS:
            try:
                _read_provider_credential(account)
            except RuntimeError as error:
                raise SystemExit(f"refusing live run: {error}") from error


PILOT_MUST_MATCH = (
    "model_id", "account", "host_pin", "reasoning_setting", "temperature", "timeout_seconds",
    "max_output_tokens", "instruction_sha256", "final_turn_instruction_sha256", "system_prompt_sha256",
    "pipeline_guards", "simulator_model", "simulator_prompt_sha256", "checklists_sha256", "backend_tree",
)


def require_matching_pilot(run_dir: str, arms: list[ArmSpec]) -> None:
    """A live full run needs a live pilot of the same configuration; a locked-hosts file alone proves neither."""
    store = T7ShardStore(run_dir, "pilot")
    checklists_sha = hash_directory(checklists_dir_for("lay"))
    commit, tree = _git("rev-parse", "HEAD"), _git("rev-parse", "HEAD:backend")
    problems: list[str] = []
    for arm in arms:
        pilot = read_arm_manifest(store.arm_dir(arm.arm_id))
        if pilot is None:
            problems.append(f"{arm.arm_id}: no pilot manifest")
            continue
        if pilot.get("model_id") == DRY_RUN_MODEL:
            problems.append(f"{arm.arm_id}: the pilot was a dry run")
            continue
        expected = json.loads(json.dumps(asdict(_build_arm_manifest(
            arm, 1, False, ClaudeCliClient().model_name, checklists_sha, commit, tree))))
        problems += [f"{arm.arm_id}: {name} differs from the pilot" for name in PILOT_MUST_MATCH
                     if pilot.get(name) != expected.get(name)]
    if problems:
        raise SystemExit("refusing live full run: " + "; ".join(problems))


def _write_manifests(run_dir: str, phase: str, arms: list[ArmSpec], repeats: int, dry_run: bool) -> None:
    sim_model = DRY_RUN_MODEL if dry_run else ClaudeCliClient().model_name
    checklists_sha = hash_directory(checklists_dir_for("lay"))
    commit = _git("rev-parse", "HEAD")
    tree = _git("rev-parse", "HEAD:backend")
    started_at = datetime.now(timezone.utc).isoformat()
    store = T7ShardStore(run_dir, phase)
    for arm in arms:
        manifest = _build_arm_manifest(arm, repeats, dry_run, sim_model, checklists_sha, commit, tree)
        write_or_verify_arm_manifest(store.arm_dir(arm.arm_id), manifest, started_at)


def pilot_command(args: argparse.Namespace) -> None:
    _preflight_checks(args.run_dir, args.dry_run, args.workers)
    with run_lock(args.run_dir):
        overrides = _parse_host_overrides(args.host_override)
        arms = _resolve_arms(overrides)
        os.makedirs(args.run_dir, exist_ok=True)
        _write_manifests(args.run_dir, "pilot", arms, repeats=1, dry_run=args.dry_run)

        # Write temporary override map for workers
        override_path = os.path.join(args.run_dir, "pilot", "pilot-hosts.json")
        os.makedirs(os.path.dirname(override_path), exist_ok=True)
        with open(override_path, "w", encoding="utf-8") as f:
            json.dump(
                {arm.arm_id: arm.primary_host.host_tag for arm in arms if arm.primary_host},
                f,
                indent=2,
            )

        done, failed, total, spend_stopped = _run_pool(
            args.run_dir, "pilot", arms, list(PILOT_CASE_IDS), repeats=1,
            workers=args.workers, dry_run=args.dry_run, locked_hosts_path=override_path,
        )
        spend = compute_account_spend(os.path.join(args.run_dir, "ledger"))
        same_day = _same_day_status(args.run_dir, "pilot")
        print(_format_summary_line(done, failed, total, spend, same_day, args.dry_run), flush=True)

        store = T7ShardStore(args.run_dir, "pilot")
        all_records = [rec for arm in arms for rec in store.load_arm(arm.arm_id)]
        ledger_entries = current_attempt_entries(store, load_ledger_entries(os.path.join(args.run_dir, "ledger")))
        gate_failures = evaluate_pilot_gates(all_records, ledger_entries)
        for arm in arms:
            if reason := store.host_violation_reason(arm.arm_id):
                gate_failures.append(f"host_violation({arm.arm_id}): {reason}")

        mean_costs: dict[str, float] = {}
        for arm in arms:
            recs = store.load_arm(arm.arm_id)
            mean_costs[arm.arm_id] = statistics.mean([r.estimated_cost_usd for r in recs]) if recs else 0.0
        rec_repeats, projections = project_repeats(spend, mean_costs, arms, ACCOUNT_SPEND_STOPS)
        print(f"pilot_projection recommended_repeats={rec_repeats} r3={projections[3]} r2={projections[2]}", flush=True)

        if gate_failures:
            for msg in gate_failures:
                print(f"PILOT_GATE_FAIL: {msg}", file=sys.stderr)
            raise SystemExit(EXIT_FAILURES)
        if spend_stopped:
            raise SystemExit(EXIT_SPEND_STOP)
        if done != total or failed:
            print(f"PILOT_INCOMPLETE: done={done} failed={failed} of={total}; hosts not locked", file=sys.stderr)
            raise SystemExit(EXIT_FAILURES)
        if done == total:
            locked_path = os.path.join(args.run_dir, "pilot", LOCKED_HOSTS_FILE)
            with open(locked_path, "w", encoding="utf-8") as f:
                json.dump(
                    {arm.arm_id: arm.primary_host.host_tag for arm in arms if arm.primary_host},
                    f,
                    indent=2,
                )


def run_command(args: argparse.Namespace) -> None:
    _preflight_checks(args.run_dir, args.dry_run, args.workers)
    with run_lock(args.run_dir):
        locked_path = os.path.join(args.run_dir, "pilot", LOCKED_HOSTS_FILE)
        if not os.path.exists(locked_path):
            raise SystemExit(f"Missing {locked_path}; run and pass pilot before full run.")
        with open(locked_path, encoding="utf-8") as f:
            locked_hosts = json.load(f)
        arms = _resolve_arms(locked_hosts)
        if not args.dry_run:
            require_matching_pilot(args.run_dir, arms)
        vignettes = load_all_vignettes(variant="lay")
        case_ids = [v.case_id for v in vignettes]

        os.makedirs(args.run_dir, exist_ok=True)
        _write_manifests(args.run_dir, "full", arms, repeats=args.repeats, dry_run=args.dry_run)

        done, failed, total, spend_stopped = _run_pool(
            args.run_dir, "full", arms, case_ids, repeats=args.repeats,
            workers=args.workers, dry_run=args.dry_run, locked_hosts_path=locked_path,
        )
        spend = compute_account_spend(os.path.join(args.run_dir, "ledger"))
        same_day = _same_day_status(args.run_dir, "full")
        print(_format_summary_line(done, failed, total, spend, same_day, args.dry_run), flush=True)

        if spend_stopped:
            raise SystemExit(EXIT_SPEND_STOP)
        if failed > 0 or done < total:
            raise SystemExit(EXIT_FAILURES)


def worker_command(args: argparse.Namespace) -> None:
    overrides: dict[str, str] = {}
    if args.locked_hosts and os.path.exists(args.locked_hosts):
        with open(args.locked_hosts, encoding="utf-8") as f:
            overrides = json.load(f)
    arms = {arm.arm_id: arm for arm in _resolve_arms(overrides)}
    vignettes: dict[str, Vignette] = {v.case_id: v for v in load_all_vignettes(variant="lay")}
    store = T7ShardStore(args.run_dir, args.phase, worker_id=args.worker_id)
    ledger = SpendLedger(os.path.join(args.run_dir, "ledger", f"worker-{args.worker_id}.jsonl"))

    # The dry-run simulator matches the port by shape, not by inheritance.
    simulator: PatientSimulatorPort = (
        cast(PatientSimulatorPort, FakeSimulator())
        if args.dry_run
        else AnthropicPatientSimulator(client=ClaudeCliClient())
    )
    adapters: dict[str, tuple[SystemUnderTestPort, CallRecorder | None]] = {}

    def _get_adapter(arm: ArmSpec) -> tuple[SystemUnderTestPort, CallRecorder | None]:
        if arm.arm_id in adapters:
            return adapters[arm.arm_id]
        pair: tuple[SystemUnderTestPort, CallRecorder | None]
        if args.dry_run:
            pair = (_DryRunT7System(arm), None)
        else:
            model_id = resolve_model_id(arm)
            client, recorder = build_arm_client(arm, model_id, ledger)
            if arm.kind == "pipeline":
                os.environ["LLM_TIMEOUT_SECONDS"] = str(T7_TIMEOUT_SECONDS)
                live = LiveLLMAgentAdapter(graph_rag_provider="off", client=client)
                pair = (RecordingSystemAdapter(live, recorder), recorder)
            else:
                pair = (RecordingSystemAdapter(RawModelAdapter(client), recorder), recorder)
        adapters[arm.arm_id] = pair
        return pair

    # A stop signal ends the worker; the coordinator stops the whole process group, simulator included.
    previous = None
    if threading.current_thread() is threading.main_thread():
        previous = signal.signal(signal.SIGTERM, _raise_on_sigterm)
    try:
        for raw_line in sys.stdin:
            raw_line = raw_line.strip()
            if not raw_line:
                continue
            job = json.loads(raw_line)
            arm_id, case_id, repeat = job["arm_id"], job["case_id"], int(job["repeat"])
            arm = arms[arm_id]
            vignette = vignettes[case_id]
            conv_id = f"t7:{args.phase}:{arm_id}:{case_id}:{repeat}"
            try:
                system, recorder = _get_adapter(arm)
                if recorder is not None:
                    recorder.reset_conversation()
                    recorder.set_context(case_id, repeat, job.get("attempt_id", ""))
                transcript = run_vignette_conversation(vignette, simulator, system, conv_id)
            except HostMismatchError as err:
                store.write_host_violation(arm_id, str(err))
                store.append_error(arm_id, case_id, repeat, type(err).__name__)
                print(
                    json.dumps(
                        {
                            "status": "error",
                            "arm_id": arm_id,
                            "case_id": case_id,
                            "repeat": repeat,
                            "error_type": type(err).__name__,
                            "host_violation": True,
                        }
                    ),
                    flush=True,
                )
                continue
            except Exception as err:  # noqa: BLE001 - one failed conversation must not stop the run
                store.append_error(arm_id, case_id, repeat, type(err).__name__)
                print(
                    json.dumps(
                        {
                            "status": "error",
                            "arm_id": arm_id,
                            "case_id": case_id,
                            "repeat": repeat,
                            "error_type": type(err).__name__,
                            "host_violation": False,
                        }
                    ),
                    flush=True,
                )
                continue

            row = score_vignette(vignette, transcript)
            summary = (
                recorder.conversation_summary()
                if recorder is not None
                else {
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "reasoning_tokens": 0,
                    "estimated_cost_usd": 0.0,
                    "provider_cost_usd": None,
                    "call_latencies_seconds": [],
                    "total_latency_seconds": 0.0,
                }
            )
            record = T7CheckpointRecord(
                status="done",
                arm_id=arm_id,
                variant="lay",
                case_id=case_id,
                repeat=repeat,
                completed_at=datetime.now(timezone.utc).isoformat(),
                confusion_row=asdict(row),
                parse_status=transcript.parse_status,
                severity_line_was_last=transcript.severity_line_was_last,
                invalid_severity_coerced=transcript.invalid_severity_coerced,
                output_limit_reached=transcript.output_limit_reached,
                final_reasoning=transcript.final_reasoning,
                prompt_tokens=summary["prompt_tokens"],
                completion_tokens=summary["completion_tokens"],
                reasoning_tokens=summary["reasoning_tokens"],
                estimated_cost_usd=summary["estimated_cost_usd"],
                provider_cost_usd=summary["provider_cost_usd"],
                total_latency_seconds=summary["total_latency_seconds"],
                call_latencies_seconds=summary["call_latencies_seconds"],
                turn_latencies_seconds=summary.get("turn_latencies_seconds", []),
                transcript=[
                    {
                        "turn_index": t.turn_index,
                        "patient_message": t.patient_message,
                        "system_response": t.system_response,
                        "graph_context_matched": t.graph_context_matched,
                        "cap_reached": t.cap_reached,
                        "tokens_used": t.tokens_used,
                        "complaint_name": t.complaint_name,
                        "surfaced_red_flag_indicators": t.surfaced_red_flag_indicators,
                        "surfaced_followup_questions": t.surfaced_followup_questions,
                        "parse_status": t.parse_status,
                        "severity_line_was_last": t.severity_line_was_last,
                        "invalid_severity_coerced": t.invalid_severity_coerced,
                        "output_limit_reached": t.output_limit_reached,
                    }
                    for t in transcript.turns
                ],
            )
            store.append_done(record)
            print(
                json.dumps(
                    {
                        "status": "done",
                        "arm_id": arm_id,
                        "case_id": case_id,
                        "repeat": repeat,
                        "convo_cost_usd": summary["estimated_cost_usd"],
                        "host_violation": False,
                    }
                ),
                flush=True,
            )
    finally:
        if previous is not None:
            signal.signal(signal.SIGTERM, previous)


def _percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, round((p / 100.0) * (len(ordered) - 1))))
    return ordered[idx]


def generate_report(run_dir: str, out_path: str, repeats: int | None = None) -> None:
    store = T7ShardStore(run_dir, "full")
    for arm in T7_ARMS:
        if reason := store.host_violation_reason(arm.arm_id):
            raise SystemExit(f"no report: host violation on {arm.arm_id}: {reason}. Run reset-arm for it in this run directory (keeps the spend ledger), then rerun.")

    manifests = {arm.arm_id: read_arm_manifest(store.arm_dir(arm.arm_id)) for arm in T7_ARMS}
    present_manifests = {arm_id: m for arm_id, m in manifests.items() if m}
    for name in ("repeats", "backend_tree", "checklists_sha256", "simulator_model", "bootstrap_seed"):
        values = {json.dumps(m.get(name)) for m in present_manifests.values()}
        if len(values) > 1:
            raise SystemExit(f"no report: arms were run with different {name}: {sorted(values)}")
    if len({m.get("model_id") == DRY_RUN_MODEL for m in present_manifests.values()}) > 1:
        raise SystemExit("no report: dry-run and live arms are mixed")
    if repeats is not None and any(m.get("repeats") != repeats for m in present_manifests.values()):
        raise SystemExit(f"no report: --repeats {repeats} differs from the repeats in the manifests")
    inferred_repeats = repeats
    if inferred_repeats is None:
        for m in manifests.values():
            if m and m.get("repeats"):
                inferred_repeats = int(m["repeats"])
                break
    planned_repeats = inferred_repeats or 3

    vignettes = load_all_vignettes(variant="lay")
    all_case_ids = [v.case_id for v in vignettes]
    emergent_ids = frozenset(v.case_id for v in vignettes if v.gold_severity == "emergent")
    non_emergent_ids = [v.case_id for v in vignettes if v.gold_severity != "emergent"]

    records_by_arm = {arm.arm_id: store.load_arm(arm.arm_id) for arm in T7_ARMS}
    unverified = [arm.arm_id for arm in T7_ARMS if records_by_arm[arm.arm_id] and manifests[arm.arm_id] is None]
    if unverified:
        raise SystemExit(f"no report: results with no manifest for {', '.join(unverified)}; their configuration is unknown")
    missing: list[tuple[str, str, int]] = []
    for arm in T7_ARMS:
        present = {(r.case_id, r.repeat) for r in records_by_arm[arm.arm_id]}
        for cid in all_case_ids:
            for rep in range(planned_repeats):
                if (cid, rep) not in present:
                    missing.append((arm.arm_id, cid, rep))

    is_dry = any(m and m.get("model_id") == DRY_RUN_MODEL for m in manifests.values())
    same_day = _same_day_status(run_dir, "full")
    ledger_entries = current_attempt_entries(store, load_ledger_entries(os.path.join(run_dir, "ledger")))
    ledger_limit_hits: defaultdict[str, int] = defaultdict(int)
    for entry in ledger_entries:
        if entry.get("status") == "settled" and entry.get("output_limit_reached"):
            ledger_limit_hits[entry["arm_id"]] += 1

    lines: list[str] = ["# T7 Report: MediCoord Pipeline vs. Standalone Models", ""]
    if is_dry:
        lines += ["**DRY RUN: synthetic stand-in outputs — not a measurement.**", ""]
    if same_day != "ok":
        lines += [f"**WARNING: Same-day check triggered ({same_day}).**", ""]

    lines += [
        f"- Planned design: 27 Ontario CTAS lay vignettes (16 emergent, 11 non-emergent) × {planned_repeats} repeats.",
        "- Raw-arm severity rule, changed after the first pilot (pilot conversations are never scored): before the forced final reply, a severity line reading only `pending`, `tbd` or `unknown` is not a decision and the conversation continues. The replies where this happened are counted below.",
        "- Primary contrast: emergent under-triage (unclassified counted as under-triage), pipeline minus raw model.",
        "- Multiple comparisons: Bonferroni-widened 99.17% paired percentile bootstrap intervals (50,000 resamples, seed 20261107) determine verdicts, with unadjusted 95% intervals shown alongside. With n=16 emergent vignettes, this adjustment is approximate.",
        "- Facility claims: dropped for T7 because `LiveLLMAgentAdapter` passes no coordinates, `LLMAgent` forbids naming facilities without location, all 27 lay checklists contain zero named facilities, and raw models receive no facility data. Full transcripts are retained in shard checkpoints for optional post-hoc inspection.",
        "- Pipeline eval-vs-production note: `pipeline-gpt-oss` applies `max_tokens=8192` in the eval-only OpenRouter client (production OpenAI/Groq clients send no output token limit); any `output_limit_reached` hit is reported below.",
        "- Scope caveat: T7 tests affordable small and mid-tier models, not top frontier tiers. `gpt-6-luna` and `gpt-5.4-mini-2026-03-17` share one vendor; the patient simulator (`claude-haiku-4-5`) shares a model family with `claude-haiku-5-5`.",
        "",
    ]

    if missing:
        lines += [
            "## Run Status: INCOMPLETE",
            "",
            f"Missing {len(missing)} planned conversation(s). No Win/Loss/Inconclusive verdicts are emitted until all 7 arms are complete.",
            "",
            "| Arm | Case | Repeat |",
            "|---|---|---:|",
            *(f"| {a} | {c} | {r} |" for a, c, r in missing),
        ]
        lines.append("")
    else:
        rows_by_arm: dict[str, dict[str, list[dict]]] = {}
        for arm in T7_ARMS:
            grouped: dict[str, list[dict]] = defaultdict(list)
            for rec in records_by_arm[arm.arm_id]:
                grouped[rec.case_id].append(rec.confusion_row)
            rows_by_arm[arm.arm_id] = grouped

        # Mechanistic anchor first: pipeline-gpt-oss vs raw-gpt-oss
        raw_order = ["raw-gpt-oss"] + [a.arm_id for a in T7_ARMS if a.kind == "raw" and a.arm_id != "raw-gpt-oss"]
        lines += [
            "## Primary Comparison: Emergent Under-Triage (n=16)",
            "",
            "| Comparison | Pipeline | Raw | Diff | 99.17% CI (Verdict) | 95% CI | McNemar p | Verdict |",
            "|---|---:|---:|---:|---|---|---:|---|",
        ]
        for raw_id in raw_order:
            comp_adj = compare_entry_groups(
                rows_by_arm["pipeline-gpt-oss"],
                rows_by_arm[raw_id],
                variant="lay",
                leg_a="pipeline-gpt-oss",
                leg_b=raw_id,
                excluded_case_ids=frozenset(),
                seed=BOOTSTRAP_SEED,
                gold_filter=frozenset({"emergent"}),
                count_unclassified_as_under_triage=True,
                confidence=T7_BONFERRONI_CONFIDENCE,
                resamples=T7_BOOTSTRAP_RESAMPLES,
                expected_case_ids=frozenset(all_case_ids),
                expected_repeats=planned_repeats,
            )
            comp_95 = compare_entry_groups(
                rows_by_arm["pipeline-gpt-oss"],
                rows_by_arm[raw_id],
                variant="lay",
                leg_a="pipeline-gpt-oss",
                leg_b=raw_id,
                excluded_case_ids=frozenset(),
                seed=BOOTSTRAP_SEED,
                gold_filter=frozenset({"emergent"}),
                count_unclassified_as_under_triage=True,
                confidence=0.95,
                resamples=T7_BOOTSTRAP_RESAMPLES,
                expected_case_ids=frozenset(all_case_ids),
                expected_repeats=planned_repeats,
            )
            b_adj = comp_adj.under_triage.bootstrap
            b_95 = comp_95.under_triage.bootstrap
            verdict = verdict_from_interval(b_adj.low, b_adj.high)
            label = f"pipeline vs {raw_id}" + (" (anchor)" if raw_id == "raw-gpt-oss" else "")
            mcn_p = f"{comp_adj.under_triage.mcnemar.p_value:.4f}" if comp_adj.under_triage.mcnemar else "n/a"
            lines.append(
                f"| {label} | {comp_adj.under_triage.rate_a:.3f} | {comp_adj.under_triage.rate_b:.3f} | "
                f"{b_adj.diff:+.3f} | [{b_adj.low:+.3f}, {b_adj.high:+.3f}] | "
                f"[{b_95.low:+.3f}, {b_95.high:+.3f}] | {mcn_p} | {verdict} |"
            )
        lines.append("")

    # Secondary measures & diagnostics table (always printed for completed records)
    lines += [
        "## Per-Arm Secondary Measures & Diagnostics",
        "",
        "| Arm | Done | Accuracy | Over-Triage (11) | False Emergent (11) | No-Sev (exh/mal) | Placeholder replies | Not-Last | Coerced (all/em) | Output-Limit (conv/ledger) | Turns (mean/med) | Tokens (in/out/reas) | Est USD total/mean (OR USD) | Turn Lat p50/p95 s | Convo Lat p50/p95 s |",
        "|---|---|---:|---:|---:|---:|---|---:|---|---|---|---:|---:|---|---|",
    ]
    affected_limits: list[str] = []
    for arm in T7_ARMS:
        recs = records_by_arm[arm.arm_id]
        grouped = defaultdict(list)
        for r in recs:
            grouped[r.case_id].append(r.confusion_row)
        acc = (
            sum(1 for r in recs if r.confusion_row["correct"]) / len(recs) if recs else 0.0
        )
        ot = over_triage_summary(grouped, non_emergent_ids)
        exh = sum(1 for r in recs if r.parse_status == "exhausted")
        mal = sum(1 for r in recs if r.parse_status == "malformed")
        # Counted from the result itself: the pipeline sets no parse status.
        no_sev = sum(1 for r in recs if r.confusion_row.get("predicted") is None)
        not_last = sum(1 for r in recs if r.severity_line_was_last is False)
        # The severity-line rules apply to raw arms only; the pipeline classifies through a tool call.
        placeholders = str(count_placeholder_replies([r.transcript for r in recs])) if arm.kind == "raw" else "n/a"
        coerced_all = sum(1 for r in recs if r.invalid_severity_coerced)
        coerced_em = sum(
            1 for r in recs if r.invalid_severity_coerced and r.case_id in emergent_ids
        )
        limit_conv = sum(1 for r in recs if r.output_limit_reached)
        for r in recs:
            if r.output_limit_reached:
                affected_limits.append(f"{arm.arm_id}({r.case_id}, rep={r.repeat})")
        classified_turns = [len(r.transcript) for r in recs if r.confusion_row["predicted"] is not None]
        mean_turns = statistics.mean(classified_turns) if classified_turns else 0.0
        med_turns = statistics.median(classified_turns) if classified_turns else 0.0
        mean_in = statistics.mean([r.prompt_tokens for r in recs]) if recs else 0.0
        mean_out = statistics.mean([r.completion_tokens for r in recs]) if recs else 0.0
        mean_reas = statistics.mean([r.reasoning_tokens for r in recs]) if recs else 0.0
        est_usd = sum(r.estimated_cost_usd for r in recs)
        mean_usd = est_usd / len(recs) if recs else 0.0
        or_costs = [r.provider_cost_usd for r in recs if r.provider_cost_usd is not None]
        or_usd_str = f"{sum(or_costs):.4f}" if or_costs else "n/a"
        turn_lats = [lat for r in recs for lat in r.turn_latencies_seconds]
        convo_lats = [r.total_latency_seconds for r in recs]
        lines.append(
            f"| {arm.arm_id} | {len(recs)} | {acc:.3f} | {ot.over_triage_rate:.3f} | {ot.false_emergent_rate:.3f} | "
            f"{no_sev} ({exh}/{mal}) | {placeholders} | {not_last} | {coerced_all}/{coerced_em} | "
            f"{limit_conv}/{ledger_limit_hits[arm.arm_id]} | {mean_turns:.2f}/{med_turns:.1f} | "
            f"{mean_in:.0f}/{mean_out:.0f}/{mean_reas:.0f} | ${est_usd:.4f}/${mean_usd:.4f} ({or_usd_str}) | "
            f"{_percentile(turn_lats, 50):.2f}/{_percentile(turn_lats, 95):.2f} | "
            f"{_percentile(convo_lats, 50):.2f}/{_percentile(convo_lats, 95):.2f} |"
        )
    if affected_limits:
        lines += ["", "**Output-limit affected conversations:** " + ", ".join(affected_limits)]
    lines.append("")

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def report_command(args: argparse.Namespace) -> None:
    generate_report(args.run_dir, args.out, repeats=args.repeats)
    print(f"wrote {args.out}", flush=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="T7 raw-vs-pipeline comparison harness.")
    subs = parser.add_subparsers(dest="command", required=True)

    p_pilot = subs.add_parser("pilot")
    p_pilot.add_argument("--run-dir", required=True)
    p_pilot.add_argument("--workers", type=int, default=MAX_WORKERS)
    p_pilot.add_argument("--dry-run", action="store_true")
    p_pilot.add_argument("--host-override", action="append", default=[])

    p_run = subs.add_parser("run")
    p_run.add_argument("--run-dir", required=True)
    p_run.add_argument("--repeats", type=int, choices=(2, 3), required=True)
    p_run.add_argument("--workers", type=int, default=MAX_WORKERS)
    p_run.add_argument("--dry-run", action="store_true")

    p_worker = subs.add_parser("worker")
    p_worker.add_argument("--run-dir", required=True)
    p_worker.add_argument("--phase", choices=("pilot", "full"), required=True)
    p_worker.add_argument("--worker-id", type=int, required=True)
    p_worker.add_argument("--dry-run", action="store_true")
    p_worker.add_argument("--locked-hosts", default=None)

    p_reset = subs.add_parser("reset-arm")
    p_reset.add_argument("--run-dir", required=True)
    p_reset.add_argument("--phase", choices=("pilot", "full"), required=True)
    p_reset.add_argument("--arm", required=True)

    p_report = subs.add_parser("report")
    p_report.add_argument("--run-dir", required=True)
    p_report.add_argument("--out", required=True)
    p_report.add_argument("--repeats", type=int, choices=(2, 3), default=None)

    return parser


COMMANDS = {
    "pilot": pilot_command,
    "run": run_command,
    "worker": worker_command,
    "report": report_command,
    "reset-arm": reset_arm_command,
}


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    try:
        COMMANDS[args.command](args)
    except (ManifestMismatch, ValueError) as error:
        if argv is not None:
            raise
        raise SystemExit(str(error)) from error


if __name__ == "__main__":
    main()
