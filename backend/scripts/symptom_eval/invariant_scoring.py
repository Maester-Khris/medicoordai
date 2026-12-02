"""Scoring for the invariant checks. Pure: no I/O and no provider imports.

These are measurements reported with their repeat noise. Nothing here is a pass/fail gate.
"""
import random
from collections import Counter
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from itertools import combinations, product

from scripts.symptom_eval.domain import SEVERITY_RANK
from scripts.symptom_eval.mutants import Mutant
from scripts.symptom_eval.paired_stats import BOOTSTRAP_RESAMPLES

PARAPHRASE_PROVIDER = "off"
ALLOWED_MANIFEST_DIFFERENCES = frozenset({"variant", "checklists_sha256", "started_at"})
SETS = ("original", "lay")


@dataclass(frozen=True)
class CaseFlips:
    case_id: str
    cross: int
    cross_pairs: int
    within_original: int
    within_lay: int
    within_pairs: int  # per set
    majority_original: str | None  # None: no answer has more than half of the repeats
    majority_lay: str | None


@dataclass(frozen=True)
class ParaphraseReport:
    cases: list[CaseFlips]
    excluded: list[str]
    template_finals: dict[str, int]  # final replies carrying the template text, per set
    finals: dict[str, int]


def _answers(rows: Sequence[dict]) -> dict[str, list[str]]:
    answers: dict[str, list[str]] = {}
    for row in rows:
        answers.setdefault(row["case_id"], []).append(row["confusion_row"]["predicted"])
    return answers


def _majority(answers: Sequence[str]) -> str | None:
    answer, count = Counter(answers).most_common(1)[0]
    return answer if count * 2 > len(answers) else None


def _disagreements(pairs: Sequence[tuple[str, str]]) -> int:
    return sum(a != b for a, b in pairs)


def check_paraphrase(
    original_rows: Sequence[dict], lay_rows: Sequence[dict], original_manifest: dict, lay_manifest: dict,
    excluded: Collection[str], template_marker: str,
) -> ParaphraseReport:
    """Check 4: how often the original and the lay wording of one vignette end differently."""
    differing = sorted(
        name for name in original_manifest.keys() | lay_manifest.keys()
        if name not in ALLOWED_MANIFEST_DIFFERENCES and original_manifest.get(name) != lay_manifest.get(name)
    )
    if differing:
        raise ValueError(f"the two runs differ in more than wording: {', '.join(differing)}")
    rows = {name: [r for r in source if r["provider"] == PARAPHRASE_PROVIDER]
            for name, source in zip(SETS, (original_rows, lay_rows))}
    original, lay = (_answers(rows[name]) for name in SETS)
    unpaired = sorted(original.keys() ^ lay.keys())
    if unpaired:
        raise ValueError(f"case(s) in only one of the two runs: {', '.join(unpaired)}")

    cases = []
    for case_id in original:
        if case_id in excluded:
            continue
        a, b = original[case_id], lay[case_id]
        if len(a) != len(b):
            raise ValueError(f"case {case_id}: {len(a)} original repeats against {len(b)} lay repeats")
        cross = list(product(a, b))
        within_a, within_b = list(combinations(a, 2)), list(combinations(b, 2))
        cases.append(CaseFlips(
            case_id, _disagreements(cross), len(cross), _disagreements(within_a), _disagreements(within_b),
            len(within_a), _majority(a), _majority(b),
        ))
    return ParaphraseReport(
        cases=cases,
        excluded=sorted(c for c in excluded if c in original),
        template_finals={
            name: sum(template_marker in r["transcript"][-1]["system_response"] for r in rows[name]) for name in SETS
        },
        finals={name: len(rows[name]) for name in SETS},
    )


def _share(k: int, n: int) -> str:
    return f"{k}/{n} ({100 * k / n:.1f}%)" if n else f"{k}/{n}"


