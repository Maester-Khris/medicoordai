import pytest

from scripts.symptom_eval.run_manifest import ManifestMismatch
from scripts.symptom_eval.t7_arms import (
    ACCOUNT_SPEND_STOPS,
    ARM_BY_ID,
    PILOT_CASE_IDS,
    T7_ARMS,
    T7ArmManifest,
    apply_host_override,
    read_arm_manifest,
    resolve_model_id,
    write_or_verify_arm_manifest,
)


def test_registry_has_seven_approved_arms_and_spend_stops() -> None:
    assert len(T7_ARMS) == 7
    assert tuple(a.arm_id for a in T7_ARMS) == (
        "raw-gpt6-luna",
        "raw-gpt54-mini",
        "raw-haiku-55",
        "raw-mistral-large",
        "raw-deepseek-flash",
        "raw-gpt-oss",
        "pipeline-gpt-oss",
    )
    assert ACCOUNT_SPEND_STOPS == {"openai": 4.50, "anthropic": 2.00, "openrouter": 3.00}
    assert PILOT_CASE_IDS == ("5", "13", "12")
    for arm in T7_ARMS:
        assert arm.max_output_tokens == (16384 if arm.account == "anthropic" else 8192)


def test_resolve_model_id_reads_env_var(monkeypatch: pytest.MonkeyPatch) -> None:
    arm = ARM_BY_ID["raw-gpt6-luna"]
    monkeypatch.delenv(arm.model_env_var, raising=False)
    assert resolve_model_id(arm) == "gpt-6-luna"
    monkeypatch.setenv(arm.model_env_var, "gpt-6-luna-custom")
    assert resolve_model_id(arm) == "gpt-6-luna-custom"


def test_apply_host_override_allows_approved_fallbacks_and_rejects_gpt_oss() -> None:
    ds = apply_host_override(ARM_BY_ID["raw-deepseek-flash"], "deepinfra/fp8")
    assert ds.primary_host is not None
    assert ds.primary_host.host_tag == "deepinfra/fp8"
    assert ds.primary_host.expected_provider == "DeepInfra"
    assert ds.price_in == pytest.approx(0.14)
    assert ds.price_out == pytest.approx(0.42)

    ms = apply_host_override(ARM_BY_ID["raw-mistral-large"], "mistral/eu")
    assert ms.primary_host is not None
    assert ms.primary_host.host_tag == "mistral/eu"
    assert ms.price_in == pytest.approx(0.55)
    assert ms.price_out == pytest.approx(1.65)

    with pytest.raises(ValueError, match="fallback"):
        apply_host_override(ARM_BY_ID["raw-gpt-oss"], "other/host")
    with pytest.raises(ValueError, match="fallback"):
        apply_host_override(ARM_BY_ID["pipeline-gpt-oss"], "other/host")


def test_arm_manifest_write_and_mismatch_detection(tmp_path) -> None:
    arm_dir = str(tmp_path / "raw-gpt6-luna")
    manifest = T7ArmManifest(
        arm_id="raw-gpt6-luna",
        model_id="gpt-6-luna",
        account="openai",
        host_pin=None,
        reasoning_setting={"reasoning_effort": "medium"},
        temperature=None,
        timeout_seconds=120,
        max_output_tokens=8192,
        price_in=0.10,
        price_out=0.50,
        instruction_sha256="aaa",
        final_turn_instruction_sha256="bbb",
        system_prompt_sha256=None,
        pipeline_guards=None,
        simulator_model="claude-cli:claude-haiku-4-5",
        simulator_prompt_sha256="ccc",
        checklists_sha256="ddd",
        variant="lay",
        repeats=3,
        bootstrap_seed=20261107,
        harness_git_commit="abc1234",
        backend_tree="tree123",
    )
    write_or_verify_arm_manifest(arm_dir, manifest, "2026-11-30T12:00:00+00:00")
    stored = read_arm_manifest(arm_dir)
    assert stored is not None
    assert stored["started_at"] == "2026-11-30T12:00:00+00:00"

    # Same manifest verifies cleanly (even with different commit / started_at)
    same_new_commit = T7ArmManifest(**{**manifest.__dict__, "harness_git_commit": "def5678"})
    write_or_verify_arm_manifest(arm_dir, same_new_commit, "2026-11-30T13:00:00+00:00")

    # Different max_output_tokens raises ManifestMismatch
    changed = T7ArmManifest(**{**manifest.__dict__, "max_output_tokens": 16384})
    with pytest.raises(ManifestMismatch, match="max_output_tokens"):
        write_or_verify_arm_manifest(arm_dir, changed, "2026-11-30T13:00:00+00:00")
