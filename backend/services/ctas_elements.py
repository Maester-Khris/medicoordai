"""
Closed set of CTAS complaint and indicator elements and their manual page lookups.

Element IDs are positional (`<nacrs_code>` for complaints and `<nacrs_code>.<n>`
for 1-based positions in `red_flags`) and frozen by snapshot tests because stored
patient summaries cite them by ID; reordering or editing `symptom_triage_data.json`
would silently re-point existing citations to different clinical criteria.
"""
from __future__ import annotations

import functools
import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from graph.static_provider import StaticLookupProvider

_RESOURCES_DIR = Path(__file__).resolve().parent.parent / "triage" / "resources"
_DATA_PATH = _RESOURCES_DIR / "symptom_triage_data.json"
_PAGES_PATH = _RESOURCES_DIR / "ctas_element_pages.json"

MANUAL_PDF_BASE_URL = (
    "https://ctas-phctas.ca/wp-content/uploads/2018/05/"
    "participant_manual_v2.5b_november_2013_0.pdf"
)
_CANDIDATE_CAP = 20


@dataclass(frozen=True)
class Element:
    id: str
    kind: Literal["complaint", "indicator"]
    complaint_id: str
    complaint_name: str
    indicator: str | None
    ctas_level: int | None
    source: str
    source_pages: str


@dataclass(frozen=True)
class ElementPage:
    url: str
    label: str


@functools.lru_cache(maxsize=1)
def all_elements() -> dict[str, Element]:
    raw = json.loads(_DATA_PATH.read_text(encoding="utf-8"))
    elements: dict[str, Element] = {}
    for entry in raw:
        code = str(entry["nacrs_code"])
        name = str(entry["name"])
        source = str(entry["source"])
        source_pages = str(entry["source_pages"])
        elements[code] = Element(
            id=code,
            kind="complaint",
            complaint_id=code,
            complaint_name=name,
            indicator=None,
            ctas_level=None,
            source=source,
            source_pages=source_pages,
        )
        for idx, rf in enumerate(entry.get("red_flags", []), start=1):
            el_id = f"{code}.{idx}"
            elements[el_id] = Element(
                id=el_id,
                kind="indicator",
                complaint_id=code,
                complaint_name=name,
                indicator=str(rf["indicator"]),
                ctas_level=int(rf["ctas_level"]),
                source=source,
                source_pages=source_pages,
            )
    return elements


@functools.lru_cache(maxsize=1)
def _get_provider() -> StaticLookupProvider:
    return StaticLookupProvider()


def candidates_for(user_texts: Sequence[str]) -> list[Element]:
    matched = _get_provider().match_complaint(user_texts)
    if matched is None:
        return []
    code = str(matched["nacrs_code"])
    elements = all_elements()
    result: list[Element] = [elements[code]]
    for idx in range(1, len(matched.get("red_flags", [])) + 1):
        if len(result) >= _CANDIDATE_CAP:
            break
        result.append(elements[f"{code}.{idx}"])
    return result


@functools.lru_cache(maxsize=1)
def _load_pages() -> dict[str, dict[str, int]]:
    if not _PAGES_PATH.exists():
        return {}
    raw = json.loads(_PAGES_PATH.read_text(encoding="utf-8"))
    pages = raw.get("pages", {})
    return pages if isinstance(pages, dict) else {}


def element_page(element_id: str) -> ElementPage | None:
    entry = _load_pages().get(element_id)
    if entry is None:
        return None
    n = int(entry["pdf_page"])
    return ElementPage(
        url=f"{MANUAL_PDF_BASE_URL}#page={n}",
        label=f"CTAS Participant Manual v2.5b, page {n} of the PDF",
    )