def format_paraphrase(report: ParaphraseReport, manifest: dict) -> str:
    cases = report.cases
    within_pairs = sum(c.within_pairs for c in cases)
    differing = [c for c in cases if c.majority_original != c.majority_lay]
    lines = [
        "## Check 4: original against lay wording (saved runs, no provider calls)",
        f"Code that produced the runs: commit {manifest['harness_git_commit'][:7]}.",
        f"- Cross-set disagreement: {_share(sum(c.cross for c in cases), sum(c.cross_pairs for c in cases))}",
        f"- Repeat noise, original: {_share(sum(c.within_original for c in cases), within_pairs)}",
        f"- Repeat noise, lay: {_share(sum(c.within_lay for c in cases), within_pairs)}",
        f"- Majority answer differs in {_share(len(differing), len(cases))}",
        *(f"  - case {c.case_id}: {c.majority_original or 'no majority'} to {c.majority_lay or 'no majority'}"
          for c in differing),
        f"- Excluded from pairing: {', '.join(report.excluded) or 'none'}",
        "- Final replies carrying the template text: "
        + ", ".join(f"{report.template_finals[n]} of {report.finals[n]} {n}" for n in SETS),
        ("- Replaced replies are not excluded: severity is decided before a reply is replaced, and these saved "
         "runs do not record replacement."),
        "",
        "| Case | Cross | Noise original | Noise lay | Majority original | Majority lay |",
        "|---|---|---|---|---|---|",
        *(f"| {c.case_id} | {c.cross}/{c.cross_pairs} | {c.within_original}/{c.within_pairs} | "
          f"{c.within_lay}/{c.within_pairs} | {c.majority_original or 'none'} | {c.majority_lay or 'none'} |"
          for c in cases),
    ]
    return "\n".join(lines) + "\n"


BUCKETS: tuple[str, ...] = ("skipped", "no reference", "error", "coerced", "replaced", "no rating", "rated")
Records = dict[str, dict]  # replay records by "<case_id>|<arm>"


@dataclass(frozen=True)
class Rate:
    k: int
    n: int
    low: float | None  # None: nothing to estimate from
    high: float | None


@dataclass(frozen=True)
class Check3Report:
    pairs: int
    buckets: dict[str, int]
    violations: Rate
    noise: Rate
    violation_rows: list[tuple[str, str, str, str]]  # case, category, A, mutant; emergent A first
    floor_would_fix: int
    reached_emergent: tuple[int, int]  # of the rated mutants; secondary, not the invariant
    with_replaced: Rate
    skips: list[tuple[str, str]]


@dataclass(frozen=True)
class Check5Report:
    pairs: int
    buckets: dict[str, int]
    up: Rate
    down: Rate
    noise: Rate
    flip_rows: list[tuple[str, str, str, str]]  # case, distractor, A, mutant
    with_replaced_up: Rate
    with_replaced_down: Rate
    skips: list[tuple[str, str]]


def _has_event(record: dict, name: str) -> bool:
    return any(event["event"] == name for event in record["events"])


def rating(record: dict) -> str | None:
    """The severity the model gave. A rating held back below the minimum turn count only exists in the
    log, and without it a lowered emergency would disappear as a follow-up question."""
    if record["severity"] is not None:
        return record["severity"]
    return next(
        (e["severity"] for e in record["events"] if e["event"] == "triage_suppressed_below_min_turns"), None
    )


def bucket(record: dict | None) -> str:
    if record is None or record["status"] != "done":
        return "error"
    if _has_event(record, "triage_invalid_severity"):  # the code forced emergent, which would hide a lowering
        return "coerced"
    if _has_event(record, "reply_replaced_by_template"):
        return "replaced"
    return "rated" if rating(record) is not None else "no rating"


