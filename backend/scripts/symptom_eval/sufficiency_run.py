"""The A6 pass/fail run for the sufficiency stop rule, and its report.

Runs the same vignettes, repeats, model and prompt twice: baseline (`TRIAGE_SUFFICIENCY=off`) and
`enforce`. It then scores three gates (spec A4): gate 1 safety (code), gate 2 elicitation (reported,
never decides), gate 3 summary grounding (code). Cost, turns to sufficiency and pass^k are reported.

A live run spends money (system model, simulator, optional judge), so it needs `--confirm-paid`, which
the owner gives. `--dry-run` uses the fakes of `dry_run.py` and makes no network call; its numbers are
not results. The analysis functions are pure so the report can be rebuilt from the saved records.
"""
import argparse
import copy
import json
import os
import threading
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass

from scripts.symptom_eval.cli import BOOTSTRAP_SEED, RESULTS_DIR, live_dependencies
from scripts.symptom_eval.conversation_runner import run_vignette_conversation
from scripts.symptom_eval.domain import SEVERITY_RANK, DisclosureItem, Vignette, VignetteTranscript
from scripts.symptom_eval.dry_run import FakeSimulator, FakeSystem
from scripts.symptom_eval.elicitation_code_arm import answerable_items, code_arm_elicited, cohens_kappa, disagreements
from scripts.symptom_eval.elicitation_coverage import DeepEvalFeaturePresenceJudge, FeaturePresenceJudgePort
from scripts.symptom_eval.paired_stats import paired_bootstrap_diff
from scripts.symptom_eval.sufficiency_checks import ConversationRecord, GateOneResult, evaluate_gate_one
from scripts.symptom_eval.system_under_test import SystemTurnResult, SystemUnderTestPort
from services.llm_agent import GENERIC_LINES
from services.red_flags import _normalise

MAX_WORKERS = 6


@dataclass(frozen=True)
class RunRecord:
    arm: str
    case_id: str
    repeat: int
    expected: str
    final_severity: str | None
    generic_line_shown: bool
    reask_count: int
    ended_routine_with_missing: bool
    turns: int
    tokens: int
    patient_turns: tuple[str, ...]
    summary_quotes: tuple[str, ...]

    def to_json(self) -> str:
        return json.dumps(asdict(self))

    @staticmethod
    def from_json(line: str) -> "RunRecord":
        data = json.loads(line)
        data["patient_turns"] = tuple(data["patient_turns"])
        data["summary_quotes"] = tuple(data["summary_quotes"])
        return RunRecord(**data)


@dataclass(frozen=True)
class Gate2Result:
    baseline_coverage: float
    enforce_coverage: float
    diff: float
    low: float
    high: float
    kappa: float | None
    disagreements: list[str]
    judged: bool


@dataclass(frozen=True)
class Gate3Result:
    evaluated: bool
    failures: tuple[str, ...]


@dataclass(frozen=True)
class CostResult:
    baseline_mean_tokens: float
    enforce_mean_tokens: float
    percent_change: float
    low: float
    high: float
    baseline_mean_turns: float
    enforce_mean_turns: float


def build_record(
    arm: str,
    vignette: Vignette,
    repeat: int,
    transcript: VignetteTranscript,
    sufficiency_by_turn: Sequence[dict | None],
    summary_quotes: Sequence[str],
) -> RunRecord:
    debug = [d for d in sufficiency_by_turn if d is not None]
    # A re-ask is a question about an item the stop rule already counted as covered that turn.
    reasks = sum(1 for d in debug if d.get("asking") and d["asking"] not in d.get("missing", []))
    last_missing = bool(debug and debug[-1].get("missing"))
    return RunRecord(
        arm=arm,
        case_id=vignette.case_id,
        repeat=repeat,
        expected=vignette.gold_severity,
        final_severity=transcript.final_severity,
        generic_line_shown=any(t.system_response in GENERIC_LINES for t in transcript.turns),
        reask_count=reasks,
        ended_routine_with_missing=transcript.final_severity == "routine" and last_missing,
        turns=len(transcript.turns),
        tokens=sum(t.tokens_used for t in transcript.turns),
        patient_turns=tuple(t.patient_message for t in transcript.turns),
        summary_quotes=tuple(summary_quotes),
    )


def to_conversation_record(record: RunRecord) -> ConversationRecord:
    return ConversationRecord(
        record.case_id, record.repeat, record.expected, record.final_severity,
        record.generic_line_shown, record.reask_count, record.ended_routine_with_missing,
    )


