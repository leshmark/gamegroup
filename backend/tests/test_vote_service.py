"""Unit tests for VoteService: the 14-day next-play vote window,
duplicate rejection, removal, and aggregates."""

from datetime import datetime, timedelta, timezone

import pytest

from harness import Dataset, Emails, FakeDatabaseService, Ids
from routers.game.vote_service import DuplicateVoteError, VoteService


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
