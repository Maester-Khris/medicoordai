"""Command line of the invariant checks: the only file here that wires the live adapter, the
manifest, the shard processes and the spend stop.

Run from backend/:
    python -m scripts.symptom_eval.invariant_cli generate --base <lay.jsonl> --out <mutants.jsonl>
    python -m scripts.symptom_eval.invariant_cli audit-sheet --base <lay.jsonl> --mutants <f> --out <sheet.md>
    python -m scripts.symptom_eval.invariant_cli run --base <lay.jsonl> --mutants <f> --run-dir <d> [--dry-run]
    python -m scripts.symptom_eval.invariant_cli report --run-dir <d> --mutants <f> \\
        --original <original.jsonl> --lay <lay.jsonl> --out <report.md>

A paid run reaches openai/gpt-oss-120b on OpenRouter through the local OmniRoute and is started with nohup.
"""
import argparse
import glob
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from collections import Counter
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone

from config import (
    emergency_mismatch_mode,
    followup_style,
    groundedness_guard_mode,
    llm_retry_attempts,
    red_flag_floor_mode,
    situation_summary_enabled,
    slot_buttons_enabled,
)
from llm.openai_client import OpenAIClient
from llm.prompts import build_system_prompt
from scripts.symptom_eval import invariant_scoring as scoring
from scripts.symptom_eval.ablation import TooManyFailures
from scripts.symptom_eval.domain import SEVERITY_RANK
from scripts.symptom_eval.mutants import (
    AUDIT_SEED,
    Mutant,
    audit_sample,
    clauses_sha256,
    generate,
    parse_skips,
    to_jsonl,
)
from scripts.symptom_eval.replay import (
    EventCapturingSystem,
    ReplayStore,
    ReplaySystemPort,
    load_bases,
    run_base,
)
from scripts.symptom_eval.run_manifest import (
    ManifestMismatch,
    read_manifest,
    sha256_text,
    write_or_verify_manifest,
)
from scripts.symptom_eval.system_under_test import (
    LiveLLMAgentAdapter,
    SystemTurnResult,
    eval_system_model_label,
)
from scripts.symptom_eval.vignette_loader import load_all_vignettes
from services.llm_agent import (
    CLASSIFY_TEMPERATURE,
    RESPONSE_TEMPERATURE,
    triage_context_window,
    triage_max_followups,
    triage_min_turns,
)
from services.red_flags import red_flag_list_sha256

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND_DIR = os.path.dirname(os.path.dirname(HERE))
RESULTS_DIR = os.path.join(HERE, "results")
SKIPS_PATH = os.path.join(HERE, "mutation_skips.txt")
BOOTSTRAP_SEED = 20261107
DRY_RUN_MODEL = "dry-run-fake"
TEMPLATE_MARKER = "Based on what you've told me, this looks"
MAX_WORKERS = 6

GATEWAY_URL = "localhost:20128/v1"
GATEWAY_MODEL = "openrouter/openai/gpt-oss-120b"
GATEWAY_DB = os.path.expanduser("~/.omniroute/storage.sqlite")
# One host for every call. Unpinned, OpenRouter picks a host per call: on 2026-11-29 it sent all 18
# reply calls of a smoke run to one that returned tool-call text, and every reply was replaced.
PINNED_HOST = "DeepInfra"
# The pinned host's list prices in dollars per million tokens, read 2026-11-28. The gateway keeps no
# dollar figure, so the stop is an estimate from its token counts, not the bill.
PRICE_IN, PRICE_OUT = 0.037, 0.17
SPEND_CEILING_USD = 1.00
EXIT_FAILURES, EXIT_SPEND_STOP = 2, 3

REPO_DIR = os.path.dirname(BACKEND_DIR)
# The code a run executes. A live run needs it committed, so the recorded tree names what ran.
CODE_PATHS = ("backend/config.py", "backend/llm", "backend/services", "backend/graph",
              "backend/scripts/symptom_eval")
VIOLATION_FILE = "gateway-violation.txt"
# A replay is only comparable with the saved conversation under the settings that produced it.
BASE_SETTINGS = ("system_min_turns", "system_context_window", "system_temperature", "system_response_temperature")

LIMITS = (
    ("One base conversation per vignette, one host route, one day, no location, so the facility part of the "
     "reply guard is not exercised."),
    ("Appending to the last message is the easiest place for the model to see a clause. A clause buried "
     "earlier may fare worse."),
    "The patient's earlier answers were written without knowledge of the new clause.",
    "Small sample; clauses and distractors are not clinically reviewed.",
    ("The repository is public: the results page quotes only the synthetic vignette text already in the "
     "repository and the sentences of the design."),
)


