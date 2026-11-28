-- Funnel report query for external guest activity since a given UTC date.
-- Run read-only: PGOPTIONS='-c default_transaction_read_only=on' \
--   psql -X -v ON_ERROR_STOP=1 -v since=2026-11-30 -f backend/scripts/funnel_report.sql
-- Limits:
--   - a lookup that fails or finds nothing is not counted as started
--   - a desktop 911 tap opens a panel and does not prove a call
--   - clearing browser storage creates a new guest
--   - a chat counts as reached even if its tap came before the recommendation
--   - a lookup tap after midnight UTC is not matched to a lookup made before it

WITH since_utc AS (
    SELECT ((:'since'::date)::timestamp AT TIME ZONE 'UTC') AS ts
),
ext_events AS (
    SELECT
        e.guest_id,
        e.session_id,
        e.type,
        e.duration_ms,
        e.created_at,
        (e.created_at AT TIME ZONE 'UTC')::date AS day
    FROM events e
    JOIN guests g ON g.id = e.guest_id
    CROSS JOIN since_utc s
    WHERE NOT g.is_internal
      AND e.created_at >= s.ts
),
ext_feedback AS (
    SELECT
        f.thumb
    FROM feedback f
    JOIN guests g ON g.id = f.guest_id
    CROSS JOIN since_utc s
    WHERE NOT g.is_internal
      AND f.created_at >= s.ts
),
started_chats AS (
    SELECT DISTINCT session_id
    FROM ext_events
    WHERE type = 'session_started'
      AND session_id IS NOT NULL
),
-- No ordering rule between the recommendation and the tap: the database keeps only the first tap
-- of each type per session, so an early 911 tap would otherwise hide every later one.
reached_chats AS (
    SELECT sc.session_id
    FROM started_chats sc
    WHERE EXISTS (
        SELECT 1 FROM ext_events e
        WHERE e.session_id = sc.session_id AND e.type = 'recommendation_shown'
    )
      AND EXISTS (
        SELECT 1 FROM ext_events e
        WHERE e.session_id = sc.session_id AND e.type IN ('directions_tapped', 'call_911_tapped')
    )
),
started_lookups AS (
    SELECT
        guest_id,
        day,
        MIN(created_at) AS first_lookup_at
    FROM ext_events
    WHERE type = 'lookup_shown'
    GROUP BY guest_id, day
),
reached_lookups AS (
    SELECT DISTINCT
        sl.guest_id,
        sl.day
    FROM started_lookups sl
    JOIN ext_events e
      ON e.guest_id = sl.guest_id
     AND e.day = sl.day
    WHERE e.session_id IS NULL
      AND e.type IN ('directions_tapped', 'call_911_tapped')
      AND e.created_at >= sl.first_lookup_at
),
counts AS (
    SELECT
        (SELECT COUNT(*) FROM started_chats) AS chat_started,
        (SELECT COUNT(*) FROM reached_chats) AS chat_reached,
        (SELECT COUNT(*) FROM started_lookups) AS lookup_started,
        (SELECT COUNT(*) FROM reached_lookups) AS lookup_reached,
        (
            SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY duration_ms)
            FROM ext_events
            WHERE type = 'lookup_shown'
        ) AS median_lookup_ms,
        (
            SELECT COUNT(*)
            FROM ext_events
            WHERE type = 'lookup_shown'
        ) AS external_lookups,
        (
            SELECT COUNT(DISTINCT guest_id)
            FROM ext_events
            WHERE type = 'lookup_shown'
        ) AS external_lookup_guests,
        (
            SELECT COUNT(*)
            FROM ext_feedback
            WHERE thumb = 'up'
        ) AS thumbs_up,
        (
            SELECT COUNT(*)
            FROM ext_feedback
            WHERE thumb = 'down'
        ) AS thumbs_down
)
SELECT
    chat_started,
    chat_reached,
    lookup_started,
    lookup_reached,
    ROUND(
        (chat_reached + lookup_reached)::numeric
        / NULLIF(chat_started + lookup_started, 0),
        3
    ) AS sprint_metric,
    median_lookup_ms,
    external_lookups,
    external_lookup_guests,
    thumbs_up,
    thumbs_down
FROM counts;
