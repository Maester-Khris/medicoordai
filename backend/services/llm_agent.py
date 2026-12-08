import json
import logging
import os
import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from config import (
    emergency_mismatch_mode,
    followup_style,
    groundedness_guard_mode,
    llm_breaker_cooldown_seconds,
    llm_breaker_failures,
    llm_conversation_token_cap,
    llm_provider_chain,
    llm_retry_attempts,
    red_flag_floor_mode,
    situation_summary_enabled,
    slot_buttons_enabled,
    summary_timeout_seconds,
    triage_sufficiency_mode,
)
from graph.base import GraphContextProvider
from graph.factory import get_graph_provider
from llm.base import BaseLLMClient, LLMMessage, LLMResponse
from llm.fact_store import FactStore
from llm.spend import SpendStore, conversation_cap_reached
from llm.tools import ALL_TOOLS, ASK_SLOT, REPORT_FACTS, TRIAGE_RESPONSE
from services.slots import (
    build_question,
    classify_question,
    has_single_question,
    is_single_clause_question,
    tool_question,
)

VALID_SEVERITIES = frozenset(TRIAGE_RESPONSE.parameters["severity"]["enum"])  # routine | moderate | urgent | emergent
from starlette.concurrency import run_in_threadpool

from llm.prompts import (
    PROBE_WORDING_INSTRUCTION,
    build_graph_context_block,
    build_medical_context_block,
    build_system_prompt,
)
from metrics import LLM_CAP_REACHED
from services import facility_load
from services.proximity import find_nearest_facilities
from services.recommendation import rank_facilities
from services.red_flags import RedFlag, find_red_flags
from services.situation_summary import build_summary
from services.triage_eval import (
    check_emergency_mismatch,
    check_facility_groundedness,
    reply_problem,
)
from services.triage_state import (
    PROBE_ID,
    SAFE_FAILURE_LINE,
    is_grouped_question,
    Decision,
    KnownFacts,
    RequiredItem,
    apply_cap_floor,
    auto_decline_probe,
    auto_decline_screen,
    decide,
    merge_reported,
    missing_items,
    required_items,
    state_line,
    stop_gate,
    unconfirmed_items,
    unconfirmed_note,
    verify_facts,
)

logger = logging.getLogger(__name__)


KNOWN_PROVIDERS = ("groq", "openai", "anthropic")


def _build_provider_client(provider: str, max_retries: int | None) -> BaseLLMClient:
    """One provider client. Imports are deferred so unused provider packages don't cause ImportError."""
    if provider == "anthropic":
        from llm.anthropic_client import AnthropicClient
        return AnthropicClient(max_retries=max_retries)
    if provider == "openai":
        from llm.openai_client import OpenAIClient
        return OpenAIClient(max_retries=max_retries)
    from llm.groq_client import GroqClient
    return GroqClient(max_retries=max_retries)


def build_guarded_client(provider: str, *, breaker: bool) -> BaseLLMClient:
    """One provider behind the whole guard stack, outermost first:
    Instrumented -> CircuitBreaker (optional) -> Retrying -> the provider client.

    The SDK's own retries are off (max_retries=0) so llm.retry is the only retry policy: a 400 is
    never retried and the eval sees the same behaviour as production. The breaker sits outside the
    retries, so one exhausted retry sequence counts as one failure and an open breaker skips them.
    The eval builds its client here too (breaker=False, see scripts/symptom_eval/system_under_test.py).
    """
    from llm.breaker import CircuitBreakerLLMClient
    from llm.instrumented import InstrumentedLLMClient
    from llm.retry import RetryingLLMClient, shared_retry_budget

    client: BaseLLMClient = RetryingLLMClient(
        _build_provider_client(provider, 0), provider=provider, attempts=llm_retry_attempts(),
        budget=shared_retry_budget(),
    )
    if breaker:
        client = CircuitBreakerLLMClient(
            client, provider=provider, failure_threshold=llm_breaker_failures(),
            cooldown_seconds=llm_breaker_cooldown_seconds(),
        )
    return InstrumentedLLMClient(client, provider)


def get_llm_client() -> BaseLLMClient:
    """
    Factory. Every provider comes back behind build_guarded_client (retry, breaker, metrics).

    LLM_PROVIDER_CHAIN unset: one client chosen by LLM_PROVIDER (groq by default).
    LLM_PROVIDER_CHAIN="groq,openai,anthropic": those providers in that order behind
    FallbackLLMClient. A name that is unknown, or whose key is missing, is skipped with a warning.
    """
    chain = llm_provider_chain()
    if not chain:
        provider = os.environ.get("LLM_PROVIDER", "groq").lower()
        if provider not in KNOWN_PROVIDERS:
            provider = "groq"
        return build_guarded_client(provider, breaker=True)

    from llm.fallback import FallbackLLMClient

    clients: list[BaseLLMClient] = []
    for provider in chain:
        if provider not in KNOWN_PROVIDERS:
            logger.warning("llm_provider_skipped", extra={"provider": provider, "reason": "unknown provider"})
            continue
        try:
            clients.append(build_guarded_client(provider, breaker=True))
        except RuntimeError as exc:  # a missing key or model
            logger.warning("llm_provider_skipped", extra={"provider": provider, "reason": str(exc)})
    if not clients:
        raise RuntimeError("LLM_PROVIDER_CHAIN names no usable provider")
    return FallbackLLMClient(clients)


CLASSIFY_TEMPERATURE = 0.2
RESPONSE_TEMPERATURE = 0.3
SUMMARY_TOKEN_RESERVE = 2000  # the room the extract call needs


def triage_max_followups() -> int:
    """Follow-ups before a forced classification. Enforced sufficiency defaults to 5 (the grouped screen
    takes one turn, complaint questions the rest); an explicit setting wins in every mode."""
    default = "5" if triage_sufficiency_mode() == "enforce" else "4"
    return int(os.environ.get("TRIAGE_MAX_FOLLOWUPS", default))


def triage_min_turns() -> int:
    return int(os.environ.get("TRIAGE_MIN_TURNS", "3"))


def triage_context_window() -> int:
    return int(os.environ.get("TRIAGE_CONTEXT_WINDOW", "10"))


