"""Unit tests for ``frontend/game_library_updater.py`` — the BGG refresh
button: fetch scoped game list, per-game POST chain with 10 s gaps,
and the results render."""

import json
from urllib.parse import quote

from harness import Harness

UPDATER_PAGE = """
<div id="refresh-game-data-panel">
  <button id="refresh-game-data-btn">Refresh Game Data</button>
  <input id="refresh-use-cached-info" type="checkbox">
  <div id="refresh-game-data-status"></div>
  <div id="refresh-game-data-results"></div>
</div>
"""

FILTER = "bgg_link IS NOT NULL AND bgg_link != ''"
# FakeWindow.encodeURIComponent mirrors urllib.parse.quote(safe="").
ENCODED_FILTER = quote(FILTER, safe="")
FETCH_URL = f"http://api.test/api/v1/game?limit=1000&filter_criteria={ENCODED_FILTER}"


class TestGameLibraryUpdater:
    def setup_method(self):
        self.h = Harness()
        self.h.setup(UPDATER_PAGE)
        from game_library_updater import GameLibraryUpdater

        self.updater = GameLibraryUpdater()

    @staticmethod
    def game(**overrides):
        game = {
            "external_id": "g-1",
            "title": "El Dorado",
            "owner": "Ada",
            "bgg_link": "https://boardgamegeek.com/boardgame/1",
        }
        game.update(overrides)
        return game

    def start(self):
        """Click the refresh button and let the games fetch land."""
        self.h.click("#refresh-game-data-btn")

    def start_with(self, games):
        self.start()
        self.h.respond(200, {"games": games, "total": len(games)}, index=0)

    # -- kick-off -------------------------------------------------------------

    def test_click_locks_button_and_fetches_filtered_games(self):
        self.start()
        btn = self.h.get("#refresh-game-data-btn")
        assert btn.disabled is True
        assert btn.text == "Updating..."
        status = self.h.get("#refresh-game-data-status")
        assert "Fetching all games from database..." in status.text
        assert status.className == "message info"
        req = self.h.request(0)
        assert req.method == "GET"
        assert req.url == FETCH_URL  # no group suffix when none selected
        assert req.headers["Authorization"] == "Bearer "

    def test_fetch_scopes_to_nav_selected_group(self):
        self.h.set_group("grp-9")
        self.h.set_token("jwt-1")
        self.start()
        assert self.h.request(0).url == f"{FETCH_URL}&game_group_id=grp-9"
        assert self.h.request(0).headers["Authorization"] == "Bearer jwt-1"

    # -- fetch failures / empty list ---------------------------------------------

    def test_fetch_failure_detail_or_unknown(self):
        self.start()
        self.h.respond(500, {"detail": "boom"}, index=0)
        status = self.h.get("#refresh-game-data-status")
        assert "Failed to fetch games: boom" in status.text
        assert status.className == "message error"
        btn = self.h.get("#refresh-game-data-btn")
        assert btn.disabled is False and btn.text == "Refresh Game Data"

        self.start()
        self.h.respond(400, text="not json", index=1)
        assert "Failed to fetch games: Unknown error" in self.h.get(
            "#refresh-game-data-status"
        ).text

    def test_no_games_with_bgg_link_stops_early(self):
        self.start()
        self.h.respond(200, {"games": [], "total": 0}, index=0)
        status = self.h.get("#refresh-game-data-status")
        assert "No games with a BGG link found in the database." in status.text
        assert status.className == "message info"
        assert len(self.h.requests) == 1  # no per-game POSTs
        btn = self.h.get("#refresh-game-data-btn")
        assert btn.disabled is False and btn.text == "Refresh Game Data"

    # -- per-game POST chain ----------------------------------------------------------

    def test_second_game_waits_for_10_second_timer(self):
        self.start_with([self.game(), self.game(external_id="g-2", title="Cuba", bgg_link="https://boardgamegeek.com/boardgame/2")])
        assert "Processing game 1/2: El Dorado..." in self.h.get("#refresh-game-data-status").text
        req = self.h.request(1)
        assert req.method == "POST"
        assert req.url.endswith("/api/v1/game/action/add-game-by-bgg-link")
        assert req.headers["Content-Type"] == "application/json"
        assert self.h.request_body_json(1) == {
            "bgg_url": "https://boardgamegeek.com/boardgame/1",
            "owner": "Ada",
            "use_cached_info": False,
        }
        self.h.respond(200, index=1)
        # Exactly one pending 10 s timer; the second POST has NOT fired yet.
        assert len(self.h.timer.timeouts) == 1
        assert self.h.timer.timeouts[0][1] == 10000
        assert len(self.h.requests) == 2

        self.h.fire_timeouts()
        assert "Processing game 2/2: Cuba..." in self.h.get("#refresh-game-data-status").text
        assert self.h.request_body_json(2)["bgg_url"] == "https://boardgamegeek.com/boardgame/2"
        self.h.respond(200, index=2)
        # Last game chains DIRECTLY — no further timers.
        assert self.h.timer.timeouts == []

        status = self.h.get("#refresh-game-data-status")
        assert "Refresh Complete" in status.text
        assert "Total games processed: 2" in status.text
        assert status.className == "message success"
        results = self.h.get("#refresh-game-data-results").text
        assert "El Dorado" in results and "Cuba" in results
        assert results.count("✓") == 2  # ✓
        assert "Game data refreshed successfully" in results
        btn = self.h.get("#refresh-game-data-btn")
        assert btn.disabled is False and btn.text == "Refresh Game Data"

    def test_last_game_chains_without_timer(self):
        self.start_with([self.game()])
        self.h.respond(200, index=1)
        assert self.h.timer.timeouts == []  # index == total-1 → direct call
        assert "Total games processed: 1" in self.h.get("#refresh-game-data-status").text
        assert "Successfully updated" in self.h.get("#refresh-game-data-status").text

    def test_use_cached_checkbox_flows_into_every_body(self):
        self.h.set_checked("#refresh-use-cached-info")
        self.start_with([self.game(), self.game(external_id="g-2")])
        self.h.respond(200, index=1)
        self.h.fire_timeouts()
        assert self.h.request_body_json(1)["use_cached_info"] is True
        assert self.h.request_body_json(2)["use_cached_info"] is True

    def test_failed_game_row_carries_detail(self):
        self.start_with([self.game()])
        self.h.respond(500, {"detail": "bgg down"}, index=1)
        status = self.h.get("#refresh-game-data-status").text
        assert "Failed:" in status
        results = self.h.get("#refresh-game-data-results").text
        assert "✗" in results  # ✗
        assert "Error: bgg down" in results
        assert "El Dorado" in results and "(ID: g-1)" in results

    def test_failed_game_unparseable_body_says_unknown_error(self):
        self.start_with([self.game()])
        self.h.respond(502, text="gateway", index=1)
        assert "Error: Unknown error" in self.h.get("#refresh-game-data-results").text
