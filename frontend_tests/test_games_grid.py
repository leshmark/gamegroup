"""Unit tests for ``frontend/games_grid.py`` — loading/search/sort/pagination
and the card action handlers (flip, delete, favorite)."""

import json

from fake_browser import FakeEvent
from harness import FakeUser, Harness

GAMES_PAGE = """
<div id="games-grid-container">
  <input id="games-search-input">
  <div id="sort-rows-container"></div>
  <button id="add-sort-btn">Add sort</button>
  <div id="games-pagination-top"></div>
  <div id="games-count-text"></div>
  <div id="games-grid"></div>
  <div id="games-pagination-bottom"></div>
  <div id="games-grid-message" class="message"></div>
</div>
"""


class TestGamesGrid:
    FULL_USER = ["is_viewer", "is_contributor", "is_admin", "is_groups_admin"]

    @staticmethod
    def game_dict(**overrides):
        game = {
            "external_id": "g-1",
            "title": "El Dorado",
            "owner": "Ada",
            "min_players": 2,
            "max_players": 4,
        }
        game.update(overrides)
        return game

    def setup_method(self):
        self.h = Harness()
        self.h.setup(GAMES_PAGE)
        from games_grid import GamesGrid

        self.user = FakeUser(authorizations=self.FULL_USER)
        self.grid = GamesGrid(current_user=self.user)

    def load(self, games, total=None):
        """load_games(1) plus the two canned responses (games, then counts)."""
        self.grid.load_games(1)
        self.h.respond(
            200,
            {"games": games, "total": total if total is not None else len(games)},
            index=0,
        )
        if games:
            self.h.respond(200, {"vote_counts": {}}, index=1)

    # -- URL building (pure) ---------------------------------------------------

    def test_build_games_url_defaults(self):
        assert (
            self.grid._build_games_url(0)
            == "http://api.test/api/v1/game?limit=20&offset=0&sort_by=title&sort_order=ASC"
        )

    def test_build_games_url_search_and_group(self):
        self.grid.search_query = "el dorado"
        self.grid.sort_list = [
            {"field": "title", "order": "ASC"},
            {"field": "created_at", "order": "DESC"},
        ]
        self.h.set_group("grp-9")
        assert self.grid._build_games_url(20) == (
            "http://api.test/api/v1/game?limit=20&offset=20"
            "&sort_by=title,created_at&sort_order=ASC,DESC"
            "&search=el%20dorado&game_group_id=grp-9"
        )

    # -- load_games ---------------------------------------------------------------

    def test_load_shows_loading_then_requests(self):
        self.grid.load_games(1)
        assert "Loading games..." in self.h.get("#games-grid").innerHTML
        req = self.h.request(0)
        assert req.method == "GET"
        assert req.url == self.grid._build_games_url(0)
        assert req.headers["Authorization"] == "Bearer "

    def test_load_augments_cards_with_live_vote_counts(self):
        self.grid.load_games(1)
        self.h.respond(200, {"games": [self.game_dict()], "total": 1}, index=0)
        counts_req = self.h.request(1)
        assert counts_req.url.startswith(
            "http://api.test/api/v1/game-night/vote-counts?game_ids=g-1"
        )
        self.h.respond(200, {"vote_counts": {"g-1": 3}}, index=1)
        assert "Vote +/- 3" in self.h.get("#games-grid").innerHTML
        assert self.h.text("#games-count-text") == "Showing 1-1 of 1 games"
        # Scroll-to-top fires after a normal load.
        assert self.h.window.scrolls[-1][0][0] == {"top": 0, "behavior": "smooth"}

    def test_empty_library_renders_message_and_skips_scroll(self):
        self.grid.load_games(1)
        self.h.respond(200, {"games": [], "total": 0}, index=0)
        assert "No games found in the library yet." in self.h.get("#games-grid").innerHTML
        assert len(self.h.requests) == 1  # no vote-counts fetch
        assert self.h.window.scrolls == []  # early return skips scrollTo
        assert self.h.text("#games-count-text") == "Showing 0-0 of 0 games"

    def test_non_200_red_error(self):
        self.grid.load_games(1)
        self.h.respond(500, index=0)
        assert "Failed to load games. Status: 500" in self.h.get("#games-grid").innerHTML
        assert "color: #e74c3c" in self.h.get("#games-grid").innerHTML

    def test_vote_counts_bad_json_falls_back_to_zero(self):
        self.grid.load_games(1)
        self.h.respond(200, {"games": [self.game_dict()], "total": 1}, index=0)
        self.h.respond(200, text="not json", index=1)
        assert "Vote +/- 0" in self.h.get("#games-grid").innerHTML

    def test_vote_counts_failure_keeps_games_payload_counts(self):
        self.grid.load_games(1)
        self.h.respond(200, {"games": [self.game_dict(next_play_vote_count=7)], "total": 1}, index=0)
        self.h.respond(500, index=1)
        assert "Vote +/- 7" in self.h.get("#games-grid").innerHTML

    # -- search debounce ------------------------------------------------------------

    def test_search_debounces_one_second_then_loads_without_scroll(self):
        self.h.set_value("#games-search-input", "  el dorado  ")
        self.h.input("#games-search-input")
        assert self.h.requests == []  # debounced, nothing yet
        assert len(self.h.timer.timeouts) == 1
        assert self.h.timer.timeouts[0][1] == 1000
        self.h.set_value("#games-search-input", "pandemic")
        self.h.input("#games-search-input")
        assert len(self.h.timer.timeouts) == 1  # previous timer cleared
        self.h.fire_timeouts()
        assert self.grid.search_query == "pandemic"  # stripped
        assert "&search=pandemic" in self.h.request(0).url
        self.h.respond(200, {"games": [], "total": 0}, index=0)
        assert self.h.window.scrolls == []  # in-place update keeps scroll position

    # -- sort controls -----------------------------------------------------------------

    def test_initial_sort_row_no_remove_button(self):
        rows = self.h.all(".sort-row")
        assert len(rows) == 1
        assert self.h.value(".sort-field-select") == "title"
        assert self.h.all(".sort-remove-btn") == []

    def test_add_sort_row_and_change_field_uses_default_order(self):
        self.h.click("#add-sort-btn")
        assert len(self.h.all(".sort-row")) == 2
        assert len(self.h.all(".sort-remove-btn")) == 2
        # Change the second row to a field with a DESC default.
        second = self.h.all(".sort-field-select")[1]
        second.value = "created_at"
        self.h.fire(second, "change")
        assert self.grid.sort_list[1] == {"field": "created_at", "order": "DESC"}
        self.h.respond(200, {"games": [], "total": 0}, index=0)
        assert "&sort_by=title,created_at&sort_order=ASC,DESC" in self.h.request(0).url

    def test_direction_toggle_flips_icon_and_reloads(self):
        btn = self.h.get(".sort-direction-btn")
        self.h.click(".sort-direction-btn")
        assert self.grid.sort_list[0]["order"] == "DESC"
        assert btn.textContent == "▼"
        self.h.respond(200, {"games": [], "total": 0}, index=0)
        assert "sort_order=DESC" in self.h.request(0).url

    def test_remove_sort_requires_more_than_one_row(self):
        self.grid.handle_remove_sort(FakeEvent(target=self.h.get(".sort-direction-btn")))
        assert len(self.grid.sort_list) == 1
        assert self.h.requests == []  # silent no-op

        self.h.click("#add-sort-btn")
        self.h.click(".sort-remove-btn")
        assert len(self.grid.sort_list) == 1
        self.h.respond(200, {"games": [], "total": 0}, index=0)
        assert len(self.h.requests) == 1

    # -- pagination -----------------------------------------------------------------------

    def test_pagination_shape_first_page(self):
        self.load([self.game_dict()], total=45)
        top = self.h.get("#games-pagination-top").innerHTML
        assert 'data-page="0"' in top and "disabled" in top  # Prev disabled on page 1
        assert '<button class="pagination-btn active" data-page="1">1</button>' in top
        assert ">2<" in top and ">3<" in top and ">4<" not in top
        assert "disabled" not in top.split("Next →")[0].split("<button")[-1]

    def test_pagination_ellipsis_for_far_pages(self):
        self.load([self.game_dict()], total=25)  # 2 pages? no: 25/20 -> 2 pages
        # Jump via URL check instead: render 10 pages directly.
        self.grid.render_pagination(10, 5, self.h.get("#games-pagination-top"))
        html = self.h.get("#games-pagination-top").innerHTML
        assert '<span class="pagination-info">...</span>' in html
        assert 'data-page="1"' in html and 'data-page="10"' in html
        assert 'data-page="2"' not in html  # outside the ±2 window around page 5
        assert 'data-page="9"' not in html

    def test_disabled_pagination_button_ignores_clicks(self):
        self.load([self.game_dict()], total=45)
        prev_btn = self.h.all("#games-pagination-top .pagination-btn")[0]
        assert prev_btn.disabled is True
        self.h.fire(prev_btn, "click")
        assert len(self.h.requests) == 2  # nothing new fired

    def test_pagination_click_reloads_page_and_binds_both_containers(self):
        self.load([self.game_dict()], total=45)
        top_page2 = [
            b
            for b in self.h.all("#games-pagination-top .pagination-btn")
            if b.getAttribute("data-page") == "2"
        ][0]
        bottom_page2 = [
            b
            for b in self.h.all("#games-pagination-bottom .pagination-btn")
            if b.getAttribute("data-page") == "2"
        ][0]
        # Quirk pin: render_pagination binds document.select(".pagination-btn")
        # GLOBALLY, so the top container's buttons (rendered first) carry the
        # click handler twice by the time the bottom container is rendered.
        assert len(top_page2.handlers_for("click")) == 2
        assert len(bottom_page2.handlers_for("click")) == 1
        self.h.fire(bottom_page2, "click")
        assert len(self.h.requests) == 3
        assert "offset=20" in self.h.request(2).url

    # -- card flip ---------------------------------------------------------------------------

    def test_card_flip_toggles_class_but_buttons_and_links_bail(self):
        self.load([self.game_dict()], total=1)
        card = self.h.get(".game-card")
        title = self.h.get(".game-card-title")
        self.h.fire(card, "click", target=title, current_target=card)
        assert card.classList.contains("flipped")
        self.h.fire(card, "click", target=title, current_target=card)
        assert not card.classList.contains("flipped")

        vote_btn = self.h.get(".game-card-next-play-vote-btn")
        self.h.fire(card, "click", target=vote_btn, current_target=card)
        assert not card.classList.contains("flipped")  # BUTTON target bails

    # -- delete_game ----------------------------------------------------------------------------

    def test_delete_requires_confirmation(self):
        self.load([self.game_dict()], total=1)
        self.h.window.confirms = [False]
        btn = self.h.get(".game-card-delete-btn")
        self.h.fire(btn, "click")
        assert self.h.window.confirm_messages == ["Are you sure you want to delete this game?"]
        assert len(self.h.requests) == 2  # games + counts only

    def test_delete_success_reloads_current_page(self):
        self.load([self.game_dict()], total=1)
        btn = self.h.get(".game-card-delete-btn")
        self.h.fire(btn, "click")
        req = self.h.request(2)
        assert req.method == "DELETE"
        assert req.url.endswith("/api/v1/game/g-1")
        self.h.respond(200, index=2)
        assert self.h.text("#games-grid-message") == "Game deleted successfully"
        assert len(self.h.requests) == 4  # + reload of page 1
        assert "offset=0" in self.h.request(3).url

    def test_delete_failure_notifies_with_status(self):
        self.load([self.game_dict()], total=1)
        self.h.fire(self.h.get(".game-card-delete-btn"), "click")
        self.h.respond(403, index=2)
        assert self.h.text("#games-grid-message") == "Failed to delete game. Status: 403"

    # -- toggle_favorite ---------------------------------------------------------------------------

    def make_fav_button(self, favorited_by=None):
        payload = json.dumps(favorited_by or [])
        self.h.get("#games-grid").innerHTML = (
            f'<button id="fav-btn" class="game-card-favorite-btn" data-game-id="g-1" '
            f"data-favorited-by='{payload}'>Favorite \U0001f90d</button>"
        )

    def test_favorite_toggle_round_trip(self):
        self.make_fav_button([])
        btn = self.h.get("#fav-btn")
        btn.bind("click", self.grid.toggle_favorite)
        self.h.click("#fav-btn")
        assert btn.textContent == "..."
        assert btn.disabled is True
        req = self.h.request(0)
        assert req.method == "POST" and req.url.endswith("/api/v1/game")
        # Username-keyed round trip (owner rule 2026-12-29): the grid toggles
        # the current user's username in the username-keyed favorited_by list.
        assert self.h.request_body_json(0) == {
            "game_id": "g-1",
            "favorited_by": ["Test User"],
        }
        self.h.respond(200)
        assert btn.textContent == "Favorite ❤️"
        assert json.loads(btn.getAttribute("data-favorited-by")) == ["Test User"]
        # Second click unfavorites.
        self.h.click("#fav-btn")
        assert self.h.request_body_json(1)["favorited_by"] == []
        self.h.respond(200)
        assert btn.textContent == "Favorite 🤍"

    def test_favorite_without_username_notifies(self):
        self.grid.current_user = FakeUser(info={"email": "no-user@example.com", "authorizations": ["is_contributor"]})
        self.make_fav_button([])
        btn = self.h.get("#fav-btn")
        btn.bind("click", self.grid.toggle_favorite)
        self.h.click("#fav-btn")
        assert self.h.requests == []
        assert self.h.text("#games-grid-message") == "Please log in to favorite games"
        assert btn.textContent == "Favorite 🤍"
        assert btn.disabled is False

    def test_favorite_failure_restores_button_and_shows_detail(self):
        self.make_fav_button([])
        btn = self.h.get("#fav-btn")
        btn.bind("click", self.grid.toggle_favorite)
        self.h.click("#fav-btn")
        self.h.respond(500, {"detail": "boom"})
        assert btn.textContent == "Favorite 🤍"
        assert btn.disabled is False
        assert self.h.text("#games-grid-message") == (
            "Failed to update favorite. Status: 500. Error: boom"
        )

    def test_favorite_malformed_data_attr_treated_as_empty(self):
        self.h.doc.set_html(
            '<button id="fav-btn" data-game-id="g-1" data-favorited-by="not-json">Fav</button>'
        )
        btn = self.h.get("#fav-btn")
        self.grid.toggle_favorite(FakeEvent(target=btn))
        assert self.h.request_body_json(0)["favorited_by"] == ["Test User"]