# Fixed wording, not model output: the eval must be reproducible, so the run manifest records the
# hash of these strings. Edit them freely, but a changed hash starts a new eval configuration.
SAFETY_LINE = "If this is an emergency, call 911. For other health help, call 211."
CAPPED_NOTE = (
    "I'm wrapping up here to keep this conversation short, so this is based on what you've shared "
    "so far. If your symptoms change or get worse, call 911."
)
REPLACED_NOTE = (
    "This is based on what you've shared so far. If your symptoms change or get worse, call 911."
)
CAPPED_NO_RESULT = f"I couldn't finish assessing this. {SAFETY_LINE}"
EMERGENT_OPENER = "Please call 911 now."
# The generic follow-ups of the fixed-turn path. Named so the sufficiency eval can count how often a patient sees one.
GENERIC_MORE_INFO = "Could you tell me more about your symptoms?"
GENERIC_UNEXPECTED_TOOL = "I need a bit more information. Can you describe your symptoms?"
GENERIC_LINES = (GENERIC_MORE_INFO, GENERIC_UNEXPECTED_TOOL)
# Sent as the last message of the hard-forced retry under enforce. That call offers triage_response
# only, and the enforce prompt tells the model to call report_facts: without this note Groq returned
# HTTP 400 on 3 of 5 spiked retries when the model called report_facts anyway.
HARD_FORCE_NOTE = (
    "(System note: classify now by calling triage_response only. Do not call report_facts or any other tool.)"
)


def capped_reply(severity: str, facility: dict | None, capped: bool = True) -> str:
    """The patient-facing text once a conversation has spent its token allowance, and the same
    template when a guard replaces a reply (capped=False drops the "wrapping up" note, which would
    be false there).

    No model call: the cap exists to stop spend, so the grounded reply that normally costs a
    second call is a template. Everything it says comes from the classification and the facility
    the backend already chose.
    """
    if facility:
        where = (
            f"The nearest appropriate facility is {facility['name']} at {facility['address']}, "
            f"about {facility['distanceKm']} km away."
        )
    elif severity == "emergent":
        where = ""  # the opener already says 911; no second number for the patient to choose
    else:
        where = "I can't point to a facility from here, so please call 211 or search online for nearby care."
    urgency = f" {EMERGENT_OPENER}" if severity == "emergent" else ""
    note = CAPPED_NOTE if capped else REPLACED_NOTE
    return " ".join(part for part in (f"Based on what you've told me, this looks {severity}.{urgency}", where, note) if part)


# Neither number counts inside a longer number or a decimal ("3911 Finch", "1.911 km"). Letters may follow
# 211: "211ontario.ca" is the real 211 web address, so it must not slip in ahead of 911.
_NUMBER_911 = re.compile(r"(?<!\w)(?<!\d[.,])911(?!\w|[.,]\d)")
_NUMBER_211 = re.compile(r"(?<!\d)(?<!\d[.,])211(?!\d|[.,]\d)")


def ensure_911_first(text: str, severity: str) -> str:
    """The rule for an emergent reply: it says 911 as a whole number (an address such as
    "3911 Finch" must not count as telling the patient to call 911), and 911 comes before
    any 211. A reply that already follows the rule is returned as it is; otherwise the
    fixed opener goes in front. Other severities are never touched."""
    if severity != "emergent":
        return text
    m911 = _NUMBER_911.search(text)
    m211 = _NUMBER_211.search(text)
    if m911 and (not m211 or m911.start() < m211.start()):
        return text
    return f"{EMERGENT_OPENER} {text}"


def facility_fact(facility: dict | None, severity: str) -> str:
    """The sentence that tells the model which facility to name (or that there is none)."""
    if facility:
        return (
            f"The nearest appropriate facility is: {facility['name']} "
            f"at {facility['address']}, approximately {facility['distanceKm']} km away. "
            f"Use this exact facility name in your response — do not modify or replace it."
        )
    if severity == "emergent":
        return (
            "No location data is available. Do not mention any specific facility. "
            "Tell the patient to call 911 now. Do not suggest any other phone number."
        )
    return (
        "No location data is available. Do not mention any specific facility. "
        "Advise the patient to call 211 or search online for nearby care."
    )


def escalate(severity: str, flagged: bool) -> str:
    """The floor's whole rule: a red flag can only raise a severity to emergent, never lower one."""
    return "emergent" if flagged else severity


def capped_reply_fingerprint() -> str:
    """Every fixed string and template a capped turn can show, rendered. The eval manifest hashes it,
    so changing any wording starts a new configuration instead of silently mixing two."""
    sample_facility = {"name": "Sample Hospital", "address": "1 Sample St", "distanceKm": 1.0}
    # The line exists only under enforce, so the hash of every other configuration stays what it was.
    extra = (
        [SAFE_FAILURE_LINE, decide(required_items(None), 0, 5, False).next_item.question,
         decide(required_items(None)[8:], 0, 5, False).next_item.question, unconfirmed_note(required_items(None)[:3])]
        if triage_sufficiency_mode() == "enforce" else []
    )
    return "\n".join([
        *extra, SAFETY_LINE, CAPPED_NOTE, REPLACED_NOTE, CAPPED_NO_RESULT, EMERGENT_OPENER,
        facility_fact(None, "emergent"), facility_fact(None, "moderate"), facility_fact(sample_facility, "urgent"),
        capped_reply("urgent", sample_facility), capped_reply("emergent", None), capped_reply("emergent", sample_facility),
        capped_reply("urgent", sample_facility, capped=False), capped_reply("emergent", None, capped=False),
    ])


@dataclass
class _TurnContext:
    """What one turn needs to know about its conversation's spend, and what it has spent so far.

    One instance per turn, never shared: `tokens_used` is added to by every model call of the turn.
    """

    conversation_id: str | None
    capped: bool
    tokens_used: int = field(default=0)
    spent_before: int = 0
    user_texts: list[str] = field(default_factory=list)  # every message the patient has sent, current last
    report_args: dict | None = None
    screen_asked: bool = False  # the last assistant message was the grouped screen, so a reply to it just arrived
    probe_asked: bool = False  # the screen went out, then the probe: the reply just arrived is its answer
    prior_facts: list[dict] = field(default_factory=list)
    state_message: LLMMessage | None = None  # the one checklist-state message of this turn, re-sent with every call
    stop_accepted: bool = False  # the model proposed a stop and the gate accepted it
    trace: list[str] = field(default_factory=list)  # what happened this turn, in order (ids and words only)