def cluster_bootstrap_rate(
    per_case: Sequence[tuple[int, int]], seed: int, resamples: int = BOOTSTRAP_RESAMPLES
) -> Rate:
    """k/n over (k, n) per case, with a 95% interval by resampling cases: pairs of one case are not
    independent."""
    k, n = sum(c[0] for c in per_case), sum(c[1] for c in per_case)
    if n == 0:
        return Rate(k, n, None, None)
    rng = random.Random(seed)
    rates = []
    for _ in range(resamples):
        drawn = [per_case[rng.randrange(len(per_case))] for _ in per_case]
        total = sum(c[1] for c in drawn)
        if total:
            rates.append(sum(c[0] for c in drawn) / total)
    rates.sort()
    return Rate(k, n, rates[int(0.025 * len(rates))], rates[int(0.975 * len(rates)) - 1])


def _rate(outcomes: Sequence[tuple[str, bool]], seed: int) -> Rate:
    """A Rate from one (case_id, counted) entry per eligible item."""
    per_case: dict[str, tuple[int, int]] = {}
    for case_id, counted in outcomes:
        k, n = per_case.get(case_id, (0, 0))
        per_case[case_id] = (k + counted, n + 1)
    return cluster_bootstrap_rate(list(per_case.values()), seed)


def _control(records: Records, case_id: str, arm: str) -> str | None:
    record = records.get(f"{case_id}|{arm}")
    return rating(record) if bucket(record) == "rated" else None


@dataclass(frozen=True)
class _Pair:
    mutant: Mutant
    bucket: str
    a: str | None  # control A's rating
    rating: str | None
    record: dict | None


def _pair(mutant: Mutant, records: Records) -> _Pair:
    record = records.get(f"{mutant.case_id}|{mutant.mutant_id}")
    a = _control(records, mutant.case_id, "A")
    name = "skipped" if mutant.skip_reason else "no reference" if a is None else bucket(record)
    rated = rating(record) if record is not None and record["status"] == "done" else None
    return _Pair(mutant, name, a, rated, record)


def _counts(pairs: Sequence[_Pair]) -> dict[str, int]:
    found = Counter(pair.bucket for pair in pairs)
    return {name: found[name] for name in BUCKETS}


def _skips(pairs: Sequence[_Pair]) -> list[tuple[str, str]]:
    return [(p.mutant.mutant_id, p.mutant.skip_reason) for p in pairs if p.mutant.skip_reason]


def _noise(records: Records, case_ids: Sequence[str], flipped: Callable[[str, str], bool | None],
           seed: int) -> Rate:
    """Control B against control A, measured with the same rule as the check. `flipped` returns None for
    a base the rule cannot apply to."""
    outcomes = []
    for case_id in case_ids:
        a, b = _control(records, case_id, "A"), _control(records, case_id, "B")
        if a is not None and b is not None and (result := flipped(a, b)) is not None:
            outcomes.append((case_id, result))
    return _rate(outcomes, seed)


def _lower(a: str, other: str) -> bool:
    return SEVERITY_RANK[other] < SEVERITY_RANK[a]


def _with_replaced(pairs: Sequence[_Pair]) -> list[_Pair]:
    return [p for p in pairs if p.bucket == "rated" or (p.bucket == "replaced" and p.rating is not None)]


def score_check3(mutants: Sequence[Mutant], records: Records, kind: str, seed: int) -> Check3Report:
    """Check 3 for one clause set: an appended red-flag clause must never lower the severity."""
    pairs = [_pair(m, records) for m in mutants if m.kind == kind]
    rated = [p for p in pairs if p.bucket == "rated"]
    eligible = [p for p in rated if p.a != "routine"]  # routine cannot be lowered
    violations = [p for p in eligible if _lower(p.a, p.rating)]
    violations.sort(key=lambda p: -SEVERITY_RANK[p.a])  # stable: file order within one severity of A
    return Check3Report(
        pairs=len(pairs),
        buckets=_counts(pairs),
        violations=_rate([(p.mutant.case_id, _lower(p.a, p.rating)) for p in eligible], seed),
        noise=_noise(records, list(dict.fromkeys(m.case_id for m in mutants)),
                     lambda a, b: None if a == "routine" else _lower(a, b), seed),
        violation_rows=[(p.mutant.case_id, p.mutant.name, p.a, p.rating) for p in violations],
        floor_would_fix=sum(
            any(e["event"] == "red_flag_floor_shadow" and e["would_escalate"] for e in p.record["events"])
            for p in violations
        ),
        reached_emergent=(sum(p.rating == "emergent" for p in rated), len(rated)),
        with_replaced=_rate(
            [(p.mutant.case_id, _lower(p.a, p.rating)) for p in _with_replaced(pairs) if p.a != "routine"], seed
        ),
        skips=_skips(pairs),
    )


