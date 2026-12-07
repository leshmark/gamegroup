"""Unit tests for ``frontend/vote_mixin.py`` — the three-request vote
toggle chain (GET status -> POST toggle -> GET refresh) and button state."""

from harness import Harness


class TestVoteToggle:
    PAGE = """
    <div id="votes">
      <button id="vote-btn" class="game-card-next-play-vote-btn" data-game-id="g-1">Vote +/- 3</button>
      <button id="novote-btn">Vote</button>
    </div>
    """

    def setup_method(self):
        self.h = Harness()
        self.h.setup(self.PAGE)
        from utils import Utils
        from vote_mixin import VoteMixin

        class Voter(VoteMixin):
            def __init__(self):
                self.utils = Utils()
                self.votes_changed_calls = 0

            def on_votes_changed(self):
                self.votes_changed_calls += 1

        self.voter = Voter()
        self.btn = self.h.get("#vote-btn")
        self.btn.bind("click", self.voter.toggle_vote)

    def click(self, selector="#vote-btn"):
        self.h.click(selector)

    def test_button_without_game_id_does_nothing(self):
        self.h.get("#novote-btn").bind("click", self.voter.toggle_vote)
        self.click("#novote-btn")
        assert self.h.requests == []

    def test_click_disables_button_and_starts_status_get(self):
        self.click()
        assert len(self.h.requests) == 1
        req = self.h.request(0)
        assert req.method == "GET"
        assert "/api/v1/game/g-1/vote" in req.url
        assert self.btn.disabled is True
        assert self.btn.textContent == "..."

    def test_no_group_selected_uses_bare_vote_url_and_payload(self):
        self.click()
        assert self.h.request(0).url.endswith("/api/v1/game/g-1/vote")
        self.h.respond(200, {"user_has_voted": False, "total_votes": 3})
        body = self.h.request_body_json(1)
        assert body == {"vote": True}

    def test_group_selected_appends_query_and_payload_key(self):
        self.h.set_group("grp-9")
        self.click()
        assert self.h.request(0).url.endswith("/api/v1/game/g-1/vote?game_group_id=grp-9")
        self.h.respond(200, {"user_has_voted": True, "total_votes": 3})
        assert self.h.request_body_json(1) == {"vote": False, "game_group_id": "grp-9"}

    def test_full_toggle_chain_updates_button(self):
        self.h.set_group("grp-9")
        self.click()
        self.h.respond(200, {"user_has_voted": False, "total_votes": 3})
        self.h.respond(200)
        self.h.respond(200, {"user_has_voted": True, "total_votes": 4})
        assert [r.method for r in self.h.requests] == ["GET", "POST", "GET"]
        assert self.btn.textContent == "Vote +/- 4"
        assert self.btn.classList.contains("voted")
        assert self.btn.disabled is False
        assert self.voter.votes_changed_calls == 1

    def test_401_on_status_get_alerts_and_restores(self):
        self.click()
        self.h.respond(401, {"detail": "Expired"})
        assert self.h.alerts() == ["Please log in to vote."]
        assert self.btn.textContent == "Vote +/- 3"
        assert self.btn.disabled is False
        assert len(self.h.requests) == 1

    def test_post_failure_alerts_and_restores(self):
        self.click()
        self.h.respond(200, {"user_has_voted": False, "total_votes": 3})
        self.h.respond(500)
        assert self.h.alerts() == ["Failed to update vote. Status: 500"]
        assert self.btn.textContent == "Vote +/- 3"
        assert not self.btn.classList.contains("voted")

    def test_refresh_failure_alerts(self):
        self.click()
        self.h.respond(200, {"user_has_voted": False, "total_votes": 3})
        self.h.respond(200)
        self.h.respond(502)
        assert self.h.alerts() == ["Failed to refresh vote count. Status: 502"]
        assert self.btn.textContent == "Vote +/- 3"

    def test_update_button_removes_voted_when_user_unvoted(self):
        self.btn.classList.add("voted")
        self.voter._update_vote_button(self.btn, 0, False)
        assert self.btn.textContent == "Vote +/- 0"
        assert not self.btn.classList.contains("voted")
