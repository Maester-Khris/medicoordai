import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from services.summary_evidence import (
    clean_indicator,
    quote_meets_rule,
    states_indicator,
)

ALOC = "Altered level of consciousness (GCS 10 - 13)"
PAIN = "Acute central severe pain (8-10)"
IMMUNE = "Fever, immunocompromised"
UNCONSCIOUS = "Unconscious (GCS 3-9)"
BLEEDING = "Bleeding disorder (life or limb threatening bleed)"


@pytest.mark.parametrize("name,quote", [
    (ALOC, "I feel really muddled right now."),
    ("1 Shock", "I'm bleeding heavily, my skin is cold and clammy, and I feel like I'm about to pass out."),
    (UNCONSCIOUS, "He won’t wake up at all, even when I shout and pinch him hard."),
    (IMMUNE, "I'm on chemotherapy right now, and since this cut I've had a fever of 38.9."),
    ("Hemodynamic compromise", "Since the heavy bleeding started, my heart is racing and I nearly pass out every time I stand up."),
    (PAIN, "The pain in my head is a nine out of ten right now, the worst I've felt."),
    (PAIN, "My chest pain is 9/10."),
    (BLEEDING, "Blood is pouring out and soaking a pad every few minutes, and it won't stop."),
    ("Severe respiratory distress", "I'm fighting for every breath and can only get out one or two words at a time."),
])
def test_a_quote_that_states_every_part_matches(name: str, quote: str) -> None:
    assert quote_meets_rule(name, quote)


@pytest.mark.parametrize("name,quote", [
    # denied, with and without the old "this/ever/worst" exemption, straight and curly apostrophes
    (ALOC, "I'm not confused about any of this."),
    (ALOC, "I haven’t ever been confused."),
    (IMMUNE, "I'm not on chemotherapy but I have a fever."),
    # past or resolved
    (UNCONSCIOUS, "He wouldn't wake up earlier but he's fine now."),
    (ALOC, "I was very drowsy yesterday."),
    # hypothetical
    ("Shock", "I'm worried I might pass out and my skin goes cold and clammy."),
    # a lower rating beside a high one, a bare lower rating, and a range
    (PAIN, "The pain was a nine out of ten, now it's a two out of ten."),
    (PAIN, "The pain was a nine out of ten but now it's a two."),
    (PAIN, "My pain is about a 7 or 8 out of 10."),
    (PAIN, "My lower back pain is about a five out of ten when I move."),
    # only part of the rule
    ("Shock", "His pulse is quick and very faint."),
    ("Hemodynamic compromise", "My heart is pounding at 125."),
    (IMMUNE, "I've had a fever since yesterday."),
    (IMMUNE, "I use a steroid cream and have a fever."),
    (BLEEDING, "My nose is bleeding and it won't stop."),
    # no rule
    ("Petechial rash", "She has an itchy rash with red spots on her hands and feet."),
])
def test_denied_past_hypothetical_partial_or_unruled_is_hidden(name: str, quote: str) -> None:
    assert not quote_meets_rule(name, quote)


def test_known_limit_the_matcher_cannot_tell_who_a_sentence_is_about() -> None:
    # Documented gap in the plan; the unseen test must cover it. Change this test if it is ever solved.
    assert quote_meets_rule(IMMUNE, "My mum is on chemotherapy and I have a fever.")


def test_indicators_are_turned_off_even_when_a_rule_is_met() -> None:
    quote = "I feel really muddled right now."
    assert quote_meets_rule(ALOC, quote) and not states_indicator(ALOC, quote)


def test_the_level_digit_does_not_change_the_rule_used() -> None:
    assert clean_indicator("1 Shock") == "Shock"
    assert clean_indicator("Shock") == "Shock"


HEMO = "Hemodynamic compromise"
RESP = "Severe respiratory distress"


# Found by the independent review: each of these was shown and must be hidden.
@pytest.mark.parametrize("name,quote", [
    (ALOC, "I don't know where the nearest clinic is."),
    (ALOC, "I'm confused about which pill to take."),
    (IMMUNE, "I checked my temperature and it's normal, I'm on chemo."),
    (IMMUNE, "My temperature is fine and I'm immunocompromised."),
    (IMMUNE, "My temperature is 36.8 and I'm on chemotherapy."),
    (IMMUNE, "My hay fever is awful and I'm on immunosuppressants."),
    (IMMUNE, "No chills, fever, or sweats, I'm on chemo."),
    (IMMUNE, "I'm on chemotherapy and have been fever free all week."),
    (IMMUNE, "I'm on chemo and I don't think I've had a fever."),
    (IMMUNE, "I had a fever two weeks ago after my chemo."),
    (PAIN, "The pain was 9 out of 10, it's down to 3 now."),
    (PAIN, "The pain went from 9 out of 10 to a 2 after the Advil."),
    (PAIN, "Pain 9/10 before the morphine, 3 now."),
    (PAIN, "The pain is 9 out of 10 at worst, 5 at rest."),
    (PAIN, "The pain isn't 9 out of 10, it's more like a 5."),
    (PAIN, "It's not a 9 out of 10 pain, it's a dull ache."),
    ("Shock", "My skin is clammy and my pulse is not weak at all."),
    ("Shock", "I'm scared I'll pass out, and my skin is cold and clammy."),
    ("Shock", "I could pass out any second and I'm clammy."),
    ("Shock", "Does a weak pulse and clammy skin mean shock?"),
    ("Shock", "I passed out last week and I'm a bit clammy today."),
    (ALOC, "He isn't confused, disoriented or hard to wake."),
    (ALOC, "She's neither confused nor disoriented."),
    (ALOC, "I really don't think that he is confused at all."),
    (ALOC, "Confused — not at all, she's sharp."),
    (ALOC, "He seemed confused this morning, he's back to normal now."),
    (ALOC, "He was confused for an hour last night."),
    (ALOC, "Is it bad that he seems confused?"),
    (ALOC, "Should I worry that she's very drowsy?"),
    (ALOC, "She isn`t confused."),
    (UNCONSCIOUS, "He isn‘t unresponsive."),
    (UNCONSCIOUS, "He isnʼt unresponsive, he is just sleepy."),
    (UNCONSCIOUS, "His fever is not responding to the Tylenol at all."),
    (UNCONSCIOUS, "The infection is not responding to antibiotics."),
    (UNCONSCIOUS, "I can't wake up in the mornings lately, I'm so tired."),
    (UNCONSCIOUS, "He was unresponsive for a minute last night but he's okay now."),
    (BLEEDING, "I'm soaked in sweat, my blood sugar is low and the shaking won't stop."),
    (BLEEDING, "Rain is pouring, I gave blood today and my cough won't stop."),
    (BLEEDING, "The bleeding is not pouring and it won't stop itching."),
    (RESP, "I can say one or two words about it."),
    (RESP, "He could only get one or two words out an hour ago, now he's chatting."),
    (RESP, "Is she fighting for every breath, or just congested?"),
    (HEMO, "My heart is racing, I feel faint? Not really."),
])
def test_review_findings_stay_hidden(name: str, quote: str) -> None:
    assert not quote_meets_rule(name, quote)


@pytest.mark.parametrize("name,quote", [
    (UNCONSCIOUS, "I can't wake him up, he is just lying there."),
    (UNCONSCIOUS, "She is not responding when I call her name."),
    (ALOC, "She doesn't know where she is."),
])
def test_tightened_rules_still_match(name: str, quote: str) -> None:
    assert quote_meets_rule(name, quote)