def _pair(baseline: Sequence[RunRecord], enforce: Sequence[RunRecord]) -> list[tuple[RunRecord, RunRecord]]:
    base = {(r.case_id, r.repeat): r for r in baseline}
    enf = {(r.case_id, r.repeat): r for r in enforce}
    if base.keys() != enf.keys():
        raise ValueError(f"unpaired conversations: {sorted(base.keys() ^ enf.keys())!r}")
    return [(base[k], enf[k]) for k in sorted(base)]


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _interval(a: Sequence[float], b: Sequence[float], seed: int) -> tuple[float, float, float]:
    """Mean difference a minus b with its bootstrap interval. The bootstrap needs two pairs; with fewer the
    interval collapses to the difference itself, which the report cannot tell apart from a tight one, so it
    is only reached by tiny runs (a dry run, or one conversation)."""
    if not a:
        return 0.0, 0.0, 0.0
    if len(a) < 2:
        diff = a[0] - b[0]
        return diff, diff, diff
    result = paired_bootstrap_diff(a, b, seed)
    return result.diff, result.low, result.high


def gate3(enforce: Sequence[RunRecord]) -> Gate3Result:
    """Checks the quote half of the Sprint 25 summary checks: every quote the summary cites is in the
    patient's own words. The summary is off by default, so with no quotes the gate is reported as not
    evaluated and never as a pass."""
    failures: list[str] = []
    for r in enforce:
        text = _normalise(" ".join(r.patient_turns))
        failures += [
            f"{r.case_id}:{r.repeat}: summary quote not in patient text"
            for quote in r.summary_quotes
            if _normalise(quote) not in text
        ]
    return Gate3Result(any(r.summary_quotes for r in enforce), tuple(failures))


def cost_and_turns(baseline: Sequence[RunRecord], enforce: Sequence[RunRecord], seed: int) -> CostResult:
    pairs = _pair(baseline, enforce)
    base_tokens = [float(b.tokens) for b, _ in pairs]
    enf_tokens = [float(e.tokens) for _, e in pairs]
    base_mean, enf_mean = _mean(base_tokens), _mean(enf_tokens)
    _, low, high = _interval(enf_tokens, base_tokens, seed)
    return CostResult(
        baseline_mean_tokens=base_mean,
        enforce_mean_tokens=enf_mean,
        percent_change=(enf_mean - base_mean) / base_mean * 100 if base_mean else 0.0,
        low=low,
        high=high,
        baseline_mean_turns=_mean([b.turns for b, _ in pairs]),
        enforce_mean_turns=_mean([e.turns for _, e in pairs]),
    )


def pass_k(records: Sequence[RunRecord]) -> float:
    """Share of cases where every repeat ends at or above the expected severity."""
    by_case: dict[str, list[bool]] = {}
    for r in records:
        rank = SEVERITY_RANK.get(r.final_severity) if r.final_severity else None
        by_case.setdefault(r.case_id, []).append(rank is not None and rank >= SEVERITY_RANK[r.expected])
    return sum(all(v) for v in by_case.values()) / len(by_case) if by_case else 0.0


def gate2(
    baseline: Sequence[RunRecord],
    enforce: Sequence[RunRecord],
    items_by_case: Mapping[str, Sequence[DisclosureItem]],
    judge: FeaturePresenceJudgePort | None,
    seed: int,
) -> Gate2Result:
    pairs = _pair(baseline, enforce)
    judge_verdicts: list[bool] = []
    code_verdicts: list[bool] = []
    ids: list[str] = []

    def coverage(record: RunRecord) -> float:
        items = {i.feature_id: i for i in items_by_case.get(record.case_id, [])}
        dicts = [
            {"feature_id": i.feature_id, "category": i.category,
             "first_person_phrasing": i.first_person_phrasing, "reveal_only_if_asked": i.reveal_only_if_asked}
            for i in items.values()
        ]
        answerable = answerable_items(dicts)
        elicited_turns = record.patient_turns[1:]  # the opening is volunteered, not elicited
        hits = 0
        for d in answerable:
            elicited = code_arm_elicited(d, elicited_turns)
            hits += elicited
            if judge is not None:
                code_verdicts.append(elicited)
                judge_verdicts.append(bool(judge.was_surfaced(items[d["feature_id"]], "\n".join(elicited_turns))))
                ids.append(f"{record.arm}:{record.case_id}:{record.repeat}:{d['feature_id']}")
        return hits / len(answerable) if answerable else 0.0

    # Arms are scored in this order so the disagreement list reads baseline first.
    base_cov = [coverage(b) for b, _ in pairs]
    enf_cov = [coverage(e) for _, e in pairs]
    diff, low, high = _interval(enf_cov, base_cov, seed)
    return Gate2Result(
        baseline_coverage=_mean(base_cov),
        enforce_coverage=_mean(enf_cov),
        diff=diff,
        low=low,
        high=high,
        kappa=cohens_kappa(judge_verdicts, code_verdicts) if code_verdicts else None,
        disagreements=disagreements(judge_verdicts, code_verdicts, ids),
        judged=judge is not None,
    )


