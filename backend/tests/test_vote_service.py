"""Unit tests for VoteService: the shared session-aware next-play vote window
(max(14 days ago, most recent logged game-night session) — see
routers/vote_window.py), duplicate rejection, removal, and aggregates.

The seeded Dataset has one DEFAULT_GROUP session (SESSION_1) whose created_at
is 1 day ago, so the active window in DEFAULT_GROUP is the last 24 hours —
which is how the "my vote for another game got replaced" bug (2026-12-22)
becomes testable: a 3-day-old vote is inside the old bare 14-day window but
outside the session-aware one."""

from datetime import datetime, timedelta, timezone

import pytest

from harness import Dataset, Emails, FakeDatabaseService, Ids
from routers.game.vote_service import DuplicateVoteError, VoteService
from routers.vote_window import VoteWindow


class TestVoteService:
    def setup_method(self):
        self.fake = FakeDatabaseService()
        Dataset.build(self.fake)
        self.service = VoteService(self.fake)

    def test_add_vote_returns_vote_id(self):
        result = self.service.vote_on_game(
            Ids.GAME_ELDORADO, Emails.VIEWER, True, Ids.DEFAULT_GROUP
        )
        assert result["voted"] is True
        assert result["vote_id"]
        assert result["game_id"] == Ids.GAME_ELDORADO
        row = next(
            r
            for r in self.fake.rows("game_votes")
            if r["user_email"] == Emails.VIEWER and r["game_external_id"] == Ids.GAME_ELDORADO
        )
        assert row["game_group_external_id"] == Ids.DEFAULT_GROUP

    def test_duplicate_vote_rejected(self):
        # VOTE_ADMIN (seeded, recent) already covers ADMIN on GAME_CAT.
        with pytest.raises(DuplicateVoteError):
            self.service.vote_on_game(
                Ids.GAME_CAT, Emails.ADMIN, True, Ids.DEFAULT_GROUP
            )

    def test_aged_out_vote_can_be_cast_again(self):
        # VOTE_OLD is 30 days old (outside the 14-day window) and lives in
        # OTHER_GROUP; adding a vote there refreshes rather than duplicates.
        before = len(self.fake.rows("game_votes"))
        result = self.service.vote_on_game(
            Ids.GAME_ELDORADO, Emails.ADMIN, True, Ids.OTHER_GROUP
        )
        assert result["voted"] is True
        assert len(self.fake.rows("game_votes")) == before  # refreshed in place

    def test_unknown_game_raises(self):
        with pytest.raises(ValueError, match="not found"):
            self.service.vote_on_game(
                "00000000-0000-4000-8000-000000000999",
                Emails.VIEWER,
                True,
                Ids.DEFAULT_GROUP,
            )

    def test_remove_active_vote(self):
        result = self.service.vote_on_game(
            Ids.GAME_CAT, Emails.ADMIN, False, Ids.DEFAULT_GROUP
        )
        assert result["voted"] is False
        remaining = [
            r for r in self.fake.rows("game_votes") if r["external_id"] == Ids.VOTE_ADMIN
        ]
        assert not remaining

    def test_remove_with_no_active_vote(self):
        result = self.service.vote_on_game(
            Ids.GAME_ELDORADO, Emails.VIEWER, False, Ids.DEFAULT_GROUP
        )
        assert result["voted"] is False
        assert "vote_id" not in result

    def test_remove_ignores_aged_out_vote(self):
        # The 30-day-old vote is outside the window: not "active" to remove.
        result = self.service.vote_on_game(
            Ids.GAME_ELDORADO, Emails.ADMIN, False, Ids.OTHER_GROUP
        )
        assert result["voted"] is False
        assert any(r["external_id"] == Ids.VOTE_OLD for r in self.fake.rows("game_votes"))

    def test_get_game_votes_aggregates(self):
        status = self.service.get_game_votes(
            Ids.GAME_CAT, Emails.VIEWER, Ids.DEFAULT_GROUP
        )
        assert status["total_votes"] == 2  # ADMIN + OWNER, both recent
        assert status["user_has_voted"] is False

    def test_get_game_votes_user_flag(self):
        status = self.service.get_game_votes(
            Ids.GAME_CAT, Emails.ADMIN, Ids.DEFAULT_GROUP
        )
        assert status["user_has_voted"] is True

    def test_get_game_votes_excludes_aged_out(self):
        status = self.service.get_game_votes(
            Ids.GAME_ELDORADO, Emails.ADMIN, Ids.OTHER_GROUP
        )
        assert status["total_votes"] == 0

    def test_get_game_votes_unknown_game(self):
        with pytest.raises(ValueError, match="not found"):
            self.service.get_game_votes(
                "00000000-0000-4000-8000-000000000999",
                Emails.VIEWER,
                Ids.DEFAULT_GROUP,
            )

    # --- session-aware window (regression: bug report 2026-12-22) -----------
    #
    # Before the fix the quick-vote side used a bare now-14d window while the
    # Requested-games table used max(now-14d, last session).  A 3-day-old vote
    # in DEFAULT_GROUP sits inside the old window but outside the session-aware
    # one (SESSION_1 was logged 1 day ago), which is exactly the mismatch that
    # made the button look like it "replaced" a vote on another game.

    def _seed_pre_session_vote(self):
        """VIEWER's vote for GAME_CAT, cast 3 days ago — before the game
        night logged yesterday, so the table treats it as consumed."""
        self.fake.rows("game_votes").append(
            {
                "external_id": "00000000-0000-4000-8000-000000000301",
                "game_external_id": Ids.GAME_CAT,
                "user_email": Emails.VIEWER,
                "game_group_external_id": Ids.DEFAULT_GROUP,
                "vote": 1,
                "created_at": datetime.now(timezone.utc) - timedelta(days=3),
            }
        )

    def test_status_treats_pre_session_vote_as_gone(self):
        self._seed_pre_session_vote()
        status = self.service.get_game_votes(
            Ids.GAME_CAT, Emails.VIEWER, Ids.DEFAULT_GROUP
        )
        assert status["user_has_voted"] is False
        assert status["total_votes"] == 2  # only the two post-session votes

    def test_revote_after_session_refreshes_in_place(self):
        # The toggle flow: status shows un-voted, Vote +/- must add cleanly —
        # no DuplicateVoteError from the stale (out-of-window) row.
        self._seed_pre_session_vote()
        before = len(self.fake.rows("game_votes"))
        result = self.service.vote_on_game(
            Ids.GAME_CAT, Emails.VIEWER, True, Ids.DEFAULT_GROUP
        )
        assert result["voted"] is True
        assert len(self.fake.rows("game_votes")) == before  # refreshed, not added
        status = self.service.get_game_votes(
            Ids.GAME_CAT, Emails.VIEWER, Ids.DEFAULT_GROUP
        )
        assert status["user_has_voted"] is True
        assert status["total_votes"] == 3

    def test_remove_skips_pre_session_vote(self):
        # Clicking remove must not delete the row the table already stopped
        # counting, and must not report it as removed.
        self._seed_pre_session_vote()
        result = self.service.vote_on_game(
            Ids.GAME_CAT, Emails.VIEWER, False, Ids.DEFAULT_GROUP
        )
        assert result["voted"] is False
        assert "No active vote" in result["message"]
        assert any(
            r["external_id"] == "00000000-0000-4000-8000-000000000301"
            for r in self.fake.rows("game_votes")
        )


