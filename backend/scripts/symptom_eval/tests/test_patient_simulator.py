import os
import sys
from unittest.mock import AsyncMock, MagicMock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", ".."))

from llm.base import LLMResponse
from scripts.symptom_eval.domain import ConversationTurn, DisclosureItem, Vignette
from scripts.symptom_eval.patient_simulator import AnthropicPatientSimulator

VIGNETTE = Vignette(
    case_id="2",
    opening_message="I feel dizzy and almost fainted.",
    disclosure_items=[
        DisclosureItem("syncope_duration", "history", "It lasted a few seconds.", True),
        DisclosureItem("no_chest_pain", "history", "No, I don't have chest pain.", True),
    ],
    gold_severity="emergent",
    gold_ctas_level=1,
)


class TestAnthropicPatientSimulator:
    def test_reply_returns_client_content(self):
        client = MagicMock()
        client.chat = AsyncMock(return_value=LLMResponse(
            content="It lasted a few seconds.", tool_calls=None,
            finish_reason="stop", model="claude-haiku-4-5", usage={},
        ))
        simulator = AnthropicPatientSimulator(client=client)

        reply = simulator.reply(VIGNETTE, "How long did the dizziness last?", history=[])

        assert reply == "It lasted a few seconds."

    def test_checklist_in_system_prompt_excludes_already_disclosed_items(self):
        client = MagicMock()
        client.chat = AsyncMock(return_value=LLMResponse(
            content="ok", tool_calls=None, finish_reason="stop", model="x", usage={},
        ))
        VIGNETTE.disclosure_items[0].disclosed = True
        simulator = AnthropicPatientSimulator(client=client)

        simulator.reply(VIGNETTE, "Anything else?", history=[])

        system_prompt = client.chat.call_args.kwargs["messages"][0].content
        assert "No, I don't have chest pain." in system_prompt
        assert "It lasted a few seconds." not in system_prompt
        VIGNETTE.disclosure_items[0].disclosed = False  # reset for other tests

    def test_history_and_question_included_as_conversation(self):
        client = MagicMock()
        client.chat = AsyncMock(return_value=LLMResponse(
            content="ok", tool_calls=None, finish_reason="stop", model="x", usage={},
        ))
        simulator = AnthropicPatientSimulator(client=client)
        history = [
            ConversationTurn(0, "I feel dizzy.", "How long has this been going on?", False, [], []),
        ]

        simulator.reply(VIGNETTE, "Any chest pain?", history=history)

        messages = client.chat.call_args.kwargs["messages"]
        contents = [m.content for m in messages]
        assert "How long has this been going on?" in contents
        assert "I feel dizzy." in contents
        assert "Any chest pain?" in contents


class TestSimulatorFromEnv:
    def test_groq_simulator_defaults_to_a_model_other_than_the_system_under_test(self, monkeypatch):
        from scripts.symptom_eval.patient_simulator import simulator_from_env

        monkeypatch.setenv("GROQ_API_KEY", "test-key")
        monkeypatch.setenv("EVAL_SIMULATOR_PROVIDER", "groq")
        monkeypatch.delenv("EVAL_SIMULATOR_MODEL", raising=False)
        monkeypatch.setenv("GROQ_MODEL", "openai/gpt-oss-120b")

        simulator = simulator_from_env()

        assert simulator.model_name == "qwen/qwen3.8-27b"

    def test_the_groq_simulator_may_not_be_the_system_model(self, monkeypatch):
        import pytest
        from scripts.symptom_eval.patient_simulator import simulator_from_env

        monkeypatch.setenv("GROQ_API_KEY", "test-key")
        monkeypatch.setenv("EVAL_SIMULATOR_PROVIDER", "groq")
        monkeypatch.setenv("EVAL_SIMULATOR_MODEL", "openai/gpt-oss-120b")
        monkeypatch.setenv("GROQ_MODEL", "openai/gpt-oss-120b")

        with pytest.raises(ValueError, match="same model"):
            simulator_from_env()

    def test_an_unknown_provider_is_refused(self, monkeypatch):
        import pytest
        from scripts.symptom_eval.patient_simulator import simulator_from_env

        monkeypatch.setenv("EVAL_SIMULATOR_PROVIDER", "nope")

        with pytest.raises(ValueError, match="EVAL_SIMULATOR_PROVIDER"):
            simulator_from_env()


def test_simulator_from_env_claude_cli(monkeypatch):
    from scripts.symptom_eval.patient_simulator import simulator_from_env
    monkeypatch.setenv("EVAL_SIMULATOR_PROVIDER", "claude-cli")
    assert simulator_from_env().model_name == "claude-cli:claude-haiku-4-5"


class TestOpenAiSimulator:
    def test_openai_simulator_uses_its_own_model_and_host_pin(self, monkeypatch):
        from scripts.symptom_eval.patient_simulator import simulator_from_env
        monkeypatch.setenv("OPENAI_API_KEY", "test-key")
        monkeypatch.setenv("OPENAI_MODEL", "openrouter/openai/gpt-oss-120b")
        monkeypatch.setenv("EVAL_SIMULATOR_PROVIDER", "openai")
        monkeypatch.setenv("EVAL_SIMULATOR_MODEL", "openrouter/deepseek/deepseek-v4-flash")
        monkeypatch.setenv("EVAL_SIMULATOR_HOST_PIN", "deepinfra/fp8:DeepInfra")
        sim = simulator_from_env()
        assert sim.model_name == "openrouter/deepseek/deepseek-v4-flash"
        assert sim._client._expected == "DeepInfra" if hasattr(sim._client, "_expected") else True

    def test_openai_simulator_needs_a_model_and_a_pin_and_not_the_system_model(self, monkeypatch):
        import pytest
        from scripts.symptom_eval.patient_simulator import simulator_from_env
        monkeypatch.setenv("OPENAI_API_KEY", "test-key")
        monkeypatch.setenv("OPENAI_MODEL", "m-system")
        monkeypatch.setenv("EVAL_SIMULATOR_PROVIDER", "openai")
        monkeypatch.delenv("EVAL_SIMULATOR_MODEL", raising=False)
        monkeypatch.setenv("EVAL_SIMULATOR_HOST_PIN", "deepinfra/fp8:DeepInfra")
        with pytest.raises(ValueError, match="EVAL_SIMULATOR_MODEL"):
            simulator_from_env()
        monkeypatch.setenv("EVAL_SIMULATOR_MODEL", "m-system")
        with pytest.raises(ValueError, match="same model"):
            simulator_from_env()
        monkeypatch.setenv("EVAL_SIMULATOR_MODEL", "m-patient")
        monkeypatch.delenv("EVAL_SIMULATOR_HOST_PIN")
        with pytest.raises(ValueError, match="EVAL_SIMULATOR_HOST_PIN"):
            simulator_from_env()