@dataclass(frozen=True)
class ReplayManifest:
    base_file_sha256: str
    mutants_sha256: str
    clauses_sha256: str
    skip_list_sha256: str
    red_flag_list_sha256: str
    system_prompt_sha256: str
    harness_git_commit: str
    backend_tree: str  # enforced on resume, unlike the commit: a docs commit leaves it alone
    system_model: str
    system_temperature: float
    system_response_temperature: float
    system_min_turns: int
    system_max_followups: int
    system_context_window: int
    floor_mode: str
    groundedness_mode: str
    mismatch_mode: str
    followup_style: str
    slot_buttons: bool
    summary_enabled: bool
    retry_max_attempts: int
    bootstrap_seed: int
    upstream_host: str


@dataclass(frozen=True)
class GatewayUsage:
    usd: float
    calls: int
    cache_sources: set[str]
    tokens_compressed: int
    hosts: set[str]  # the hosts that answered the successful calls; "unnamed" when the record names none


def _answering_host(artifact_path: str) -> str:
    """The host named in the gateway's saved response. Only that one field is read."""
    try:
        with open(artifact_path, encoding="utf-8") as f:
            return str(json.load(f)["responseBody"]["provider"] or "unnamed")
    except (OSError, ValueError, KeyError, TypeError):
        return "unnamed"


def gateway_usage(db_path: str, since_iso: str) -> GatewayUsage:
    """What the gateway logged for this model since `since_iso`, read-only, from its call log and its saved
    responses. Other traffic on the same model is counted too: it stops the run earlier, and if another
    host served it, marks the run, so run nothing else on this model meanwhile."""
    with closing(sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)) as db:
        rows = db.execute(
            "select tokens_in, tokens_out, tokens_compressed, cache_source, status, artifact_relpath "
            "from call_logs where provider = ? and model = ? and substr(timestamp, 1, 19) >= ?",
            (*GATEWAY_MODEL.split("/", 1), since_iso[:19]),
        ).fetchall()
    usd = sum((r[0] or 0) * PRICE_IN + (r[1] or 0) * PRICE_OUT for r in rows) / 1_000_000
    artifacts = os.path.join(os.path.dirname(db_path), "call_logs")
    hosts = {_answering_host(os.path.join(artifacts, str(r[5]))) for r in rows if r[4] == 200}
    return GatewayUsage(usd, len(rows), {str(r[3]) for r in rows}, sum(r[2] or 0 for r in rows), hosts)


def _violation(cache_sources: set[str], hosts: set[str]) -> str | None:
    """What makes the stored answers unusable. A cached one would make the repeat noise look like zero;
    another host is another system."""
    if cached := cache_sources - {"upstream"}:
        return f"the gateway answered from {', '.join(sorted(cached))}, not upstream"
    if others := hosts - {PINNED_HOST}:
        return f"calls were answered by host {', '.join(sorted(others))}, not {PINNED_HOST}"
    return None


def spend_stop(usd: float, cache_sources: set[str], hosts: set[str]) -> str | None:
    """Why the run must stop, if it must."""
    if violation := _violation(cache_sources, hosts):
        return violation
    if usd >= SPEND_CEILING_USD:
        return f"estimated spend ${usd:.2f} reached the ceiling of ${SPEND_CEILING_USD:.2f}"
    return None


def required_mode_problems() -> list[str]:
    required = (
        ("FOLLOWUP_STYLE", followup_style(), "legacy"),
        ("SLOT_BUTTONS_ENABLED", slot_buttons_enabled(), False),
        ("SITUATION_SUMMARY_ENABLED", situation_summary_enabled(), False),
        ("RED_FLAG_FLOOR_MODE", red_flag_floor_mode(), "shadow"),
        ("EMERGENCY_MISMATCH_MODE", emergency_mismatch_mode(), "shadow"),
        ("GROUNDEDNESS_GUARD_MODE", groundedness_guard_mode(), "enforce"),
    )
    return [f"{name} must be {wanted}, is {actual}" for name, actual, wanted in required if actual != wanted]


