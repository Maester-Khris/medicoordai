"""events: lookup_shown, directions_tapped and call_911_tapped funnel events

Measures how many visitors who see a facility recommendation or address-lookup result
then tap directions or 911. Address-lookup visitors have no chat session, so their
rows have a null `session_id` (and `lookup_shown` requires a null `session_id` and a
non-null `duration_ms`).

Safe to apply before the new backend: this migration only widens existing check
constraints and adds a rule for the new `lookup_shown` type, without touching any
column, index, or `on conflict` predicate.

Downgrade deletes the new rows (`lookup_shown`, `directions_tapped`, `call_911_tapped`)
before restoring the 0009 constraints.

Revision ID: 0010
Revises: 0009
Create Date: 2026-11-28
"""
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

OLD_TYPES = (
    "'session_started', 'recommendation_shown', 'route_drawn', 'mode_changed', "
    "'slot_asked', 'answer_tapped', 'summary_shown', 'summary_link_tapped'"
)
FUNNEL_TYPES = "'lookup_shown', 'directions_tapped', 'call_911_tapped'"
NEW_TYPES = f"{OLD_TYPES}, {FUNNEL_TYPES}"


def upgrade() -> None:
    op.execute("alter table events drop constraint events_type_check")
    op.execute(f"alter table events add constraint events_type_check check (type in ({NEW_TYPES}))")
    op.execute("alter table events drop constraint events_duration_only_on_mode_changed")
    op.execute(
        "alter table events add constraint events_duration_only_on_timed_events "
        "check (duration_ms is null or type in ('mode_changed', 'lookup_shown'))"
    )
    op.execute(
        "alter table events add constraint events_lookup_shown_fields "
        "check (type <> 'lookup_shown' or (session_id is null and duration_ms is not null))"
    )


def downgrade() -> None:
    # destructive on purpose: funnel events cannot exist under the 0009 constraints
    op.execute(f"delete from events where type in ({FUNNEL_TYPES})")
    op.execute("alter table events drop constraint events_lookup_shown_fields")
    op.execute("alter table events drop constraint events_duration_only_on_timed_events")
    op.execute(
        "alter table events add constraint events_duration_only_on_mode_changed "
        "check (duration_ms is null or type = 'mode_changed')"
    )
    op.execute("alter table events drop constraint events_type_check")
    op.execute(f"alter table events add constraint events_type_check check (type in ({OLD_TYPES}))")
