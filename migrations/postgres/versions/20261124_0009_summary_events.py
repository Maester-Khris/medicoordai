"""events: summary_shown and summary_link_tapped, with the summary kind and the tapped element id

Two event types for the situation summary. `summary_shown` is server-side and carries the closed
`summary_kind` ('verified' or 'fallback'); `summary_link_tapped` is posted by the client and
carries the closed `element_id` pattern (`^[0-9]{3}(\\.[0-9]+)?$`). Both can repeat within a
session, so the unique index that keeps one row per session and type is narrowed to leave them out
(same pattern as 0007). Message text is never stored.

Not additive for the running API: the insert in services/guest_store.py names the index
predicate in its `on conflict` clause, which changes here. Apply this together with the backend
that carries the matching statement, not ahead of it.

Revision ID: 0009
Revises: 0008
Create Date: 2026-11-24
"""
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

OLD_TYPES = (
    "'session_started', 'recommendation_shown', 'route_drawn', 'mode_changed', 'slot_asked', 'answer_tapped'"
)
NEW_TYPES = OLD_TYPES + ", 'summary_shown', 'summary_link_tapped'"
REPEATABLE_OLD = "type not in ('mode_changed', 'slot_asked', 'answer_tapped')"
REPEATABLE_NEW = (
    "type not in ('mode_changed', 'slot_asked', 'answer_tapped', 'summary_shown', 'summary_link_tapped')"
)


def upgrade() -> None:
    op.execute("alter table events add column summary_kind text null")
    op.execute(
        "alter table events add constraint events_summary_kind_check "
        "check (summary_kind in ('verified', 'fallback'))"
    )
    op.execute("alter table events add column element_id text null")
    op.execute(
        "alter table events add constraint events_element_id_check "
        "check (element_id ~ '^[0-9]{3}(\\.[0-9]+)?$')"
    )
    op.execute("alter table events drop constraint events_type_check")
    op.execute(f"alter table events add constraint events_type_check check (type in ({NEW_TYPES}))")
    op.execute(
        "alter table events add constraint events_summary_fields_only_on_summary_events "
        "check ((summary_kind is not null) = (type = 'summary_shown') "
        "and (element_id is not null) = (type = 'summary_link_tapped'))"
    )
    op.execute("drop index events_session_type_key")
    op.execute(
        "create unique index events_session_type_key on events (session_id, type) "
        f"where session_id is not null and {REPEATABLE_NEW}"
    )


def downgrade() -> None:
    # destructive on purpose: summary events cannot exist under the 0007/0008 constraints
    op.execute("delete from events where type in ('summary_shown', 'summary_link_tapped')")
    op.execute("drop index events_session_type_key")
    op.execute(
        "create unique index events_session_type_key on events (session_id, type) "
        f"where session_id is not null and {REPEATABLE_OLD}"
    )
    op.execute("alter table events drop constraint events_summary_fields_only_on_summary_events")
    op.execute("alter table events drop constraint events_type_check")
    op.execute(f"alter table events add constraint events_type_check check (type in ({OLD_TYPES}))")
    op.execute("alter table events drop column element_id")
    op.execute("alter table events drop column summary_kind")