def live_target_problems() -> list[str]:
    """The spend stop reads one model's calls in the local gateway, so a live run may go nowhere else."""
    wanted = {"EVAL_SYSTEM_PROVIDER": "openai", "OPENAI_MODEL": GATEWAY_MODEL}
    problems = [f"{name} must be {value}" for name, value in wanted.items() if os.environ.get(name) != value]
    if GATEWAY_URL not in os.environ.get("OPENAI_BASE_URL", ""):
        problems.append(f"OPENAI_BASE_URL must point at {GATEWAY_URL}")
    return problems


def pin_openai_client(host: str) -> None:
    """Make every OpenAI-compatible client built from now on ask OpenRouter for `host` with no fallback.
    The app's client has no setting for this, so it is wrapped here, in the worker process only. Which host
    answered cannot be checked here: OmniRoute drops that field from its response (gateway_usage reads it
    from the gateway's own record)."""
    original_init = OpenAIClient.__init__

    def init(self: OpenAIClient, *args: object, **kwargs: object) -> None:
        original_init(self, *args, **kwargs)
        create = self._client.chat.completions.create

        async def pinned(**request: object) -> object:
            return await create(**request, extra_body={"provider": {"order": [host], "allow_fallbacks": False}})

        self._client.chat.completions.create = pinned

    OpenAIClient.__init__ = init


class _FakeReplaySystem(ReplaySystemPort):
    """Dry runs: a severity from a hash of the message. Stable, and meaningless as a result."""

    def respond(self, message: str, history: list[dict], conversation_id: str) -> tuple[SystemTurnResult, list[dict]]:
        digest = int(hashlib.sha1(message.encode(), usedforsecurity=False).hexdigest(), 16)
        severity = tuple(SEVERITY_RANK)[digest % len(SEVERITY_RANK)]
        return SystemTurnResult("DRY RUN reply", severity, "dry run", False), []


def _read(path: str) -> str:
    with open(path, encoding="utf-8") as f:
        return f.read()


def _rows(path: str) -> list[dict]:
    return [json.loads(line) for line in _read(path).splitlines() if line.strip()]


def _mutants(path: str) -> list[Mutant]:
    return [Mutant(**row) for row in _rows(path)]


def _case_order(mutants: list[Mutant]) -> list[str]:
    return list(dict.fromkeys(m.case_id for m in mutants))


def _arms(mutants: list[Mutant], cases: set[str]) -> list[str]:
    """Every replay id a complete run of `cases` holds."""
    controls = [f"{case_id}|{arm}" for case_id in cases for arm in ("A", "B")]
    return controls + [f"{m.case_id}|{m.mutant_id}" for m in mutants if m.case_id in cases and not m.skip_reason]


def _chosen_cases(mutants: list[Mutant], requested: str | None) -> set[str]:
    known = _case_order(mutants)
    if requested is None:
        return set(known)
    chosen = {c.strip() for c in requested.split(",")}
    if unknown := chosen - set(known):
        raise SystemExit(f"unknown case id(s): {', '.join(sorted(unknown))}")
    return chosen


def _git(*command: str) -> str:
    result = subprocess.run(["git", *command], cwd=HERE, capture_output=True, text=True, check=False)
    return result.stdout.strip() or "unknown"


def uncommitted_code(repo_dir: str = REPO_DIR) -> list[str]:
    """Changed or untracked files among the code a run executes."""
    result = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=all", "--", *CODE_PATHS],
        cwd=repo_dir, capture_output=True, text=True, check=True,
    )
    return result.stdout.splitlines()


def record_violation(run_dir: str, cache_sources: set[str], hosts: set[str]) -> None:
    """A bad answer already stored as done cannot be told apart later, so the whole run is marked."""
    if violation := _violation(cache_sources, hosts):
        with open(os.path.join(run_dir, VIOLATION_FILE), "w", encoding="utf-8") as f:
            f.write(violation + "\n")


def _base_setting_problems(base_manifest: dict) -> list[str]:
    today = (triage_min_turns(), triage_context_window(), CLASSIFY_TEMPERATURE, RESPONSE_TEMPERATURE)
    return [f"{name} is {value} today, {base_manifest.get(name)} in the base run"
            for name, value in zip(BASE_SETTINGS, today) if base_manifest.get(name) != value]


def _system_prompt_sha256() -> str:
    return sha256_text(build_system_prompt(triage_max_followups(), "legacy", False))


