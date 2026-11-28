"""
Build the verified PDF page mapping (`ctas_element_pages.json`) for CTAS elements
from the official CTAS Participant Manual v2.5b PDF.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from services.ctas_elements import Element, all_elements  # noqa: E402

EXPECTED_PDF_SHA256 = "0812385d15865a8e83434dffc73d5c5e693e3977216ebee04510da0b39a254b5"
_MANUAL_SOURCE_PREFIX = "CTAS Participant Manual"
_MIN_PHRASE_LEN = 8
_MAX_PDF_PAGES = 79


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]", " ", text.lower())).strip()


def _search_phrase(element: Element) -> str:
    if element.kind == "complaint":
        return _normalize(element.complaint_name)
    raw = element.indicator or ""
    # Strip a leading CTAS level digit and space (e.g. "2 Moderate respiratory distress")
    # so the phrase matches the wording printed in the manual table cells.
    stripped = re.sub(r"^\d\s+", "", raw)
    return _normalize(stripped)


def _extract_pages(pdf_path: Path) -> dict[int, str]:
    pages: dict[int, str] = {}
    for page_num in range(1, _MAX_PDF_PAGES + 1):
        proc = subprocess.run(
            ["pdftotext", "-f", str(page_num), "-l", str(page_num), str(pdf_path), "-"],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            break
        pages[page_num] = _normalize(proc.stdout)
    return pages


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("Usage: python build_ctas_element_pages.py <pdf_path> <out_json>", file=sys.stderr)
        return 1

    pdf_path = Path(argv[1])
    out_json = Path(argv[2])

    digest = hashlib.sha256(pdf_path.read_bytes()).hexdigest()
    if digest != EXPECTED_PDF_SHA256:
        print(
            f"ERROR: PDF SHA-256 mismatch: expected {EXPECTED_PDF_SHA256}, got {digest}",
            file=sys.stderr,
        )
        return 2

    pdf_pages = _extract_pages(pdf_path)
    elements = all_elements()

    # The cited page numbers in symptom_triage_data.json are printed page numbers
    # (PDF page minus 4) and many point to generic modifier overview pages rather
    # than the page where the element appears, so we locate the first PDF page whose
    # normalised text contains the element's own wording instead of trusting the citation.
    mapped_pages: dict[str, dict[str, int]] = {}
    linkable_complaints = 0
    linked_indicators = 0
    total_indicators = 0

    for el in elements.values():
        if el.kind == "indicator":
            total_indicators += 1
        if not el.source.startswith(_MANUAL_SOURCE_PREFIX):
            continue
        if el.kind == "complaint":
            linkable_complaints += 1

        # A complaint is a grouping, not a criterion: its name appears on shared list pages
        # (75 complaints landed on two list pages), which would link to a page that is not about
        # it. Only indicators, the actual criteria, get a page; a complaint cites its text.
        if el.kind == "complaint":
            continue

        phrase = _search_phrase(el)
        if len(phrase) < _MIN_PHRASE_LEN:
            continue

        for page_num, page_text in pdf_pages.items():
            if phrase in page_text:
                mapped_pages[el.id] = {"pdf_page": page_num}
                linked_indicators += 1
                break

    payload = {
        "pages": mapped_pages,
        "source_file": pdf_path.name,
        "source_sha256": digest,
    }
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    print(f"Linkable complaints: {linkable_complaints}")
    print(f"Indicators with a page: {linked_indicators} / {total_indicators}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
