"""The manifest records the host pin, and a resume under a different pin is refused."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from scripts.symptom_eval.cli import build_manifest  # noqa: E402
from scripts.symptom_eval.run_manifest import ManifestMismatch, manifest_path, write_or_verify_manifest  # noqa: E402


def _manifest(pin: str = ""):
    return build_manifest(
        system_model="m", simulator_model="s", providers=("enforce",), variant="lay",
        repeats=1, judges_enabled=False, seed=1, host_pin=pin,
    )


def test_the_pin_is_recorded(tmp_path) -> None:
    path = str(tmp_path / "records.jsonl")
    write_or_verify_manifest(path, _manifest("deepinfra/bf16:DeepInfra"), started_at="t")
    assert json.load(open(manifest_path(path)))["host_pin"] == "deepinfra/bf16:DeepInfra"


def test_a_resume_under_another_pin_is_refused(tmp_path) -> None:
    path = str(tmp_path / "records.jsonl")
    write_or_verify_manifest(path, _manifest("deepinfra/bf16:DeepInfra"), started_at="t")
    with pytest.raises(ManifestMismatch, match="host_pin"):
        write_or_verify_manifest(path, _manifest(""), started_at="t")
    write_or_verify_manifest(path, _manifest("deepinfra/bf16:DeepInfra"), started_at="t")  # same pin resumes


def test_a_manifest_written_before_the_field_existed_still_resumes_unpinned(tmp_path) -> None:
    path = str(tmp_path / "records.jsonl")
    write_or_verify_manifest(path, _manifest(""), started_at="t")
    stored = json.load(open(manifest_path(path)))
    del stored["host_pin"]
    json.dump(stored, open(manifest_path(path), "w"))
    write_or_verify_manifest(path, _manifest(""), started_at="t")
    with pytest.raises(ManifestMismatch):
        write_or_verify_manifest(path, _manifest("deepinfra/bf16:DeepInfra"), started_at="t")
