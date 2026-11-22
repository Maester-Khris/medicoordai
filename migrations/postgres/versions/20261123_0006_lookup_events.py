"""lookup_events: one row per public address lookup, no query text

Counts how the address lookup is used (outcome per day and per salted daily caller hash) so the
daily credit cap and per-IP limit can be tuned from data. There is no guest or session here: the
route is public. Nothing in the table identifies a person or an address.

Additive: the running API does not touch this table until the lookup route is deployed.

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-23
"""
import os
import re

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

_NAME = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
OUTCOMES = "'resolved', 'cache_hit', 'not_found', 'busy', 'daily_cap'"


def _role(var: str) -> str:
    name = os.environ.get(var, "").strip()
    if not _NAME.match(name):
        raise RuntimeError(f"{var} must be set to a lower-case role name (got {name!r})")
    return name


def upgrade() -> None:
    app = _role("DEMO_APP_ROLE")
    op.execute(
        f"""
        create table lookup_events (
            id         bigint generated always as identity primary key,
            day        date not null,
            caller     text not null,
            outcome    text not null check (outcome in ({OUTCOMES})),
            created_at timestamptz not null default now()
        )
        """
    )
    op.execute("create index lookup_events_day_idx on lookup_events (day)")
    op.execute("revoke all on lookup_events from public")
    op.execute(f"grant select, insert on lookup_events to {app}")
    op.execute("alter table lookup_events enable row level security")
    op.execute(f"create policy lookup_events_app_select on lookup_events for select to {app} using (true)")
    op.execute(f"create policy lookup_events_app_insert on lookup_events for insert to {app} with check (true)")


def downgrade() -> None:
    op.execute("drop table lookup_events")
