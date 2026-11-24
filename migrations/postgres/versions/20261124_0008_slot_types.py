"""events: widen the slot_type and option_id checks for the pain, duration and onset taps

The taps for pain, duration and onset record their closed ids in `slot_type` and `option_id`.
This migration is expand-only: both checks only get wider, so the running API keeps working.
Deploy together with the backend that sends the new slot types. This branch has no 0006 file
(it lives on the lookup branch), so the chain only resolves with lookup's file present.
Message text is never stored.

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-24
"""
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

OLD_SLOT_TYPES = ("yes_no_unsure",)
SLOT_TYPES = ("yes_no_unsure", "pain_band", "duration", "onset")
OLD_OPTION_IDS = ("yes", "no", "unsure")
OPTION_IDS = (
    "yes",
    "no",
    "unsure",
    "mild",
    "moderate",
    "severe",
    "worst",
    "under_hour",
    "few_hours",
    "about_day",
    "few_days",
    "week_plus",
    "just_now",
    "today",
    "yesterday",
    "few_days_ago",
    "over_week",
)


def _in_list(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


def upgrade() -> None:
    op.execute("alter table events drop constraint events_slot_type_check")
    op.execute(
        f"alter table events add constraint events_slot_type_check check (slot_type in ({_in_list(SLOT_TYPES)}))"
    )
    op.execute("alter table events drop constraint events_option_id_check")
    op.execute(
        f"alter table events add constraint events_option_id_check check (option_id in ({_in_list(OPTION_IDS)}))"
    )


def downgrade() -> None:
    # destructive on purpose: those rows cannot exist under the 0007 checks
    op.execute(
        f"delete from events where slot_type in ({_in_list(SLOT_TYPES[1:])}) "
        f"or option_id in ({_in_list(OPTION_IDS[3:])})"
    )
    op.execute("alter table events drop constraint events_slot_type_check")
    op.execute(
        f"alter table events add constraint events_slot_type_check check (slot_type in ({_in_list(OLD_SLOT_TYPES)}))"
    )
    op.execute("alter table events drop constraint events_option_id_check")
    op.execute(
        f"alter table events add constraint events_option_id_check check (option_id in ({_in_list(OLD_OPTION_IDS)}))"
    )