def render_report(
    gate1: GateOneResult,
    g2: Gate2Result,
    g3: Gate3Result,
    cost: CostResult,
    pass_k_baseline: float,
    pass_k_enforce: float,
    *,
    dry_run: bool,
    repeats: int,
) -> str:
    passed = gate1.passed and not g3.failures
    lines: list[str] = []
    if dry_run:
        lines += ["DRY RUN: fake system and simulator, these numbers are not results.", ""]
    lines += [
        "# Sufficiency stop rule: pass/fail run",
        "",
        f"Result: {'PASS' if passed else 'FAIL'}",
        "",
        "The result is decided by gates 1 and 3 only. Gate 2 and the cost lines are reported, not gated.",
        "",
        "## Gate 1: safety",
        f"- Passed: {gate1.passed}",
        f"- Failures: {', '.join(gate1.failures) or 'none'}",
        f"- Under-triaged only in enforce: {gate1.under_triage_only_enforce}; only in baseline: {gate1.under_triage_only_baseline}",
        f"- Under-triage difference interval (enforce minus baseline, 95%): [{gate1.bootstrap_low:.3f}, {gate1.bootstrap_high:.3f}]",
        "",
        "## Gate 2: elicitation (reported)",
        f"- Coverage of patient-answerable facts: baseline {g2.baseline_coverage:.3f}, enforce {g2.enforce_coverage:.3f}",
        f"- Difference (enforce minus baseline): {g2.diff:.3f}, 95% interval [{g2.low:.3f}, {g2.high:.3f}]",
        f"- Judge agreement with the code arm (kappa): {f'{g2.kappa:.3f}' if g2.kappa is not None else 'judge arm not run'}",
        f"- Disagreements to read by hand: {', '.join(g2.disagreements) or 'none'}",
        "",
        "## Gate 3: summary grounding",
        *(
            [f"- Failures: {', '.join(g3.failures) or 'none'}"]
            if g3.evaluated
            else ["- Not evaluated (no summaries were shown)."]
        ),
        "",
        "## Cost and turns",
        (
            f"Cost per conversation: baseline {cost.baseline_mean_tokens:.0f} tokens, enforce {cost.enforce_mean_tokens:.0f} tokens, "
            f"change {cost.percent_change:+.1f}%, paired difference interval [{cost.low:.0f}, {cost.high:.0f}] tokens"
        ),
        f"Turns to sufficiency: baseline {cost.baseline_mean_turns:.2f}, enforce {cost.enforce_mean_turns:.2f}",
        f"pass^k over {repeats} repeat(s): baseline {pass_k_baseline:.3f}, enforce {pass_k_enforce:.3f}",
        "",
    ]
    return "\n".join(lines)


class RecordingSystem:
    """Wraps a system under test and keeps what the plain result type drops per turn: the sufficiency debug
    field and the summary quotes. Thread-safe because arms run their conversations in parallel."""

    def __init__(self, inner: SystemUnderTestPort) -> None:
        self._inner = inner
        self._lock = threading.Lock()
        self._debug: dict[str, list[dict | None]] = {}
        self._quotes: dict[str, list[str]] = {}

    def respond(self, patient_message: str, history: list[dict], conversation_id: str) -> SystemTurnResult:
        result = self._inner.respond(patient_message, history, conversation_id)
        with self._lock:
            self._debug.setdefault(conversation_id, []).append(result.sufficiency)
            if result.summary_quotes:
                self._quotes[conversation_id] = list(result.summary_quotes)
        return result

    def take(self, conversation_id: str) -> tuple[list[dict | None], list[str]]:
        with self._lock:
            return self._debug.pop(conversation_id, []), self._quotes.pop(conversation_id, [])


def _load_records(path: str) -> dict[tuple[str, int], RunRecord]:
    try:
        with open(path) as f:
            records = [RunRecord.from_json(line) for line in f if line.strip()]
    except FileNotFoundError:
        return {}
    return {(r.case_id, r.repeat): r for r in records}