def _parse_report_args(tool_calls: list[dict]) -> dict | None:
    """Extract the model's report_facts dict if valid; malformed JSON or a non-dict counts as no report
    so untrusted side-channel output can never break a patient turn."""
    for call in tool_calls:
        if not isinstance(call, dict) or call.get("name") != REPORT_FACTS.name:
            continue
        try:
            parsed = json.loads(call["arguments"])
        except (ValueError, TypeError, KeyError):
            return None
        return parsed if isinstance(parsed, dict) else None
    return None


def _proposed_stop(report_args: dict | None, tool_calls: list[dict]) -> bool:
    """Whether the model proposes to stop asking. Its explicit `enough` wins either way; without one, a triage call
    that says the information is sufficient counts. Model output is untrusted, so any parse problem means no."""
    try:
        if isinstance(report_args, dict):
            if report_args.get("enough") is True:
                return True
            if report_args.get("enough") is False:
                return False
        for call in tool_calls:
            if isinstance(call, dict) and call.get("name") == TRIAGE_RESPONSE.name:
                args = json.loads(call["arguments"])
                if isinstance(args, dict) and args.get("information_sufficient") is True:
                    return True
    except Exception:
        return False
    return False


def _sufficiency_view(
    report_args: dict | None,
    patient_texts: list[str],
    user_turns: int,
    *,
    max_followups: int,
    token_capped: bool = False,
    screen_asked: bool = False,
    probe_asked: bool = False,
    prior_facts: Sequence[dict] = (),
) -> tuple[KnownFacts, tuple[RequiredItem, ...], Decision]:
    """Pure sufficiency view for one turn: verified facts, required checklist, and stop-rule decision.

    Fact quotes are verified against patient_texts and combined with deterministic red-flag matches,
    so shadow telemetry and future enforcement evaluate the exact same evidence without logging text.
    """
    raw_code = report_args.get("complaint_code") if isinstance(report_args, dict) else None
    code = raw_code if isinstance(raw_code, str) else None
    required = required_items(code)
    reported = {"facts": merge_reported(prior_facts, report_args)} if prior_facts else report_args
    known = verify_facts(
        reported,
        patient_texts,
        regex_categories=[f.category for f in find_red_flags(patient_texts)],
    )
    if screen_asked:
        known = auto_decline_screen(known, required)
    if probe_asked:
        known = auto_decline_probe(known, required)
    missing = missing_items(required, known)
    decision = decide(missing, user_turns, max_followups, token_capped)
    return known, required, decision


def _reported_summary(report_args: dict | None) -> list[dict]:
    """The model's report_facts as item ids and statuses only (never quotes), so a run can be read back."""
    facts = report_args.get("facts") if isinstance(report_args, dict) else None
    return [
        {"item_id": f["item_id"], "status": f["status"]}
        for f in (facts if isinstance(facts, list) else [])
        if isinstance(f, dict) and isinstance(f.get("item_id"), str) and isinstance(f.get("status"), str)
    ]


def _probe_text_ok(text: str | None) -> bool:
    """The model's wording of the probe is used only when it is one short plain question: exactly one question
    mark, at the end, and nothing that looks like a tool call, markup or leaked narration."""
    value = (text or "").strip()
    return (
        10 <= len(value) <= 240
        and value.count("?") == 1
        and value.endswith("?")
        and reply_problem(value, None) is None
    )


def _sufficiency_debug(
    decision: Decision, report_args: dict | None, replaced_question: bool, trace: Sequence[str] = (),
) -> dict:
    """The optional `sufficiency` field of an enforced turn: ids and path words only, never patient text."""
    asking = report_args.get("asking") if isinstance(report_args, dict) else None
    return {
        "reported": _reported_summary(report_args),
        "trace": list(trace),
        "covered": not decision.missing,
        "missing": [item.item_id for item in decision.missing],
        "asking": asking if isinstance(asking, str) and asking else None,
        "replaced_question": replaced_question,
    }


def _followup(text: str, ctx: _TurnContext, question: dict | None = None) -> dict:
    """A turn that asks for more information. Past the cap there is nothing left to ask with."""
    return {
        "response": CAPPED_NO_RESULT if ctx.capped else text,
        "severity": None,
        "reasoning": None,
        "recommended_facility": None,
        "nearby_facilities": [],
        "turn_type": "followup",
        "cap_reached": ctx.capped,
        "tokens_used": ctx.tokens_used,
        "question": None if ctx.capped else question,
    }


def _slot_turn(text: str | None, tool_calls: list[dict]) -> tuple[str | None, dict | None, str | None]:
    """The text to show, the tappable question, and its source ("model" | "rule" | None).

    The model's output is untrusted: the slot must be in the closed table and the arguments must parse. The
    question text is the message when it holds exactly one question, else the question inside the tool call
    (some providers send either text or the call, not both). The model chooses a slot and the code vets the
    text; when the rule is confident and differs, the rule's slot wins, because the rule is anchored on the
    question's own words; the model's slot stands when the rule has no opinion. The rule fallback also covers
    providers that do not call the tool; a false button is worse than a missed one.
    """
    for call in tool_calls:
        if call.get("name") != ASK_SLOT.name:
            continue
        try:
            args = json.loads(call["arguments"])
            slot_type = args.get("slot_type", "")
        except (ValueError, AttributeError, TypeError, KeyError):
            break
        shown = text if text and has_single_question(text) else tool_question(args.get("question"))
        question = build_question(slot_type if isinstance(slot_type, str) else "")
        if shown is not None and question is not None and is_single_clause_question(shown):
            rule_slot = classify_question(shown)
            if rule_slot is not None and rule_slot != question.slot_type:
                logger.info("slot_disagreement", extra={"model_slot": question.slot_type, "rule_slot": rule_slot})
                return shown, build_question(rule_slot).model_dump(), "rule"
            return shown, question.model_dump(), "model"
    if text is not None:
        rule_slot = classify_question(text)
        if rule_slot is not None:
            question = build_question(rule_slot)
            if question is not None:
                return text, question.model_dump(), "rule"
    return text, None, None


