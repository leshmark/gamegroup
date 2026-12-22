"""Single shared definition of the active next-play vote window.

The window used to live twice: a bare ``now − 14 days`` in
``routers/game/vote_service.py`` (per-game vote status, the Vote +/- toggle,
duplicate rejection, removal) and a session-aware
``max(now − 14 days, most recent logged game-night session)`` in
``routers/game_night/router.py`` (Requested-games table, voters list, vote
counts). Votes older than a logged game night therefore dropped out of the
table while ``GET /game/{id}/vote`` still reported them as the caller's —
surfaced 2026-12-22 as "voting for a new game replaced my earlier vote for a
different game" (no DB row was ever replaced; the old votes simply fell out of
the table's window while the quick-vote button kept showing them). Both sides
now call ``VoteWindow.active_cutoff`` so every surface agrees.

Style (owner rule 2026-12-07): no module-level functions — the cutoff helpers
are methods on ``VoteWindow``, constructed with the DatabaseService they read.
"""

from datetime import datetime, timedelta, timezone

from database_service import DatabaseService

VOTE_WINDOW_DAYS = 14  # Votes older than this are aged out


class VoteWindow:
    def __init__(self, db_service: DatabaseService):
        self.db_service = db_service

    def latest_session_column(self, column: str, game_group_id: str = None):
        """Return *column* from the most recent game night session in the group
        — the row with the greatest session_date, i.e. the same row
        _get_game_night_sessions would return first — or None when the group
        has no sessions.  A minimal read_table query: the cutoff helpers below
        need one date column, not the fully-enriched session payload (which
        runs per-session game-detail and username lookups)."""
        combined_filter = []
        if game_group_id is not None:
            combined_filter.append(
                {"col": "game_group_external_id", "op": "=", "val": game_group_id}
            )
        rows = self.db_service.read_table(
            table_name="game_night_sessions",
            filter_criteria=combined_filter,
            columns=[column],
            sort_by="session_date",
            sort_order="DESC",
            limit=1,
        )
        return rows[0].get(column) if rows else None

    def active_cutoff(self, game_group_id: str = None) -> datetime:
        """Return the oldest timestamp that still counts as an active vote:
        max(14 days ago, most recent game night session in the group)."""
        fourteen_days_ago = datetime.now(timezone.utc) - timedelta(days=VOTE_WINDOW_DAYS)
        latest_session_date = self.latest_session_column("created_at", game_group_id)
        if latest_session_date:
            if isinstance(latest_session_date, str):
                latest_session_date = datetime.fromisoformat(latest_session_date)
                if latest_session_date.tzinfo is None:
                    latest_session_date = latest_session_date.replace(tzinfo=timezone.utc)
            return max(fourteen_days_ago, latest_session_date)
        return fourteen_days_ago