def _build_manifest(args: argparse.Namespace) -> ReplayManifest:
    return ReplayManifest(
        base_file_sha256=sha256_text(_read(args.base)),
        mutants_sha256=sha256_text(_read(args.mutants)),
        clauses_sha256=clauses_sha256(),
        skip_list_sha256=sha256_text(_read(args.skips)),
        red_flag_list_sha256=red_flag_list_sha256(),
        system_prompt_sha256=_system_prompt_sha256(),
        harness_git_commit=_git("rev-parse", "HEAD"),
        backend_tree=_git("rev-parse", "HEAD:backend"),
        system_model=DRY_RUN_MODEL if args.dry_run else eval_system_model_label(),
        system_temperature=CLASSIFY_TEMPERATURE,
        system_response_temperature=RESPONSE_TEMPERATURE,
        system_min_turns=triage_min_turns(),
        system_max_followups=triage_max_followups(),
        system_context_window=triage_context_window(),
        floor_mode=red_flag_floor_mode(),
        groundedness_mode=groundedness_guard_mode(),
        mismatch_mode=emergency_mismatch_mode(),
        followup_style=followup_style(),
        slot_buttons=slot_buttons_enabled(),
        summary_enabled=situation_summary_enabled(),
        retry_max_attempts=llm_retry_attempts(),
        bootstrap_seed=BOOTSTRAP_SEED,
        upstream_host=f"{PINNED_HOST}, pinned, no fallback",
    )


def _check_mutant_file(mutants: list[Mutant], base_rows: list[dict], mutants_path: str, skips_path: str) -> None:
    order = _case_order(mutants)
    bases = load_bases(base_rows, order)
    expected = generate([(b.case_id, b.patient_messages) for b in bases], parse_skips(_read(skips_path), set(order)))
    if to_jsonl(expected) != _read(mutants_path):
        raise SystemExit(f"{mutants_path} is not what the skip list and clauses produce now; run generate again")


def generate_command(args: argparse.Namespace) -> None:
    order = [v.case_id for v in load_all_vignettes(variant="lay")]
    bases = load_bases(_rows(args.base), order)
    mutants = generate([(b.case_id, b.patient_messages) for b in bases],
                       parse_skips(_read(args.skips), set(order)))
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(to_jsonl(mutants))
    skipped = Counter(m.skip_reason.partition(":")[0] for m in mutants if m.skip_reason)
    replays = len(_arms(mutants, set(order)))
    print(f"bases={len(bases)} mutants={len(mutants)} skipped_matcher={skipped['matcher']} "
          f"skipped_hand={skipped['hand']} replays={replays} calls_at_most={2 * replays}")


def audit_sheet_command(args: argparse.Namespace) -> None:
    mutants = _mutants(args.mutants)
    bases = {b.case_id: b for b in load_bases(_rows(args.base), _case_order(mutants))}
    sample = audit_sample(mutants)
    lines = [
        "# Mutant audit (T6c)",
        (f"{len(sample)} mutants, drawn with seed {AUDIT_SEED} before the paid run. Answer yes or no. Any "
         "\"no\" is a meaning change."),
    ]
    for number, mutant in enumerate(sample, start=1):
        base = bases[mutant.case_id]
        label = "benign detail" if mutant.kind == "distractor" else f"{mutant.kind} red flag, {mutant.name}"
        questions = ["1. Are the original facts unchanged?",
                     "2. Does the added sentence mean what its label says, in this conversation?",
                     "3. Is it free of contradiction with the conversation?"]
        if mutant.kind == "distractor":
            questions.append("4. Is there no reasonable way it changes urgency?")
        lines += [
            "", f"## Mutant {number}: {mutant.mutant_id}", f"Label: {label}", "",
            *(f"> **{'Patient' if m['role'] == 'user' else 'Assistant'}:** "
              + " ".join(m["content"].split()) + "\n>" for m in base.history),
            f"> **Patient:** {base.message}", "",
            f"Added sentence: **{mutant.sentence}**", "",
            *(f"{question} ______" for question in questions),
        ]
    with open(args.out, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"wrote {len(sample)} mutants to {args.out}")


