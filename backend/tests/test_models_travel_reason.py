"""D5 Task 1: the no_transit_step travel-time reason."""
import pytest
from pydantic import ValidationError

from models import TravelTimeResult


def _result(reason: str) -> TravelTimeResult:
    return TravelTimeResult(
        facility_id="a", minutes=12, status="estimated",
        source="haversine_fallback", reason=reason, attempts=0,
    )


def test_no_transit_step_reason_validates() -> None:
    assert _result("no_transit_step").reason == "no_transit_step"


def test_no_route_reason_still_validates() -> None:
    assert _result("no_route").reason == "no_route"


def test_unknown_reason_is_rejected() -> None:
    with pytest.raises(ValidationError):
        _result("walking_only")
