"""Read-only audit: which key facts of a source vignette never reach the patient script."""
import argparse
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
RAW = HERE.parent.parent / "triage" / "resources" / "eval_vignettes_ontario_ctas.json"
VARIANT_DIRS = {"original": HERE / "checklists", "lay": HERE / "checklists_lay"}
WORDS = (
    "collision", "collided", "crash", "accident", "mvc", "fall", "fell", "ditch", "air bag", "airbag",
    "seatbelt", "head-on", "rollover", "ejected", "unresponsive", "unconscious", "seizure", "bleeding",
    "chest pain", "shortness of breath",
)


def extract_key_facts(scenario: str) -> list[str]:
    text = scenario.lower()
    numbers = re.findall(r"\d+(?:\.\d+)?", text)
    return [w for w in WORDS if w in text] + list(dict.fromkeys(numbers))


def _patient_text(script: dict) -> str:
    parts = [script.get("opening_message") or "", script.get("update_message") or ""]
    parts += [i.get("first_person_phrasing") or "" for i in script.get("disclosure_items", [])]
    return " ".join(parts).lower()


def audit_case(raw: dict, script: dict) -> dict:
    facts = extract_key_facts(raw["scenario"])
    text = _patient_text(script)
    missing = [f for f in facts if f not in text]
    missing_words = [f for f in missing if not f[0].isdigit()]
    missing_nums = [f for f in missing if f[0].isdigit()]
    n_nums = sum(1 for f in facts if f[0].isdigit())
    flagged = bool(missing_words) or (n_nums > 0 and len(missing_nums) * 2 > n_nums)
    return {"case_id": raw["case_id"], "key_facts": facts, "missing": missing, "flagged": flagged}


def audit_all() -> list[dict]:
    out = []
    for raw in json.loads(RAW.read_text()):
        for variant, d in VARIANT_DIRS.items():
            path = d / f"{raw['case_id']}.json"
            if path.exists():
                r = audit_case(raw, json.loads(path.read_text()))
                out.append({**r, "variant": variant, "gold_ctas": raw["questions"][0]["ctas_level"]})
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--format", choices=("md", "json"), default="md")
    rows = audit_all()
    if ap.parse_args().format == "json":
        print(json.dumps(rows, indent=2))
        return
    flagged = [r for r in rows if r["flagged"]]
    print("| case | variant | gold CTAS | missing |\n|---|---|---|---|")
    for r in flagged:
        print(f"| {r['case_id']} | {r['variant']} | {r['gold_ctas']} | {', '.join(r['missing'])} |")
    print(f"\nflagged {len(flagged)} of {len(rows)} case/variant pairs")


if __name__ == "__main__":
    main()