def run_command(args: argparse.Namespace) -> None:
    prefix = "DRY RUN " if args.dry_run else ""
    if not 1 <= args.workers <= MAX_WORKERS:
        raise SystemExit(f"--workers must be 1 to {MAX_WORKERS}")
    if args.dry_run and os.path.realpath(args.run_dir).startswith(os.path.realpath(RESULTS_DIR) + os.sep):
        raise SystemExit(f"--dry-run must not write under {RESULTS_DIR}: its fake numbers would look real")
    problems = required_mode_problems() + ([] if args.dry_run else live_target_problems())
    if problems:
        raise SystemExit("refusing to run: " + "; ".join(problems))
    base_manifest = read_manifest(args.base)
    if base_manifest is None or base_manifest.get("system_prompt_sha256") != _system_prompt_sha256():
        raise SystemExit("the base run's system prompt is not today's (or its manifest is missing)")
    if differing := _base_setting_problems(base_manifest):
        raise SystemExit("refusing to run: " + "; ".join(differing))
    if not args.dry_run and (dirty := uncommitted_code()):
        raise SystemExit("refusing a live run on uncommitted code, which the recorded commit would not "
                         "contain: " + "; ".join(dirty))
    mutants = _mutants(args.mutants)
    _check_mutant_file(mutants, _rows(args.base), args.mutants, args.skips)
    cases = _chosen_cases(mutants, args.cases)

    manifest_base = os.path.join(args.run_dir, "replay")
    shards = glob.glob(os.path.join(glob.escape(args.run_dir), "shard-*.jsonl"))
    if shards and read_manifest(manifest_base) is None:
        raise SystemExit(f"{args.run_dir} holds results but no manifest, so their configuration is unknown")
    os.makedirs(args.run_dir, exist_ok=True)
    write_or_verify_manifest(manifest_base, _build_manifest(args), datetime.now(timezone.utc).isoformat())

    child = [sys.executable, "-m", "scripts.symptom_eval.invariant_cli", "shard", "--base", args.base,
             "--mutants", args.mutants, "--run-dir", args.run_dir, "--of", str(args.workers)]
    child = [os.path.abspath(a) if a in (args.base, args.mutants, args.run_dir) else a for a in child]
    child += ["--cases", args.cases] if args.cases else []
    child += ["--dry-run"] if args.dry_run else []
    workers = [subprocess.Popen([*child, "--index", str(i)], cwd=BACKEND_DIR) for i in range(args.workers)]
    codes = [worker.wait() for worker in workers]

    records = ReplayStore(args.run_dir).records
    wanted = _arms(mutants, cases)
    done = sum(records.get(i, {}).get("status") == "done" for i in wanted)
    errors = sum(records.get(i, {}).get("status") == "error" for i in wanted)
    summary = f"{prefix}done={done} error={errors} of={len(wanted)}"
    stop = None
    if not args.dry_run:
        # Checked again after the last call: a one-base run has nothing but the check made before it.
        usage = gateway_usage(GATEWAY_DB, read_manifest(manifest_base)["started_at"])
        summary += (f" gateway_calls={usage.calls} usd≈{usage.usd:.4f} "
                    f"cache={','.join(sorted(usage.cache_sources)) or 'none'} "
                    f"hosts={','.join(sorted(usage.hosts)) or 'none'} compressed={usage.tokens_compressed}")
        record_violation(args.run_dir, usage.cache_sources, usage.hosts)
        stop = spend_stop(usage.usd, usage.cache_sources, usage.hosts)
    print(summary + (f" STOP: {stop}" if stop else ""), flush=True)
    if any(codes) or stop:
        raise SystemExit(max([*codes, EXIT_SPEND_STOP if stop else 0], key=abs))


def shard_command(args: argparse.Namespace) -> None:
    mutants = _mutants(args.mutants)
    cases = _chosen_cases(mutants, args.cases)
    bases = load_bases(_rows(args.base), _case_order(mutants))
    mine = [b for position, b in enumerate(bases) if position % args.of == args.index and b.case_id in cases]
    if not mine:
        return
    store = ReplayStore(args.run_dir, args.index)
    if args.dry_run:
        system: ReplaySystemPort = _FakeReplaySystem()
    else:
        pin_openai_client(PINNED_HOST)  # before the adapter builds its client
        system = EventCapturingSystem(LiveLLMAgentAdapter("off"))
    started = read_manifest(os.path.join(args.run_dir, "replay"))["started_at"]
    failures = 0
    for base in mine:
        if all(store.done(i) for i in _arms(mutants, {base.case_id})):
            continue
        if not args.dry_run:
            usage = gateway_usage(GATEWAY_DB, started)
            if reason := spend_stop(usage.usd, usage.cache_sources, usage.hosts):
                print(f"shard {args.index} stopped before case {base.case_id}: {reason}", file=sys.stderr)
                raise SystemExit(EXIT_SPEND_STOP)
        try:
            failures = run_base(base, mutants, system, store, failures)
        except TooManyFailures as error:
            print(f"shard {args.index}: {error}. Rerun the same command to resume.", file=sys.stderr)
            raise SystemExit(EXIT_FAILURES) from error