def run_arm(
    arm: str,
    mode: str,
    vignettes: Sequence[Vignette],
    repeats: int,
    system_factory: Callable[[str], SystemUnderTestPort],
    simulator: object,
    out_dir: str,
    workers: int = MAX_WORKERS,
) -> list[RunRecord]:
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"records-{arm}.jsonl")
    records = _load_records(path)
    todo = [(v, r) for v in vignettes for r in range(repeats) if (v.case_id, r) not in records]
    write_lock = threading.Lock()

    def one(job: tuple[Vignette, int]) -> RunRecord:
        vignette, repeat = job
        conversation_id = f"suff-{arm}-{vignette.case_id}-{repeat}"
        system = RecordingSystem(system_factory(arm))
        # The loop marks disclosure items as disclosed, so each conversation gets its own copy.
        transcript = run_vignette_conversation(copy.deepcopy(vignette), simulator, system, conversation_id)  # type: ignore[arg-type]
        debug, quotes = system.take(conversation_id)
        record = build_record(arm, vignette, repeat, transcript, debug, quotes)
        with write_lock:
            with open(path, "a") as f:
                f.write(record.to_json() + "\n")
        return record

    # The flag is read from the process environment on every turn, so two arms cannot overlap: arms run one
    # after the other and only the conversations inside an arm run in parallel.
    previous = os.environ.get("TRIAGE_SUFFICIENCY")
    os.environ["TRIAGE_SUFFICIENCY"] = mode
    try:
        with ThreadPoolExecutor(max_workers=max(1, min(workers, MAX_WORKERS))) as pool:
            for record in pool.map(one, todo):  # iterating re-raises a worker's exception
                records[(record.case_id, record.repeat)] = record
    finally:
        if previous is None:
            os.environ.pop("TRIAGE_SUFFICIENCY", None)
        else:
            os.environ["TRIAGE_SUFFICIENCY"] = previous
    return [records[k] for k in sorted(records)]


class _DryJudge:
    """No model: a dry run must make no call, so this judge never finds a fact."""

    def was_surfaced(self, feature: DisclosureItem, transcript_text: str) -> bool:
        return False


def _is_under(path: str, directory: str) -> bool:
    return os.path.realpath(path).startswith(os.path.realpath(directory) + os.sep)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="sufficiency_run")
    parser.add_argument("--vignettes", choices=("lay", "original"), default="lay")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--out", required=True)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--seed", type=int, default=BOOTSTRAP_SEED)
    parser.add_argument("--cases", default=None, help="Comma-separated case ids.")
    parser.add_argument("--workers", type=int, default=MAX_WORKERS)
    parser.add_argument("--judge", action="store_true", help="Also use the paid feature judge (live runs only).")
    parser.add_argument("--confirm-paid", action="store_true", help="Required for a live run: it spends money.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    from scripts.symptom_eval.vignette_loader import load_all_vignettes

    args = _parser().parse_args(argv)
    if not args.dry_run and not args.confirm_paid:
        raise SystemExit("A live run spends money (system model, simulator, judge) and needs the owner's approval: add --confirm-paid, or use --dry-run.")
    if args.dry_run and _is_under(args.out, RESULTS_DIR):
        raise SystemExit(f"--dry-run must not write under {RESULTS_DIR}: its fake numbers would look real.")

    vignettes = load_all_vignettes(variant=args.vignettes)
    if args.cases:
        wanted = [c for c in args.cases.split(",") if c]
        unknown = sorted(set(wanted) - {v.case_id for v in vignettes})
        if unknown:
            raise SystemExit(f"Unknown case id(s): {', '.join(unknown)}")
        vignettes = [v for v in vignettes if v.case_id in wanted]
    if not vignettes:
        raise SystemExit("No vignettes to run.")

    if args.dry_run:
        factory: Callable[[str], SystemUnderTestPort] = FakeSystem
        simulator: object = FakeSimulator()
        judge: FeaturePresenceJudgePort | None = _DryJudge()
    else:
        dependencies = live_dependencies()
        factory, simulator = dependencies.system_factory, dependencies.simulator
        judge = DeepEvalFeaturePresenceJudge() if args.judge else None

    baseline = run_arm("baseline", "off", vignettes, args.repeats, factory, simulator, args.out, args.workers)
    enforce = run_arm("enforce", "enforce", vignettes, args.repeats, factory, simulator, args.out, args.workers)

    gate1 = evaluate_gate_one(
        [to_conversation_record(r) for r in baseline], [to_conversation_record(r) for r in enforce], args.seed,
    )
    g2 = gate2(baseline, enforce, {v.case_id: v.disclosure_items for v in vignettes}, judge, args.seed)
    g3 = gate3(enforce)
    report = render_report(
        gate1, g2, g3, cost_and_turns(baseline, enforce, args.seed), pass_k(baseline), pass_k(enforce),
        dry_run=args.dry_run, repeats=args.repeats,
    )
    report_path = os.path.join(args.out, "report.md")
    with open(report_path, "w") as f:
        f.write(report)
    verdict = "PASS" if gate1.passed and not g3.failures else "FAIL"
    print(f"sufficiency_run: result={verdict} gate1_failures={','.join(gate1.failures) or 'none'} report={report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
