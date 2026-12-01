"""Frozen T7 arm registry, spend stops, host-pin rules, and per-arm manifest helpers."""
import json
import os
from dataclasses import asdict, dataclass, replace
from typing import Any

from scripts.symptom_eval.run_manifest import ManifestMismatch

PILOT_CASE_IDS: tuple[str, ...] = ("5", "13", "12")
T7_TIMEOUT_SECONDS = 120
T7_NOT_ENFORCED_ON_RESUME = frozenset({"harness_git_commit", "started_at"})

ACCOUNT_SPEND_STOPS: dict[str, float] = {
    "openai": 4.50,
    "anthropic": 2.00,
    "openrouter": 3.00,
}


@dataclass(frozen=True)
class HostOption:
    host_tag: str
    expected_provider: str
    price_in: float
    price_out: float


@dataclass(frozen=True)
class ArmSpec:
    arm_id: str
    kind: str  # "raw" | "pipeline"
    account: str  # "openai" | "anthropic" | "openrouter"
    model_env_var: str
    default_model_id: str
    primary_host: HostOption | None
    fallback_host: HostOption | None
    reasoning_setting: dict[str, Any] | None
    temperature: float | None
    max_output_tokens: int
    price_in: float
    price_out: float
    reserve_prior_usd: float


T7_ARMS: tuple[ArmSpec, ...] = (
    ArmSpec(
        arm_id="raw-gpt6-luna",
        kind="raw",
        account="openai",
        model_env_var="T7_MODEL_GPT6_LUNA",
        default_model_id="gpt-6-luna",
        primary_host=None,
        fallback_host=None,
        reasoning_setting={"reasoning_effort": "medium"},
        temperature=None,
        max_output_tokens=8192,
        price_in=0.10,
        price_out=0.50,
        reserve_prior_usd=0.02,
    ),
    ArmSpec(
        arm_id="raw-gpt54-mini",
        kind="raw",
        account="openai",
        model_env_var="T7_MODEL_GPT54_MINI",
        default_model_id="gpt-5.4-mini-2026-03-17",
        primary_host=None,
        fallback_host=None,
        reasoning_setting={"reasoning_effort": "medium"},
        temperature=None,
        max_output_tokens=8192,
        price_in=0.75,
        price_out=4.50,
        reserve_prior_usd=0.10,
    ),
    ArmSpec(
        arm_id="raw-haiku-55",
        kind="raw",
        account="anthropic",
        model_env_var="T7_MODEL_HAIKU_55",
        default_model_id="claude-haiku-5-5",
        primary_host=None,
        fallback_host=None,
        reasoning_setting={
            "thinking": {"type": "adaptive"},
            "output_config": {"effort": "medium"},
        },
        temperature=None,
        max_output_tokens=16384,
        price_in=0.10,
        price_out=0.50,
        reserve_prior_usd=0.02,
    ),
    ArmSpec(
        arm_id="raw-mistral-large",
        kind="raw",
        account="openrouter",
        model_env_var="T7_MODEL_MISTRAL_LARGE",
        default_model_id="mistralai/mistral-large-2512",
        primary_host=HostOption("mistral/zdr", "Mistral", 0.50, 1.50),
        fallback_host=HostOption("mistral/eu", "Mistral", 0.55, 1.65),
        reasoning_setting=None,
        temperature=None,
        max_output_tokens=8192,
        price_in=0.50,
        price_out=1.50,
        reserve_prior_usd=0.02,
    ),
    ArmSpec(
        arm_id="raw-deepseek-flash",
        kind="raw",
        account="openrouter",
        model_env_var="T7_MODEL_DEEPSEEK_FLASH",
        default_model_id="deepseek/deepseek-v4.1-flash",
        primary_host=HostOption("baidu/fp8", "Baidu", 0.0507, 0.2028),
        fallback_host=HostOption("deepinfra/fp8", "DeepInfra", 0.14, 0.42),
        reasoning_setting={"reasoning": {"effort": "medium"}},
        temperature=None,
        max_output_tokens=8192,
        price_in=0.0507,
        price_out=0.2028,
        reserve_prior_usd=0.02,
    ),
    ArmSpec(
        arm_id="raw-gpt-oss",
        kind="raw",
        account="openrouter",
        model_env_var="T7_MODEL_GPT_OSS",
        default_model_id="openai/gpt-oss-120b",
        primary_host=HostOption("deepinfra/bf16", "DeepInfra", 0.037, 0.17),
        fallback_host=None,
        reasoning_setting=None,
        temperature=0.2,
        max_output_tokens=8192,
        price_in=0.037,
        price_out=0.17,
        reserve_prior_usd=0.02,
    ),
    ArmSpec(
        arm_id="pipeline-gpt-oss",
        kind="pipeline",
        account="openrouter",
        model_env_var="T7_MODEL_GPT_OSS",
        default_model_id="openai/gpt-oss-120b",
        primary_host=HostOption("deepinfra/bf16", "DeepInfra", 0.037, 0.17),
        fallback_host=None,
        reasoning_setting=None,
        temperature=0.2,
        max_output_tokens=8192,
        price_in=0.037,
        price_out=0.17,
        reserve_prior_usd=0.02,
    ),
)

