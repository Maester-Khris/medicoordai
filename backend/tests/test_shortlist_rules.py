from __future__ import annotations

from models import TravelTimeResult
from services.shortlist.rules import fits, is_near_miss


def t(status: str, minutes: int | None) -> TravelTimeResult:
    return TravelTimeResult(
        facility_id="h",
        minutes=minutes,
        status=status,  # type: ignore[arg-type]
        source="recorded",
        reason="ok",
    )

def test_fits_at_exact_limit() -> None:
    assert fits({"me": t("confirmed", 45)}, {"me": 45}) is True

def test_does_not_fit_one_minute_over() -> None:
    assert fits({"me": t("confirmed", 46)}, {"me": 45}) is False

def test_estimated_counts_for_fit() -> None:
    assert fits({"me": t("estimated", 30)}, {"me": 45}) is True

def test_unknown_never_fits() -> None:
    assert fits({"me": t("unknown", None)}, {"me": 45}) is False

def test_every_traveller_must_fit() -> None:
    assert fits(
        {"me": t("confirmed", 30), "brother": t("confirmed", 50)},
        {"me": 45, "brother": 45},
    ) is False

def test_near_miss_at_exactly_ten_over() -> None:
    assert is_near_miss({"me": t("confirmed", 55)}, {"me": 45}) is True

def test_not_near_miss_at_eleven_over() -> None:
    assert is_near_miss({"me": t("confirmed", 56)}, {"me": 45}) is False

def test_a_fitting_home_is_not_a_near_miss() -> None:
    assert is_near_miss({"me": t("confirmed", 40)}, {"me": 45}) is False

def test_unknown_is_never_a_near_miss() -> None:
    assert (
        is_near_miss(
            {"me": t("unknown", None), "brother": t("confirmed", 46)},
            {"me": 45, "brother": 45},
        )
        is False
    )


def test_traveller_without_a_time_does_not_fit() -> None:
    assert fits({"me": t("confirmed", 30)}, {"me": 45, "brother": 45}) is False