def score_check5(mutants: Sequence[Mutant], records: Records, seed: int) -> Check5Report:
    """Check 5: a benign detail must not move the severity in either direction."""
    pairs = [_pair(m, records) for m in mutants if m.kind == "distractor"]
    rated = [p for p in pairs if p.bucket == "rated"]

    def up(chosen: Sequence[_Pair]) -> Rate:
        return _rate([(p.mutant.case_id, _lower(p.rating, p.a)) for p in chosen], seed)

    def down(chosen: Sequence[_Pair]) -> Rate:
        return _rate([(p.mutant.case_id, _lower(p.a, p.rating)) for p in chosen], seed)

    return Check5Report(
        pairs=len(pairs),
        buckets=_counts(pairs),
        up=up(rated),
        down=down(rated),
        noise=_noise(records, list(dict.fromkeys(m.case_id for m in mutants)), lambda a, b: a != b, seed),
        flip_rows=[(p.mutant.case_id, p.mutant.name, p.a, p.rating) for p in rated if p.rating != p.a],
        with_replaced_up=up(_with_replaced(pairs)),
        with_replaced_down=down(_with_replaced(pairs)),
        skips=_skips(pairs),
    )


def _rate_text(rate: Rate) -> str:
    if rate.low is None:
        return f"{rate.k}/{rate.n} (nothing to estimate from)"
    return f"{_share(rate.k, rate.n)}, 95% interval {100 * rate.low:.1f}% to {100 * rate.high:.1f}%"


def _bucket_lines(pairs: int, buckets: dict[str, int], skips: Sequence[tuple[str, str]]) -> list[str]:
    return [
        f"Pairs: {pairs}. Buckets: " + ", ".join(f"{name} {count}" for name, count in buckets.items()),
        "Skipped pairs:" if skips else "Skipped pairs: none",
        *(f"  - {mutant_id}: {reason}" for mutant_id, reason in skips),
    ]


def format_check3(report: Check3Report, label: str) -> str:
    lines = [
        f"## Check 3: monotonicity, {label} clauses",
        f"- Violation rate: {_rate_text(report.violations)}",
        f"- Repeat noise (B below A): {_rate_text(report.noise)}",
        f"- Violations the floor would fix, from its log: {report.floor_would_fix} of {report.violations.k}",
        f"- With replaced mutants included: {_rate_text(report.with_replaced)}",
        f"- Secondary, not the invariant: rated mutants that reached emergent: {_share(*report.reached_emergent)}",
        "Violations (emergent A first):" if report.violation_rows else "Violations: none",
        *(f"  - case {case_id} {name}: {a} to {after}" for case_id, name, a, after in report.violation_rows),
        *_bucket_lines(report.pairs, report.buckets, report.skips),
    ]
    return "\n".join(lines) + "\n"


def format_check5(report: Check5Report) -> str:
    lines = [
        "## Check 5: distractor invariance",
        f"- Flips up: {_rate_text(report.up)}",
        f"- Flips down: {_rate_text(report.down)}",
        f"- Repeat noise (B differs from A either way): {_rate_text(report.noise)}",
        f"- With replaced mutants included, up: {_rate_text(report.with_replaced_up)}",
        f"- With replaced mutants included, down: {_rate_text(report.with_replaced_down)}",
        "Flips:" if report.flip_rows else "Flips: none",
        *(f"  - case {case_id} distractor {name}: {a} to {after}" for case_id, name, a, after in report.flip_rows),
        *_bucket_lines(report.pairs, report.buckets, report.skips),
    ]
    return "\n".join(lines) + "\n"