class LLMAgent:
    """
    Stateless triage agent facade.

    Stateless: caller provides full conversation history on every call.
    Context window: last TRIAGE_CONTEXT_WINDOW messages (caller reads history from the store).

    Two-pass design:
      Pass 1: LLM classifies severity via triage_response tool (no facility knowledge)
      Pass 2: Proximity tool runs in Python (deterministic, from cache)
              LLM generates grounded response with real facility name injected
    """

    def __init__(
        self,
        client: BaseLLMClient | None = None,
        graph_provider: GraphContextProvider | None = None,
        spend_store: SpendStore | None = None,
        fact_store: FactStore | None = None,
    ) -> None:
        self._client = client or get_llm_client()
        self._graph_provider = graph_provider or get_graph_provider()
        self._spend_store = spend_store  # None: no cap (callers that have no conversation to count)
        self._fact_store = fact_store
        self._max_followups = triage_max_followups()
        self._min_turns_before_triage = triage_min_turns()
        self._context_window = triage_context_window()
        self._temperature = CLASSIFY_TEMPERATURE
        self._response_temperature = RESPONSE_TEMPERATURE
        self._stop_sequences = ["</response>"]

    async def respond(
        self,
        user_message: str,
        history: list[dict],
        lat: float | None = None,
        lng: float | None = None,
        user_profile: dict | None = None,
        conversation_id: str | None = None,
    ) -> dict:
        """
        Main entry point. Returns:
        {
            "response": str,
            "severity": str | None,
            "reasoning": str | None,
            "recommended_facility": dict | None,
            "nearby_facilities": list[dict],
            "turn_type": "followup" | "triage",
            "cap_reached": bool,
            "tokens_used": int,  # prompt + completion tokens of this turn's model calls
        }

        With a `conversation_id` (and a spend store) every model call's tokens are counted against
        that conversation. Once the total reaches LLM_CONVERSATION_TOKEN_CAP the turn is forced to
        classify and answers from a template: the guest still gets a result, with no further spend.
        """
        messages = await run_in_threadpool(
            self._build_messages, user_message, history, user_profile=user_profile
        )
        user_turns = sum(1 for m in history if m.get("role") == "user")
        ctx = await self._turn_context(conversation_id)
        force_classify = user_turns >= self._max_followups or ctx.capped

        # The red-flag floor reads everything the patient has said, not only this message.
        ctx.user_texts = [m["content"] for m in history if m.get("role") == "user"] + [user_message]
        # The screen counts as asked if any earlier assistant message was it, not only the last one: after the
        # probe came in between, an unreported screen was otherwise asked a second time.
        ctx.screen_asked = any(
            m.get("role") == "assistant" and is_grouped_question(str(m.get("content", "")).strip()) for m in history
        )
        # The probe is the only other question the enforced path asks, after the code-sent screen.
        assistant_turns = [str(m.get("content", "")).strip() for m in history if m.get("role") == "assistant"]
        ctx.probe_asked = (
            len(assistant_turns) >= 2 and is_grouped_question(assistant_turns[0]) and not is_grouped_question(assistant_turns[-1])
        )
        floor_mode = red_flag_floor_mode()
        flags = find_red_flags(ctx.user_texts) if floor_mode != "off" else []
        # The first reply under enforce is always the fixed screen, so the model is not called for it. A text
        # that matches the red-flag list still goes the full path, and every later turn is unchanged.
        if triage_sufficiency_mode() == "enforce" and not history and not ctx.capped and not find_red_flags(ctx.user_texts):
            screen = self._screen_from_code(ctx)
            if screen is not None:
                return screen
        use_ledger = (
            triage_sufficiency_mode() == "enforce"
            and self._fact_store is not None
            and conversation_id is not None
        )
        if use_ledger:
            ctx.prior_facts = await self._load_facts(conversation_id)
            if ctx.prior_facts:
                ctx.trace.append("ledger_used")
        if flags and floor_mode == "enforce":
            result = await self._floor_triage(flags, messages, lat, lng, user_turns, ctx)
        else:
            # Only once the screen has gone out: before that every item is open and code asks the screen itself.
            if triage_sufficiency_mode() == "enforce" and history and ctx.screen_asked:
                # Built from the ledger alone, without the auto-decline helpers: a code-recorded decline shown here
                # would make the model stop reporting the screen. Added here, not in _run, so a retry re-sends the
                # same single message.
                known = verify_facts(
                    {"facts": ctx.prior_facts},
                    ctx.user_texts,
                    regex_categories=[f.category for f in find_red_flags(ctx.user_texts)],
                )
                ctx.state_message = LLMMessage(
                    role="system", content="Checklist state: " + state_line(known, required_items(None))
                )
                messages = [*messages, ctx.state_message]
            result = await self._run(
                messages, lat, lng,
                force=force_classify,
                user_turns=user_turns,
                ctx=ctx,
            )
            if flags:  # shadow: say what the floor would have done, change nothing
                model_severity = result["severity"]
                logger.warning(
                    "red_flag_floor_shadow",
                    extra={
                        "categories": [flag.category for flag in flags],
                        "model_severity": model_severity,
                        "would_escalate": escalate(model_severity or "routine", True) != model_severity,
                        "user_turns": user_turns,
                    },
                )
        if use_ledger:
            await self._save_facts(conversation_id, merge_reported(ctx.prior_facts, ctx.report_args))
        if triage_sufficiency_mode() == "shadow":
            self._log_sufficiency_shadow(ctx, user_turns, result["turn_type"])
        return result

    def _screen_from_code(self, ctx: _TurnContext) -> dict | None:
        """The grouped screen with the basics, built by code on the first message (no model call, no tokens)."""
        required = required_items(None)
        decision = decide(missing_items(required, {}), 0, self._max_followups, False)
        if decision.action != "ask" or decision.next_item is None:
            return None
        ctx.trace.append("screen_from_code")
        result = _followup(decision.next_item.question, ctx)
        result["sufficiency"] = _sufficiency_debug(decision, None, True, ctx.trace)
        return result

    def _log_sufficiency_shadow(self, ctx: _TurnContext, user_turns: int, actual_action: str) -> None:
        """Record what the sufficiency stop rule would have chosen without altering the reply.

        Exists so a week of production traffic can show where the checklist agrees or disagrees with
        fixed-turn triage before enforcement is allowed to change any patient-facing behaviour.
        """
        try:
            _, _, decision = _sufficiency_view(
                ctx.report_args,
                ctx.user_texts,
                user_turns,
                max_followups=self._max_followups,
                token_capped=ctx.capped,
                screen_asked=ctx.screen_asked,
                probe_asked=ctx.probe_asked,
            )
            raw_asking = ctx.report_args.get("asking") if isinstance(ctx.report_args, dict) else None
            logger.warning(
                "sufficiency_shadow",
                extra={
                    "decision_action": decision.action,
                    "missing": [item.item_id for item in decision.missing],
                    "asking": raw_asking if isinstance(raw_asking, str) else None,
                    "user_turns": user_turns,
                    "actual_action": actual_action,
                },
            )
        except Exception as exc:
            logger.warning(
                "sufficiency_shadow_failed",
                extra={"error_type": type(exc).__name__, "user_turns": user_turns},
            )

    async def _worded_probe(
        self, resp: LLMResponse, decision: Decision, ctx: _TurnContext,
    ) -> str | None:
        """When the probe is next and the model did not word it in its own reply, ask it once, with no tools,
        for just that question. The wording is validated like any other; None means the fixed question goes out."""
        item = decision.next_item
        asking = ctx.report_args.get("asking") if isinstance(ctx.report_args, dict) else None
        if item is None or item.item_id != PROBE_ID or (asking == PROBE_ID and _probe_text_ok(resp.content)):
            return None
        # A clean, tiny context: with the full agent prompt the model echoed the report_facts format instead.
        said = "\n".join(f"- {t}" for t in ctx.user_texts)
        extra = await self._chat(
            ctx,
            messages=[LLMMessage(role="system", content=PROBE_WORDING_INSTRUCTION),
                      LLMMessage(role="user", content=f"What the patient has said so far:\n{said}"),
                      *([ctx.state_message] if ctx.state_message else [])],
            tools=None, temperature=0.2,
        )
        return extra.content if _probe_text_ok(extra.content) else None

    def _sufficiency_followup(
        self, text: str | None, tool_calls: list[dict], known: KnownFacts, decision: Decision, ctx: _TurnContext,
        probe_text: str | None = None,
    ) -> dict:
        """An enforced follow-up. The model's own wording goes out only when it is asking about the item
        the stop rule wants next; otherwise the fixed question for that item does, so the patient is
        never asked something already answered and never sees a generic line."""
        item = decision.next_item
        asking = ctx.report_args.get("asking") if isinstance(ctx.report_args, dict) else None
        if isinstance(asking, str) and asking in known:
            logger.warning("sufficiency_reask_blocked", extra={"asking": asking})
        # What the model named is recorded so a run shows whether it chose an item (ids only, never patient text).
        if isinstance(asking, str) and asking:
            if asking in known:
                ctx.trace.append("model_item_rejected:answered")
            elif asking in {i.item_id for i in decision.missing}:
                ctx.trace.append(f"model_chose_item:{asking}")
            else:
                ctx.trace.append("model_item_rejected:not_open")
        # The grouped screen always goes out in its fixed neutral words, never the model's version of it.
        keep = bool(text) and item is not None and item.source == "complaint" and asking == item.item_id
        if keep and item is not None and item.item_id == PROBE_ID and not _probe_text_ok(text):
            keep = False  # the fixed probe question goes out instead of an unusable wording
        if item is not None and item.item_id == PROBE_ID:
            # Record why a fallback probe went out so eval runs distinguish unclaimed, blank, and rejected wording.
            if asking != PROBE_ID:
                ctx.trace.append("probe_not_claimed")
            elif not (text or "").strip():
                ctx.trace.append("probe_text_empty")
            elif not _probe_text_ok(text):
                ctx.trace.append("probe_text_rejected")
            else:
                ctx.trace.append("probe_text_used")
        if probe_text and item is not None and item.item_id == PROBE_ID and not keep:
            text, keep = probe_text, True
            ctx.trace.append("probe_worded_by_call")
        question = None
        if keep:
            text, question, _ = _slot_turn(text, tool_calls) if slot_buttons_enabled() else (text, None, None)
        result = _followup(text if keep and text else (item.question if item else SAFE_FAILURE_LINE), ctx, question)
        result["sufficiency"] = _sufficiency_debug(decision, ctx.report_args, not keep, ctx.trace)
        return result

    async def _floor_triage(
        self, flags: list[RedFlag], messages: list[LLMMessage], lat: float | None, lng: float | None,
        user_turns: int, ctx: _TurnContext,
    ) -> dict:
        """The floor's answer: emergent, decided in code. The classification call is skipped, so an
        emergency costs one model call (the reply) instead of two. Only category ids are logged."""
        categories = [flag.category for flag in flags]
        logger.warning("red_flag_floor_applied", extra={"categories": categories, "user_turns": user_turns})
        tool_call = {
            "id": "red-flag-floor",
            "name": TRIAGE_RESPONSE.name,
            "arguments": json.dumps({
                "severity": "emergent",
                "reasoning": f"red-flag floor: {categories[0]}",
                "information_sufficient": True,
            }),
        }
        return await self._handle_triage(tool_call, messages, lat, lng, user_turns, ctx)

    async def _turn_context(self, conversation_id: str | None) -> _TurnContext:
        if conversation_id is None or self._spend_store is None:
            return _TurnContext(conversation_id=None, capped=False)
        spent = await self._spend_store.total(conversation_id)
        capped = conversation_cap_reached(spent, llm_conversation_token_cap())
        if capped:
            LLM_CAP_REACHED.inc()
            logger.warning("conversation_cap_reached", extra={"spent_tokens": spent})
        return _TurnContext(conversation_id=conversation_id, capped=capped, spent_before=spent)

    async def _load_facts(self, conversation_id: str) -> list[dict]:
        """Fail open so a broken store degrades to stateless verification instead of failing the turn."""
        if self._fact_store is None:
            return []
        try:
            loaded = await self._fact_store.load(conversation_id)
            return loaded if isinstance(loaded, list) else []
        except Exception as exc:
            logger.warning("fact_store_failed", extra={"op": "load", "error_type": type(exc).__name__})
            return []

    async def _save_facts(self, conversation_id: str, facts: list[dict]) -> None:
        """Persist merged raw facts when non-empty; never log quotes or fail the turn on store errors."""
        if not facts or self._fact_store is None:
            return
        try:
            await self._fact_store.save(conversation_id, facts)
        except Exception as exc:
            logger.warning("fact_store_failed", extra={"op": "save", "error_type": type(exc).__name__})

    async def _chat(self, ctx: _TurnContext, **call: object) -> LLMResponse:
        """The one place a model call is made and its tokens are counted."""
        resp = await self._client.chat(**call)
        usage = resp.usage or {}
        tokens = (usage.get("prompt_tokens") or 0) + (usage.get("completion_tokens") or 0)
        ctx.tokens_used += tokens
        if ctx.conversation_id is not None and self._spend_store is not None:
            await self._spend_store.add(ctx.conversation_id, tokens)
        return resp

    def _build_messages(
        self, user_message: str, history: list[dict],
        user_profile: dict | None = None,
    ) -> list[LLMMessage]:
        system_prompt = build_system_prompt(
            self._max_followups,
            followup_style(),
            slot_buttons_enabled(),
            sufficiency=triage_sufficiency_mode() != "off",
        )
        if user_profile and user_profile.get("medical_chat_opt_in"):
            medical_block = build_medical_context_block(
                allergies=user_profile.get("allergies"),
                conditions=user_profile.get("conditions"),
                blood_type=user_profile.get("blood_type"),
            )
            if medical_block:
                system_prompt += medical_block

        recent = history[-self._context_window:]
        recent_user_msgs = [h["content"] for h in recent if h["role"] == "user"]
        graph_context = self._graph_provider.get_symptom_graph_context(
            user_message, recent_user_msgs
        )
        if graph_context.matched:
            # Design §6: Sprint 19 attributes a follow-up question back to the
            # red flag that triggered it via this log line, not new instrumentation.
            logger.info(
                "graph_context_matched",
                extra={
                    "complaint_name": graph_context.complaint_name,
                    "indicators": [rf.indicator for rf in graph_context.red_flags],
                },
            )
        graph_block = build_graph_context_block(graph_context)
        if graph_block:
            system_prompt += graph_block

        msgs = [
            LLMMessage(role="system", content=system_prompt)
        ]
        for h in recent:
            msgs.append(LLMMessage(role=h["role"], content=h["content"]))
        msgs.append(LLMMessage(role="user", content=user_message))
        return msgs

    async def _run(
        self,
        messages: list[LLMMessage],
        lat: float | None,
        lng: float | None,
        force: bool,
        user_turns: int = 0,
        ctx: _TurnContext | None = None,
        hard_force: bool = False,
    ) -> dict:
        ctx = ctx or _TurnContext(conversation_id=None, capped=False)
        enforce = triage_sufficiency_mode() == "enforce"
        # Under enforce a forced turn is first asked softly, with report_facts offered next to
        # triage_response: a hard-forced call cannot carry the facts, and without them every checklist
        # item would look missing at the cap. If the model still does not classify, hard_force retries.
        soft_force = enforce and force and not hard_force
        force_tool = TRIAGE_RESPONSE.name if force and not soft_force else None
        tools = [*ALL_TOOLS, ASK_SLOT] if slot_buttons_enabled() else ALL_TOOLS
        sufficiency_on = triage_sufficiency_mode() != "off"
        if sufficiency_on and force_tool is None:
            tools = [*tools, REPORT_FACTS]

        resp = await self._chat(
            ctx,
            messages=[*messages, LLMMessage(role="user", content=HARD_FORCE_NOTE)] if enforce and hard_force else messages,
            tools=tools,
            temperature=self._temperature,
            stop=self._stop_sequences,
            force_tool=force_tool,
        )

        # Tool call list is the authoritative signal — not finish_reason.
        # Groq Llama models may return both text content and tool_calls simultaneously;
        # when tool_calls is non-empty the tool call takes absolute precedence.
        # report_facts is an internal bookkeeping side channel: capture it on ctx and ignore it below
        # so it never alters turn routing or trips unexpected_tool_call.
        if sufficiency_on and any(c.get("name") == REPORT_FACTS.name for c in resp.tool_calls or []):
            ctx.report_args = _parse_report_args(resp.tool_calls)  # a retry without one keeps the earlier report
            ctx.trace.append("report_facts")
        known, required, decision = (
            _sufficiency_view(ctx.report_args, ctx.user_texts, user_turns,
                              max_followups=self._max_followups, token_capped=ctx.capped,
                              screen_asked=ctx.screen_asked, probe_asked=ctx.probe_asked,
                              prior_facts=ctx.prior_facts)
            if enforce else ({}, (), None)
        )
        # With the flag off report_facts is not offered, so a stray call stays an unexpected tool call.
        tool_calls = [c for c in (resp.tool_calls or []) if not (sufficiency_on and c.get("name") == REPORT_FACTS.name)]
        if decision is not None and decision.action == "ask":
            # Code, not the model, accepts a stop: the model may judge the optional probe unnecessary, but only
            # the gate decides whether the screen and basics allow ending.
            proposed = _proposed_stop(ctx.report_args, tool_calls)
            verdict = stop_gate(known, required, ctx.capped)
            if proposed:
                ctx.trace.append("model_proposed_stop")
                if verdict.accepted:
                    ctx.trace.append("stop_accepted")
                    ctx.stop_accepted = True
                    decision = Decision("classify", None, decision.missing)
                else:
                    ctx.trace.append(f"stop_rejected:{verdict.reason}")
            elif verdict.accepted:
                ctx.trace.append("model_continued")
        if tool_calls:
            for tool_call in tool_calls:
                if tool_call["name"] == TRIAGE_RESPONSE.name:
                    ctx.trace.append("triage_call")
                    args = json.loads(tool_call["arguments"])
                    if args.get("severity") not in VALID_SEVERITIES:
                        # The model's output is untrusted: the tool enum is only a hint to it. Fail toward
                        # the safe side so a synonym or injected value never delays care or drops the 911 line.
                        logger.warning("triage_invalid_severity", extra={"user_turns": user_turns})
                        args["severity"] = "emergent"
                        tool_call = {**tool_call, "arguments": json.dumps(args)}
                    is_emergency = args.get("severity") == "emergent"
                    below_min_turns = user_turns < self._min_turns_before_triage
                    # Under enforce the gate is "a checklist item is still open", not a turn count.
                    gated = decision.action == "ask" if decision is not None else below_min_turns
                    # A red-flag match is never held, whatever the floor mode: with the floor in shadow a
                    # held chest-pain text got a question and no 911 line, where the flag off classifies it.
                    red_flag_text = decision is not None and bool(find_red_flags(ctx.user_texts))
                    if gated and red_flag_text and not is_emergency and not force:
                        logger.warning(
                            "triage_stop_rule_bypassed_red_flag",
                            extra={
                                "categories": [flag.category for flag in find_red_flags(ctx.user_texts)],
                                "user_turns": user_turns,
                            },
                        )

                    # Emergency, red-flag text and ceiling-force all bypass the gate
                    if gated and not is_emergency and not red_flag_text and not force:
                        logger.warning(
                            "triage_suppressed_below_min_turns",
                            extra={
                                "user_turns": user_turns,
                                "min_turns": self._min_turns_before_triage,
                                "severity": args.get("severity"),
                            },
                        )
                        ctx.trace.append("triage_suppressed")
                        if decision is not None:
                            return self._sufficiency_followup(resp.content, resp.tool_calls or [], known, decision, ctx)
                        return _followup(resp.content or GENERIC_MORE_INFO, ctx)

                    return await self._handle_triage(tool_call, messages, lat, lng, user_turns, ctx)
        if decision is not None:
            # No classification this turn. Never fall back to a generic line: ask the next open item,
            # or classify now when nothing is open.
            ctx.trace.append("no_classification")
            if not hard_force and (soft_force or decision.action != "ask"):
                ctx.trace.append("forced_call")
                return await self._run(messages, lat, lng, force=True, user_turns=user_turns, ctx=ctx, hard_force=True)
            if decision.action == "ask":
                probe_text = await self._worded_probe(resp, decision, ctx)
                return self._sufficiency_followup(resp.content, resp.tool_calls or [], known, decision, ctx, probe_text)
            ctx.trace.append("safe_failure_line")
            result = _followup(SAFE_FAILURE_LINE, ctx)  # a hard-forced call still returned no classification
            result["sufficiency"] = _sufficiency_debug(decision, ctx.report_args, True, ctx.trace)
            return result
        if tool_calls:
            if not any(c["name"] == ASK_SLOT.name for c in tool_calls):
                logger.warning("unexpected_tool_call")
                return _followup(GENERIC_UNEXPECTED_TOOL, ctx)

        # No triage_response in this turn (either an ask_slot call or no tool call): follow-up.
        # With the flag off any ask_slot call is ignored and the text goes out as a typed question.
        text, question, source = (
            _slot_turn(resp.content, tool_calls) if slot_buttons_enabled() else (resp.content, None, None)
        )
        if question is not None:
            logger.info("slot_question", extra={"slot_type": question["slot_type"], "slot_source": source})
        return _followup(text or GENERIC_MORE_INFO, ctx, question)

    async def _handle_triage(
        self,
        tool_call: dict,
        messages: list[LLMMessage],
        lat: float | None,
        lng: float | None,
        user_turns: int = 0,
        ctx: _TurnContext | None = None,
    ) -> dict:
        ctx = ctx or _TurnContext(conversation_id=None, capped=False)
        args = json.loads(tool_call["arguments"])
        severity = args["severity"]
        reasoning = args["reasoning"]
        original_user_message = next(
            (m.content for m in reversed(messages) if m.role == "user"), ""
        )
        escalated_by_mismatch = False
        mismatch_mode = emergency_mismatch_mode()
        user_texts = ctx.user_texts or [original_user_message]
        if mismatch_mode != "off" and check_emergency_mismatch(user_texts, severity):
            logger.warning(
                "emergency_mismatch_detected",
                extra={
                    "severity": severity,
                    "categories": [flag.category for flag in find_red_flags(user_texts)],
                    "guard_mode": mismatch_mode,
                    "user_turns": user_turns,
                },
            )
            if mismatch_mode == "enforce":
                # The model under-called an emergency the patient described. Raise it, and answer
                # from the template: the reply the model would write was for the wrong severity.
                severity = escalate(severity, True)
                reasoning = f"{reasoning}; red-flag mismatch"
                escalated_by_mismatch = True
        gap_debug: dict | None = None
        raised_for_gaps = False
        if triage_sufficiency_mode() == "enforce":
            # At the cap with checklist items still open, a routine result is not allowed to stand.
            gap_known, gap_required, gap_decision = _sufficiency_view(
                ctx.report_args, user_texts, user_turns, max_followups=self._max_followups, token_capped=ctx.capped,
                screen_asked=ctx.screen_asked,
                probe_asked=ctx.probe_asked,
                prior_facts=ctx.prior_facts,
            )
            unconfirmed = unconfirmed_items(gap_required, gap_known)
            if ctx.stop_accepted:
                # The model chose to skip the optional probe and the gate accepted it: that is not a missing
                # safety item, so only the screen (if declined) can still raise the severity and add the note.
                unconfirmed = tuple(i for i in unconfirmed if i.item_id != PROBE_ID)
            # Only when no question is left to ask (the cap, or every item answered or declined).
            # An accepted stop leaves the optional probe unconfirmed, and the floor is the rule for unconfirmed items.
            floored = apply_cap_floor(severity, unconfirmed) if gap_decision.action != "ask" or ctx.stop_accepted else severity
            if floored != severity:
                logger.warning("sufficiency_cap_floor", extra={"from_severity": severity, "to_severity": floored})
                severity, reasoning, raised_for_gaps = floored, f"{reasoning}; safety items unconfirmed", True
            gap_debug = _sufficiency_debug(gap_decision, ctx.report_args, False, ctx.trace)
        logger.info(
            "triage_called",
            extra={
                "severity": severity,
                "information_sufficient": args.get("information_sufficient"),
                "user_turns": user_turns,
            },
        )
        # Location is used whenever coordinates were provided by the client.
        # The LLM does not decide this — the backend knows from the request.
        needs_location = (lat is not None and lng is not None)

        recommended_facility = None
        nearby_facilities: list[dict] = []

        if needs_location:
            facilities = find_nearest_facilities(lat=lat, lng=lng, severity=severity)
            if facilities:
                ranked = rank_facilities(facilities, severity, lat, lng)
                recommended_facility = ranked[0]
                nearby_facilities = ranked[1:]
                facility_load.record(recommended_facility, severity, lat, lng)

        if ctx.capped or escalated_by_mismatch:
            response_text = capped_reply(severity, recommended_facility, capped=ctx.capped)
        else:
            response_text = await self._generate_grounded_response(
                messages=messages,
                severity=severity,
                reasoning=reasoning,
                facility=recommended_facility,
                ctx=ctx,
            )

        # The model decides whether to say 911 (measured: it left it out in 5 of 10 emergent replies,
        # and with no location sent the guest to 211). For an emergency the number is not optional
        # and comes before any 211.
        response_text = ensure_911_first(response_text, severity)

        # A reply that is forged, not prose or does not name the chosen facility never reaches the
        # patient in enforce mode: the template says the same thing from what the backend decided.
        guard_mode = groundedness_guard_mode()
        problem = reply_problem(response_text, recommended_facility) if guard_mode != "off" else None
        grounding = check_facility_groundedness(response_text, recommended_facility)
        logger.info(
            "triage_grounding_checked",
            extra={
                "severity": severity,
                "facility_provided": recommended_facility is not None,
                "grounded": grounding["grounded"],
                "problem": problem,
                "guard_mode": guard_mode,
                "user_turns": user_turns,
            },
        )
        if problem and guard_mode == "enforce":
            logger.warning("reply_replaced_by_template", extra={"problem": problem, "severity": severity})
            response_text = capped_reply(severity, recommended_facility, capped=False)

        # Triage is done, so a question in the reply is a defect (seen: the model continued the grouped screen
        # it had been asked before, or asked a new question, next to a recorded severity). Say it from the template.
        if triage_sufficiency_mode() == "enforce" and "?" in response_text:
            logger.warning("reply_question_replaced", extra={"severity": severity, "user_turns": user_turns})
            ctx.trace.append("reply_question_replaced")
            response_text = capped_reply(severity, recommended_facility, capped=False)
            if gap_debug is not None:
                gap_debug["trace"] = list(ctx.trace)

        if raised_for_gaps:
            response_text = f"{response_text} {unconfirmed_note(unconfirmed)} {SAFE_FAILURE_LINE}"

        summary = await self._situation_summary(severity, user_texts, ctx)

        result = {
            "response": response_text,
            "severity": severity,
            "reasoning": reasoning,
            "recommended_facility": recommended_facility,
            "nearby_facilities": nearby_facilities,
            "turn_type": "triage",
            "cap_reached": ctx.capped,
            "tokens_used": ctx.tokens_used,
            "summary": summary,
        }
        if gap_debug is not None:
            result["sufficiency"] = gap_debug
        return result

    async def _situation_summary(self, severity: str, user_texts: list[str], ctx: _TurnContext) -> dict | None:
        """Build a verified or fallback situation summary on the final triage turn when enabled and within budget."""
        if (
            not situation_summary_enabled()
            or ctx.capped
            or ctx.spent_before + ctx.tokens_used + SUMMARY_TOKEN_RESERVE > llm_conversation_token_cap()
        ):
            return None

        async def complete(prompt: str) -> str:
            resp = await self._chat(
                ctx, messages=[LLMMessage(role="user", content=prompt)], tools=None, temperature=0.0
            )
            return resp.content or ""

        outcome = await build_summary(
            user_texts=user_texts,
            severity=severity,
            floor_active=bool(find_red_flags(user_texts)),
            complete=complete,
            emergent_opener=EMERGENT_OPENER,
            timeout=summary_timeout_seconds(),
        )
        if outcome.rejected_check:
            logger.warning("summary_rejected", extra={"check": outcome.rejected_check})
        if outcome.skipped:
            logger.info("summary_skipped", extra={"reason": outcome.skipped})
        if outcome.summary is not None:
            logger.info(
                "summary_shown",
                extra={"kind": outcome.summary.kind, "evidence_count": len(outcome.summary.evidence)},
            )
            return outcome.summary.model_dump(mode="json")
        return None

    async def _generate_grounded_response(
        self,
        messages: list[LLMMessage],
        severity: str,
        reasoning: str,
        facility: dict | None,
        ctx: _TurnContext,
    ) -> str:
        grounding = LLMMessage(
            role="system",
            content=(
                f"Symptom severity has been classified as: {severity}.\n"
                f"Internal reasoning (do not reveal): {reasoning}\n\n"
                f"{facility_fact(facility, severity)}\n\n"
                f"Write a warm, concise response to the patient (2-4 sentences). "
                f"Mention the severity level and the facility name. "
                f"Do not recommend treatments or medications. "
                f"Do not repeat the internal reasoning. "
                f"Do not name or suggest any medical condition or injury type, even if the patient used the term; "
                f"describe only the urgency and next step. "
                f"Do not ask follow-up questions — triage is complete. "
                f"Triage is complete and already recorded: never write a function call, a tool call or JSON, "
                f"and do not mention classifying. Reply in plain sentences only. "
                f"Provide only the recommendation and next steps."
            ),
        )

        resp = await self._chat(
            ctx,
            messages=messages + [grounding],
            tools=None,
            temperature=self._response_temperature,
        )

        return resp.content or "Please proceed to the recommended facility for assessment."


_agent: LLMAgent | None = None


def get_agent() -> LLMAgent:
    """Return the process-wide LLMAgent instance, building it on first use.

    Reused because the agent keeps no conversation state and its provider clients
    hold the HTTP connection pools.
    """
    global _agent
    if _agent is None:
        from llm.fact_store import RedisFactStore
        from llm.spend import RedisSpendStore
        from services.wait_times import (
            redis_client,  # imported here: it needs UPSTASH_REDIS_URL at import
        )

        _agent = LLMAgent(
            spend_store=RedisSpendStore(redis_client),
            fact_store=RedisFactStore(redis_client),
        )
    return _agent