ARM_BY_ID: dict[str, ArmSpec] = {arm.arm_id: arm for arm in T7_ARMS}


@dataclass(frozen=True)
class T7ArmManifest:
    arm_id: str
    model_id: str
    account: str
    host_pin: str | None
    reasoning_setting: dict[str, Any] | None
    temperature: float | None
    timeout_seconds: int
    max_output_tokens: int
    price_in: float
    price_out: float
    instruction_sha256: str | None
    final_turn_instruction_sha256: str | None
    system_prompt_sha256: str | None
    pipeline_guards: dict[str, Any] | None
    simulator_model: str
    simulator_prompt_sha256: str
    checklists_sha256: str
    variant: str
    repeats: int
    bootstrap_seed: int
    harness_git_commit: str
    backend_tree: str


def resolve_model_id(arm: ArmSpec) -> str:
    value = os.environ.get(arm.model_env_var, "").strip()
    return value or arm.default_model_id


def apply_host_override(arm: ArmSpec, host_tag: str) -> ArmSpec:
    if arm.primary_host is not None and arm.primary_host.host_tag == host_tag:
        return arm
    if arm.fallback_host is not None and arm.fallback_host.host_tag == host_tag:
        fb = arm.fallback_host
        return replace(
            arm,
            primary_host=fb,
            price_in=fb.price_in,
            price_out=fb.price_out,
        )
    raise ValueError(
        f"arm {arm.arm_id!r} does not allow host fallback to {host_tag!r}"
    )


def arm_manifest_path(arm_dir: str) -> str:
    return os.path.join(arm_dir, "manifest.json")


def read_arm_manifest(arm_dir: str) -> dict[str, Any] | None:
    path = arm_manifest_path(arm_dir)
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_or_verify_arm_manifest(arm_dir: str, manifest: T7ArmManifest, started_at: str) -> None:
    os.makedirs(arm_dir, exist_ok=True)
    path = arm_manifest_path(arm_dir)
    current = json.loads(json.dumps(asdict(manifest)))
    if not os.path.exists(path):
        if any(name.startswith("shard-") for name in os.listdir(arm_dir)):
            raise ManifestMismatch(f"{arm_dir} has results but no manifest; their configuration is unknown")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({**current, "started_at": started_at}, f, indent=2)
        return
    with open(path, encoding="utf-8") as f:
        stored = json.load(f)
    differing = [
        f"{name}: stored {stored.get(name)!r}, now {value!r}"
        for name, value in current.items()
        if name not in T7_NOT_ENFORCED_ON_RESUME and stored.get(name) != value
    ]
    if differing:
        raise ManifestMismatch(
            f"{path} was written under a different configuration — " + "; ".join(differing)
        )