class TestVoteWindow:
    """The shared cutoff both routers now read from."""

    def setup_method(self):
        self.fake = FakeDatabaseService()
        Dataset.build(self.fake)
        self.window = VoteWindow(self.fake)

    def test_cutoff_follows_latest_session(self):
        # DEFAULT_GROUP has SESSION_1 created 1 day ago — newer than
        # 14 days ago, so it wins.
        cutoff = self.window.active_cutoff(Ids.DEFAULT_GROUP)
        assert cutoff > datetime.now(timezone.utc) - timedelta(days=14)
        assert cutoff <= datetime.now(timezone.utc) - timedelta(hours=23)

    def test_cutoff_falls_back_to_14_days_without_session(self):
        # OTHER_GROUP has no sessions: bare 14-day window (as the seeded
        # 30-day-old VOTE_OLD test above relies on).
        cutoff = self.window.active_cutoff(Ids.OTHER_GROUP)
        assert cutoff <= datetime.now(timezone.utc) - timedelta(days=13, hours=23)
        assert cutoff >= datetime.now(timezone.utc) - timedelta(days=14, seconds=5)

    def test_cutoff_is_group_scoped(self):
        assert self.window.active_cutoff(Ids.DEFAULT_GROUP) > self.window.active_cutoff(
            Ids.OTHER_GROUP
        )