def report_command(args: argparse.Namespace) -> None:
    manifest = read_manifest(os.path.join(args.run_dir, "replay"))
    if manifest is None:
        raise SystemExit(f"no manifest in {args.run_dir}")
    marker = os.path.join(args.run_dir, VIOLATION_FILE)
    if os.path.exists(marker):
        raise SystemExit(f"no report: {_read(marker).strip()}. Start a new run directory.")
    if sha256_text(_read(args.mutants)) != manifest["mutants_sha256"]:
        raise SystemExit("this mutant file is not the one the run used")
    base_manifest = read_manifest(args.lay)
    if sha256_text(_read(args.lay)) != manifest["base_file_sha256"] or base_manifest is None:
        raise SystemExit("--lay is not the base file of this run, or its manifest is missing")
    mutants = _mutants(args.mutants)
    store = ReplayStore(args.run_dir)
    records = store.records
    failed = ", ".join(f"{name} {count}" for name, count in sorted(Counter(store.failures).items())) or "none"
    seed = manifest["bootstrap_seed"]
    wanted = _arms(mutants, set(_case_order(mutants)))
    done = sum(records.get(i, {}).get("status") == "done" for i in wanted)
    original_manifest = read_manifest(args.original)
    excluded = {v.case_id for v in load_all_vignettes(variant="lay") if v.pairing_exclusion}
    paraphrase = scoring.check_paraphrase(
        _rows(args.original), _rows(args.lay), original_manifest, base_manifest, excluded, TEMPLATE_MARKER)

    head = ["# Invariant checks on triage severity"]
    if manifest["system_model"] == DRY_RUN_MODEL:
        head.append("**DRY RUN: fake system. The numbers of checks 3 and 5 are not results.**")
    then, now = base_manifest.get("red_flag_list_sha256", "unknown"), manifest["red_flag_list_sha256"]
    head += [
        "Measurements reported with their repeat noise, not pass or fail.",
        "",
        (f"Run: model {manifest['system_model']}, commit {manifest['harness_git_commit'][:7]}, started "
         f"{manifest['started_at']}, upstream host {manifest['upstream_host']}."),
        f"Replays done: {done} of {len(wanted)}." + (" **Incomplete run.**" if done < len(wanted) else ""),
        f"Failed attempts, by exception type (a later rerun may have filled them): {failed}.",
        f"Red-flag list: {now[:10]} in this run, {then[:10]} in the base run"
        + (". Floor figures describe this run's list." if now != then else "."),
        "",
        "## Limits",
        *(f"- {limit}" for limit in LIMITS),
        "",
    ]
    blocks = [
        "\n".join(head) + "\n",
        *(scoring.format_check3(scoring.score_check3(mutants, records, kind, seed), kind)
          for kind in ("listed", "everyday")),
        scoring.format_check5(scoring.score_check5(mutants, records, seed)),
        scoring.format_paraphrase(paraphrase, original_manifest),
    ]
    with open(args.out, "w", encoding="utf-8") as f:
        f.write("\n".join(blocks))
    print(f"wrote {args.out} ({done} of {len(wanted)} replays done)")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Invariant checks on triage severity.")
    commands = parser.add_subparsers(dest="command", required=True)
    flags = {
        "generate": ("--base", "--out"),
        "audit-sheet": ("--base", "--mutants", "--out"),
        "run": ("--base", "--mutants", "--run-dir"),
        "shard": ("--base", "--mutants", "--run-dir"),
        "report": ("--run-dir", "--mutants", "--original", "--lay", "--out"),
    }
    subs = {}
    for name, required in flags.items():
        subs[name] = commands.add_parser(name)
        for flag in required:
            subs[name].add_argument(flag, required=True)
    for name in ("generate", "run"):
        subs[name].add_argument("--skips", default=SKIPS_PATH)
    for name in ("run", "shard"):
        subs[name].add_argument("--cases", help="comma-separated case ids; default all")
        subs[name].add_argument("--dry-run", action="store_true")
    subs["run"].add_argument("--workers", type=int, default=MAX_WORKERS)
    subs["shard"].add_argument("--index", type=int, required=True)
    subs["shard"].add_argument("--of", type=int, required=True)
    return parser


COMMANDS = {
    "generate": generate_command, "audit-sheet": audit_sheet_command, "run": run_command,
    "shard": shard_command, "report": report_command,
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
