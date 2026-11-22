"""events: slot_asked and answer_tapped, with the slot type and the tapped option

Two server-side event types for the tappable questions. Both carry a closed `slot_type`;
`answer_tapped` also carries the closed `option_id`. They can repeat within a session, so the
unique index that keeps one row per session and type is narrowed to leave them out (same
pattern as 0005). Message text is never stored.

Not additive for the running API: the insert in services/guest_store.py names the index
predicate in its `on conflict` clause, which changes here. Apply this together with the backend
that carries the matching statement, not ahead of it.

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-23
"""
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

OLD_TYPES = "'session_started', 'recommendation_shown', 'route_drawn', 'mode_changed'"
NEW_TYPES = OLD_TYPES + ", 'slot_asked', 'answer_tapped'"
REPEATABLE_OLD = "type <> 'mode_changed'"
REPEATABLE_NEW = "type not in ('mode_changed', 'slot_asked', 'answer_tapped')"


def upgrade() -> None:
    op.execute("alter table events add column slot_type text null")
    op.execute(
        "alter table events add constraint events_slot_type_check check (slot_type in ('yes_no_unsure'))"
    )
    op.execute("alter table events add column option_id text null")
    op.execute(
        "alter table events add constraint events_option_id_check check (option_id in ('yes', 'no', 'unsure'))"
    )
    op.execute("alter table events drop constraint events_type_check")
    op.execute(f"alter table events add constraint events_type_check check (type in ({NEW_TYPES}))")
    op.execute(
        "alter table events add constraint events_slot_fields_only_on_slot_events "
        "check ((slot_type is null) = (type not in ('slot_asked', 'answer_tapped')) "
        "and (option_id is null or type = 'answer_tapped'))"
    )
    op.execute("drop index events_session_type_key")
    op.execute(
        "create unique index events_session_type_key on events (session_id, type) "
        f"where session_id is not null and {REPEATABLE_NEW}"
    )


def downgrade() -> None:
    # destructive on purpose: slot events cannot exist under the 0005 constraints
    op.execute("delete from events where type in ('slot_asked', 'answer_tapped')")
    op.execute("drop index events_session_type_key")
    op.execute(
        "create unique index events_session_type_key on events (session_id, type) "
        f"where session_id is not null and {REPEATABLE_OLD}"
    )
    op.execute("alter table events drop constraint events_slot_fields_only_on_slot_events")
    op.execute("alter table events drop constraint events_type_check")
    op.execute(f"alter table events add constraint events_type_check check (type in ({OLD_TYPES}))")
    op.execute("alter table events drop column option_id")
    op.execute("alter table events drop column slot_type")
