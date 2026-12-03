import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest

import config


@pytest.mark.parametrize("value,expected", [("true", True), ("TRUE", True), ("1", True),
                                            ("false", False), ("", False), ("yes", False)])
def test_demo_mode_reads_env_each_call(monkeypatch: pytest.MonkeyPatch, value: str, expected: bool) -> None:
    monkeypatch.setenv("DEMO_MODE", value)
    assert config.demo_mode() is expected


def test_demo_mode_defaults_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DEMO_MODE", raising=False)
    assert config.demo_mode() is False


def test_starter_prompts_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEMO_STARTER_PROMPTS", '["one", "two"]')
    assert config.starter_prompts() == ["one", "two"]


@pytest.mark.parametrize("bad", ["not json", '{"a": 1}', "[]", '[1, 2]', '["ok", ""]'])
def test_starter_prompts_fall_back_on_bad_env(monkeypatch: pytest.MonkeyPatch, bad: str) -> None:
    monkeypatch.setenv("DEMO_STARTER_PROMPTS", bad)
    assert config.starter_prompts() == config.DEFAULT_STARTER_PROMPTS


def test_env_int_returns_the_default_when_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SOME_SETTING", raising=False)
    assert config.env_int("SOME_SETTING", 7) == 7


def test_env_int_reads_a_valid_value(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SOME_SETTING", " 42 ")
    assert config.env_int("SOME_SETTING", 7) == 42


@pytest.mark.parametrize("raw", ["abc", "1.5", "0", "-1", "999"])
def test_env_int_falls_back_on_a_malformed_or_out_of_range_value(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, raw: str
) -> None:
    monkeypatch.setenv("SOME_SETTING", raw)
    with caplog.at_level("WARNING"):
        assert config.env_int("SOME_SETTING", 7, minimum=1, maximum=100) == 7
    assert [rec.getMessage() for rec in caplog.records] == ["env_setting_invalid"]


def test_llm_timeout_defaults_to_thirty_seconds(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_TIMEOUT_SECONDS", raising=False)
    assert config.llm_timeout_seconds() == 30
    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "12")
    assert config.llm_timeout_seconds() == 12


def test_provider_chain_is_empty_when_unset_and_ordered_when_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_PROVIDER_CHAIN", raising=False)
    assert config.llm_provider_chain() == []
    monkeypatch.setenv("LLM_PROVIDER_CHAIN", " Groq, openai ,,anthropic ")
    assert config.llm_provider_chain() == ["groq", "openai", "anthropic"]


@pytest.mark.parametrize("raw, expected", [
    (None, True), ("on", True), ("true", True), ("1", True), ("anything", True),
    ("off", False), ("OFF", False), ("0", False), ("false", False), ("no", False), (" off ", False),
])
def test_load_aware_routing_is_on_unless_switched_off(monkeypatch: pytest.MonkeyPatch, raw, expected) -> None:
    import config

    if raw is None:
        monkeypatch.delenv("LOAD_AWARE_ROUTING", raising=False)
    else:
        monkeypatch.setenv("LOAD_AWARE_ROUTING", raw)
    assert config.load_aware_routing() is expected


def test_one_route_is_requested_up_front_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    import config

    monkeypatch.delenv("ROUTES_UP_FRONT", raising=False)
    assert config.routes_up_front() == 1
    monkeypatch.setenv("ROUTES_UP_FRONT", "3")
    assert config.routes_up_front() == 3
    monkeypatch.setenv("ROUTES_UP_FRONT", "9")
    assert config.routes_up_front() == 1


def test_stubbed_providers_lists_the_overrides_that_are_set(monkeypatch: pytest.MonkeyPatch) -> None:
    import config

    monkeypatch.delenv("GROQ_BASE_URL", raising=False)
    monkeypatch.delenv("GEOAPIFY_BASE_URL", raising=False)
    assert config.stubbed_providers() == []
    monkeypatch.setenv("GEOAPIFY_BASE_URL", "http://mock:9000")
    assert config.stubbed_providers() == ["geoapify"]
    monkeypatch.setenv("GROQ_BASE_URL", "http://mock:9000")
    assert config.stubbed_providers() == ["groq", "geoapify"]
    monkeypatch.setenv("GROQ_BASE_URL", "   ")
    assert config.stubbed_providers() == ["geoapify"]


def test_followup_style_defaults_to_legacy_and_honours_natural(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FOLLOWUP_STYLE", raising=False)
    assert config.followup_style() == "legacy"
    monkeypatch.setenv("FOLLOWUP_STYLE", "natural")
    assert config.followup_style() == "natural"


def test_followup_style_falls_back_to_legacy_on_a_bad_value(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FOLLOWUP_STYLE", "bogus")
    assert config.followup_style() == "legacy"


def test_slot_buttons_are_off_unless_switched_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SLOT_BUTTONS_ENABLED", raising=False)
    assert config.slot_buttons_enabled() is False
    monkeypatch.setenv("SLOT_BUTTONS_ENABLED", "true")
    assert config.slot_buttons_enabled() is True


def test_lookup_enabled_defaults_on_and_only_an_explicit_off_turns_it_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LOOKUP_ENABLED", raising=False)
    assert config.lookup_enabled() is True
    monkeypatch.setenv("LOOKUP_ENABLED", "")
    assert config.lookup_enabled() is True
    for off in ("false", "FALSE", "0", "no", "off"):
        monkeypatch.setenv("LOOKUP_ENABLED", off)
        assert config.lookup_enabled() is False
    monkeypatch.setenv("LOOKUP_ENABLED", "true")
    assert config.lookup_enabled() is True


def test_lookup_daily_cap_default_override_and_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LOOKUP_DAILY_CAP", raising=False)
    assert config.lookup_daily_cap() == 1000
    monkeypatch.setenv("LOOKUP_DAILY_CAP", "5")
    assert config.lookup_daily_cap() == 5
    monkeypatch.setenv("LOOKUP_DAILY_CAP", "abc")
    assert config.lookup_daily_cap() == 1000


@pytest.mark.parametrize("bad", ["abc", "1,2,3", "-80.2,43.4,-78.8", "a,b,c,d", "-78.8,43.4,-80.2,44.1"])
def test_lookup_bbox_falls_back_on_malformed_input(monkeypatch: pytest.MonkeyPatch, bad: str) -> None:
    monkeypatch.setenv("LOOKUP_BBOX", bad)
    assert config.lookup_bbox() == (-80.2, 43.4, -78.8, 44.1)


def test_lookup_bbox_reads_a_valid_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOOKUP_BBOX", "-80,43,-79,44")
    assert config.lookup_bbox() == (-80.0, 43.0, -79.0, 44.0)


def test_lookup_caller_salt_is_none_when_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LOOKUP_CALLER_SALT", raising=False)
    assert config.lookup_caller_salt() is None
    monkeypatch.setenv("LOOKUP_CALLER_SALT", " s3cret ")
    assert config.lookup_caller_salt() == "s3cret"


def test_triage_sufficiency_mode_defaults_off_and_rejects_typos(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TRIAGE_SUFFICIENCY", raising=False)
    assert config.triage_sufficiency_mode() == "off"
    for value in ("shadow", "enforce"):
        monkeypatch.setenv("TRIAGE_SUFFICIENCY", value)
        assert config.triage_sufficiency_mode() == value
    monkeypatch.setenv("TRIAGE_SUFFICIENCY", "enfroce")
    assert config.triage_sufficiency_mode() == "off"


def test_map_nav_mode_defaults_off_and_accepts_guard_modes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MAP_NAV_MODE", raising=False)
    assert config.map_nav_mode() == "off"
    monkeypatch.setenv("MAP_NAV_MODE", "shadow")
    assert config.map_nav_mode() == "shadow"
    monkeypatch.setenv("MAP_NAV_MODE", "enforce")
    assert config.map_nav_mode() == "enforce"
    monkeypatch.setenv("MAP_NAV_MODE", "bogus")
    assert config.map_nav_mode() == "off"


def test_chat_restore_mode_defaults_off_and_accepts_enforce(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CHAT_RESTORE_MODE", raising=False)
    assert config.chat_restore_mode() == "off"
    monkeypatch.setenv("CHAT_RESTORE_MODE", "enforce")
    assert config.chat_restore_mode() == "enforce"
    monkeypatch.setenv("CHAT_RESTORE_MODE", "off")
    assert config.chat_restore_mode() == "off"
    monkeypatch.setenv("CHAT_RESTORE_MODE", "shadow")
    assert config.chat_restore_mode() == "off"
    monkeypatch.setenv("CHAT_RESTORE_MODE", "bogus")
    assert config.chat_restore_mode() == "off"
