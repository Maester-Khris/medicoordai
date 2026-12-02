import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest

import config


def test_the_summary_is_off_when_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SITUATION_SUMMARY_ENABLED", raising=False)
    assert config.situation_summary_enabled() is False


@pytest.mark.parametrize("value,expected", [("true", True), ("1", True), ("TRUE", True), ("false", False), ("", False), ("yes", False)])
def test_the_summary_flag_values(monkeypatch: pytest.MonkeyPatch, value: str, expected: bool) -> None:
    monkeypatch.setenv("SITUATION_SUMMARY_ENABLED", value)
    assert config.situation_summary_enabled() is expected


def test_the_timeout_defaults_to_four_seconds(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SUMMARY_TIMEOUT_SECONDS", raising=False)
    assert config.summary_timeout_seconds() == 4.0


@pytest.mark.parametrize("value", ["abc", "0", "-3", ""])
def test_a_bad_timeout_falls_back_to_four_seconds(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("SUMMARY_TIMEOUT_SECONDS", value)
    assert config.summary_timeout_seconds() == 4.0


def test_a_valid_timeout_is_used(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SUMMARY_TIMEOUT_SECONDS", "2.5")
    assert config.summary_timeout_seconds() == 2.5
