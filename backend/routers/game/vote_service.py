import logging
from datetime import datetime, timezone
from typing import Dict, Any
from database_service import DatabaseService

from ..vote_window import VoteWindow

logger = logging.getLogger(__name__)


class DuplicateVoteError(ValueError):
    """Raised when a user tries to add a vote they already hold within the
    active vote window (since the most recent logged game night, capped at
    14 days — see ``routers/vote_window.py``).  Subclasses ValueError so
    existing callers keep catching it; the router maps it to HTTP 409
    (conflict) instead of a generic 404."""


class VoteService:
    def __init__(self, db_service: DatabaseService):
        self.db_service = db_service
        # Shared with the game-night router: per-game status/toggle and the
        # Requested-games table must agree on which votes are active, or a
        # session-logged reset shows up as "my vote for another game got
        # replaced" in the quick-vote UI (bug report 2026-12-22).
        self.vote_window = VoteWindow(db_service)

    def vote_on_game(
        self, game_id: str, user_email: str, vote: bool, game_group_id: str
    ) -> Dict[str, Any]:
        """
        Record or remove a vote for a game.

        Votes age out with the shared active-vote window (since the most
        recent logged game-night session in the group, capped at 14 days).
        A user may cast a new vote for the same game once their previous
        vote has aged out. Only the most recent vote (within the window)
        can be removed.

        Args:
            game_id: The external (GUID7 UUID) id of the game to vote on
            user_email: The email of the user voting
            vote: True to add vote, False to remove vote
            game_group_id: External (GUID7 UUID) game group id the vote belongs
                to (the router always resolves it — omitted external ids fall
                back to the Default group)

        Returns:
            Dictionary with vote result information

        Raises:
            ValueError: If game not found or vote operation fails
        """
        games = self.db_service.read_table(
            "games",
            filter_criteria=[{"col": "external_id", "op": "=", "val": game_id}],
            limit=1,
        )
        if not games:
            raise ValueError(f"Game with external id {game_id} not found")

        if vote:
            return self._add_vote(game_id, user_email, game_group_id)
        else:
            return self._remove_vote(game_id, user_email, game_group_id)

    def _add_vote(self, game_id: str, user_email: str, game_group_id: str) -> Dict[str, Any]:
        """Record a vote, rejecting duplicates within the active window.

        ``game_votes`` now carries a UNIQUE(game_group_external_id, user_email,
        game_external_id) constraint (ERD note 4), so a user has at most one
        vote row per game.  A re-vote after the previous one aged out therefore
        *refreshes* the existing row (bumping created_at) instead of inserting a
        second one — upsert_records keys on
        (game_group_external_id, user_email, game_external_id) and updates in
        place when a row already exists.
        """
        cutoff = self.vote_window.active_cutoff(game_group_id)
        active_filter = [
            {"col": "game_external_id", "op": "=", "val": game_id},
            {"col": "user_email", "op": "=", "val": user_email},
            {"col": "game_group_external_id", "op": "=", "val": game_group_id},
            {"col": "created_at", "op": ">", "val": cutoff},
        ]
        active = self.db_service.read_table(
            "game_votes",
            filter_criteria=active_filter,
            limit=1,
        )
        if active:
            raise DuplicateVoteError(
                "You have already voted for this game in the current voting window"
            )

        # Match the UNIQUE(game_group_external_id, user_email, game_external_id)
        # index so a re-vote refreshes this group's row (and a vote in another
        # group gets its own row).
        key_fields = {
            "game_external_id": game_id,
            "user_email": user_email,
            "game_group_external_id": game_group_id,
        }
        update_fields = {"vote": 1, "created_at": datetime.now(timezone.utc)}
        successful_ids, errors = self.db_service.upsert_records(
            "game_votes", [(key_fields, update_fields)]
        )
        if errors:
            logger.error(f"Failed to record vote: {errors}")
            raise ValueError(f"Failed to record vote: {errors[0].get('error', 'Unknown error')}")
        vote_id = successful_ids[0]

        logger.info(f"User {user_email} voted on game {game_id}")
        return {
            "message": "Vote recorded successfully",
            # str(): strict response model can't take psycopg2's uuid.UUID
            # objects (jsonable_encoder used to stringify them for the wire).
            "vote_id": str(vote_id),
            "game_id": game_id,
            "voted": True,
        }

    def _remove_vote(self, game_id: str, user_email: str, game_group_id: str) -> Dict[str, Any]:
        """Remove the user's most recent active vote (within the active window)."""
        cutoff = self.vote_window.active_cutoff(game_group_id)
        active_filter = [
            {"col": "game_external_id", "op": "=", "val": game_id},
            {"col": "user_email", "op": "=", "val": user_email},
            {"col": "game_group_external_id", "op": "=", "val": game_group_id},
            {"col": "created_at", "op": ">", "val": cutoff},
        ]
        active = self.db_service.read_table(
            "game_votes",
            filter_criteria=active_filter,
            sort_by="created_at",
            sort_order="DESC",
            limit=1,
        )
        if not active:
            return {
                "message": "No active vote to remove",
                "game_id": game_id,
                "voted": False,
            }

        vote_id = active[0].get("external_id")
        successful_ids, errors = self.db_service.delete_records("game_votes", [vote_id])
        if errors:
            logger.error(f"Failed to delete vote: {errors}")
            raise ValueError(f"Failed to delete vote: {errors[0].get('error', 'Unknown error')}")

        logger.info(f"User {user_email} removed vote from game {game_id}")
        return {
            "message": "Vote removed successfully",
            "game_id": game_id,
            "voted": False,
        }

    def get_game_votes(
        self, game_id: str, user_email: str, game_group_id: str
    ) -> Dict[str, Any]:
        """
        Get vote information for a game.

        Only votes within the active window are counted (the same window the
        Requested-games table uses, so counts and the user's voted flag match
        the table).

        Args:
            game_id: The external (GUID7 UUID) id of the game
            user_email: Email used to check if this user has an active vote
            game_group_id: External (GUID7 UUID) game group id to scope the
                votes to (the router always resolves it)

        Returns:
            Dictionary with vote information

        Raises:
            ValueError: If game not found
        """
        games = self.db_service.read_table(
            "games",
            filter_criteria=[{"col": "external_id", "op": "=", "val": game_id}],
            limit=1,
        )
        if not games:
            raise ValueError(f"Game with external id {game_id} not found")

        cutoff = self.vote_window.active_cutoff(game_group_id)
        votes_filter = [
            {"col": "game_external_id", "op": "=", "val": game_id},
            {"col": "game_group_external_id", "op": "=", "val": game_group_id},
            {"col": "created_at", "op": ">", "val": cutoff},
        ]
        active_votes = self.db_service.read_table(
            "game_votes",
            filter_criteria=votes_filter,
            sort_by="created_at",
            sort_order="DESC",
        )

        total_votes = len(active_votes)
        user_has_voted = (
            any(v.get("user_email") == user_email for v in active_votes)
            if user_email
            else False
        )

        # Aggregate + caller's own state only — individual vote rows (which
        # carry every voter's email) are deliberately not exposed, matching
        # the /game-night/voters privacy intent ("only *that* a member voted").
        return {
            "game_id": game_id,
            "total_votes": total_votes,
            "user_has_voted": user_has_voted,
        }
