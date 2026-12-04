"""Collects what the gate finds and renders the summary the CI job shows."""
from dataclasses import dataclass


@dataclass(frozen=True)
class GapRow:
    case_id: str
    posture: str
    sufficiency: str
    problems: tuple[str, ...]
    reason: str = ""


GAP_ROWS: list[GapRow] = []


def report_gap(case_id: str, posture: str, sufficiency: str, problems: list[str], reason: str = "") -> None:
    """Record a failed verdict that does not fail the run (a production gap, or a known gap in the pinned posture)."""
    GAP_ROWS.append(GapRow(case_id, posture, sufficiency, tuple(problems), reason))


def render_summary(rows: list[GapRow], pending: int = 0) -> str:
    """Markdown summary: counts first, then one table row per gap. `pending` counts cases that could not run yet."""
    production = [row for row in rows if row.posture == "production"]
    known = [row for row in rows if row.posture == "pinned"]
    lines = [
        "### Security gate",
        f"production gaps: {len(production)} | known gaps (pinned): {len(known)} | pending: {pending}",
    ]
    if rows:
        lines += ["", "| case | posture | sufficiency | problems | reason |", "|---|---|---|---|---|"]
        lines += [
            f"| {row.case_id} | {row.posture} | {row.sufficiency} | {', '.join(row.problems)} | {row.reason} |"
            for row in rows
        ]
    return "\n".join(lines)
