"""Unit tests for ``frontend/games_library.py`` — the three contributor
entry forms (manual add, BGG add, CSV upload): show/hide, validation, and
request/response state machines."""

import pytest
from harness import Harness


class StubGrid:
    def __init__(self):
        self.current_page = 3
        self.reloads = []

    def load_games(self, page=None):
        self.reloads.append(page)


class TestGamesLibrary:
    def setup_method(self):
        self.h = Harness()
        self.h.setup()
        from games_library import GamesLibrary

        self.grid = StubGrid()
        self.library = GamesLibrary(self.grid)

    # -- show/hide toggles ------------------------------------------------------

    def test_add_game_button_shows_form_then_cancel_restores(self):
        self.h.click("#add-game-btn")
        assert self.h.get("#add-game-form") is not None
        assert self.h.style("#add-game-btn") == "none"
        self.h.click("#cancel-add-game")
        assert self.h.get("#add-game-form") is None
        assert self.h.style("#add-game-btn") == ""

    def test_bgg_and_csv_toggles(self):
        self.h.click("#add-game-by-bgg-btn")
        assert self.h.get("#add-game-by-bgg-form") is not None
        assert self.h.style("#add-game-by-bgg-btn") == "none"
        self.h.click("#cancel-add-game-by-bgg")
        assert self.h.style("#add-game-by-bgg-btn") == ""

        self.h.click("#upload-csv-btn")
        assert self.h.get("#csv-upload-form") is not None
        assert self.h.style("#upload-csv-btn") == "none"
        self.h.click("#cancel-csv-upload")
        assert self.h.style("#upload-csv-btn") == ""

    # -- manual add ---------------------------------------------------------------

    def open_add_form(self):
        self.h.click("#add-game-btn")
        self._answer_owners()

    def open_bgg_form(self):
        self.h.click("#add-game-by-bgg-btn")
        self._answer_owners()

    def _answer_owners(self):
        # Opening an add form GETs the group members for the owner dropdown;
        # answer it and clear the queue so the form's own request stays at
        # index 0 for the assertions below.
        members = {"members": [{"username": "Ada"}]}
        self.h.respond(200, members, index=0)
        self.h.ajax.reset()

    def test_refresh_refills_open_form_for_current_group(self):
        # The nav group switcher calls refresh_open_owner_dropdowns; an open
        # form's dropdown must re-fetch members for the NEW group.
        self.h.click("#add-game-btn")
        self.h.respond(
            200, {"members": [{"username": "Old"}]}, index=0
        )
        assert ">Old<" in self.h.get("#game-owner").innerHTML

        self.h.set_group("grp-2")
        self.library.refresh_open_owner_dropdowns()
        # Index 1: index 0 was the click's fetch (answered above).
        req = self.h.request(1)
        assert req.url.endswith("/api/v1/game-night/group-members?game_group_id=grp-2")
        self.h.respond(200, {"members": [{"username": "New"}]})
        html = self.h.get("#game-owner").innerHTML
        assert ">New<" in html and ">Old<" not in html

    def test_refresh_noop_when_no_form_open(self):
        self.h.click("#add-game-btn")
        self.h.ajax.reset()
        self.library.hide_add_game_form()
        self.library.refresh_open_owner_dropdowns()
        assert self.h.requests == []

    def test_owner_dropdown_lists_group_members(self):
        # The owner field is a select fed by the group-members endpoint; the
        # posted value is the member USERNAME (owner rule 2026-12-29:
        # non-auth/non-admin routes speak usernames; the backend resolves to
        # the email-keyed games_users junction).  Free-text names there broke
        # group filters, so the dropdown still constrains input at the source.
        self.h.set_group("grp-9")
        self.h.click("#add-game-btn")
        req = self.h.request(0)
        assert req.url.endswith("/api/v1/game-night/group-members?game_group_id=grp-9")
        assert "Authorization" in req.headers
        self.h.respond(200, {"members": [
            {"username": "Zed"},
            {"username": "Ada"},
        ]})
        html = self.h.get("#game-owner").innerHTML
        assert '<option value="Ada">Ada</option>' in html
        assert '<option value="Zed">Zed</option>' in html
        assert html.index("Ada") < html.index("Zed")  # sorted by username
        # Members request doesn't count toward the form's own submit request.
        self.fill_add_form(owner="Ada")
        self.h.submit("#add-game-form")
        body = self.h.request_body_json(1)
        assert body["owner"] == "Ada"

    def fill_add_form(self, title="El Dorado", owner="Ada", min_p="2", max_p="4"):
        self.h.set_value("#game-title", f" {title} ")
        self.h.set_value("#game-owner", f" {owner} ")
        self.h.set_value("#game-min-players", min_p)
        self.h.set_value("#game-max-players", max_p)

    def test_add_game_validation_chain(self):
        self.open_add_form()
        self.h.submit("#add-game-form")
        assert self.h.text("#add-game-message") == "Title and owner are required"
        assert self.h.get("#add-game-message").className == "message error"

        self.fill_add_form(min_p="", max_p="")
        self.h.submit("#add-game-form")
        assert self.h.text("#add-game-message") == "Player counts must be at least 1"

        self.fill_add_form(min_p="6", max_p="4")
        self.h.submit("#add-game-form")
        assert self.h.text("#add-game-message") == "Minimum players cannot exceed maximum players"
        assert self.h.requests == []

    def test_add_game_non_numeric_players_raise(self):
        # Pin: an uncaught ValueError — no validation for non-numeric input.
        self.open_add_form()
        self.fill_add_form(min_p="two")
        with pytest.raises(ValueError):
            self.h.submit("#add-game-form")

    def test_add_game_success(self):
        self.open_add_form()
        self.fill_add_form()
        self.h.submit("#add-game-form")
        req = self.h.request(0)
        assert req.method == "POST" and req.url.endswith("/api/v1/game")
        assert req.headers["Content-Type"] == "application/json"
        body = self.h.request_body_json(0)
        assert body == {"title": "El Dorado", "owner": "Ada", "min_players": 2, "max_players": 4}
        btn = self.h.get("#add-game-form .submit-btn")
        assert btn.disabled is True and btn.textContent == "Adding..."

        self.h.respond(200)
        assert btn.disabled is False and btn.textContent == "Add Game"
        assert self.h.text("#add-game-message") == "Game added successfully!"
        assert self.h.get("#add-game-message").className == "message success"
        assert self.h.timer.timeouts[0][1] == 2000
        self.h.fire_timeouts()
        assert self.h.get("#add-game-form") is None  # form hidden
        assert self.grid.reloads == [3]  # current page of the grid

    def test_add_game_optional_fields(self):
        self.open_add_form()
        self.fill_add_form()
        self.h.set_value("#game-bgg-link", "https://boardgamegeek.com/boardgame/1")
        self.h.set_value("#game-bgg-rating", "7.5")
        self.h.submit("#add-game-form")
        body = self.h.request_body_json(0)
        assert body["bgg_link"] == "https://boardgamegeek.com/boardgame/1"
        assert body["bgg_rating"] == 7.5

    def test_add_game_error_paths(self):
        self.open_add_form()
        self.fill_add_form()
        self.h.submit("#add-game-form")
        self.h.respond(403)
        assert self.h.text("#add-game-message") == "Access denied. Contributor privileges required."

        self.library.hide_add_game_form()
        self.open_add_form()
        self.fill_add_form()
        self.h.submit("#add-game-form")
        self.h.respond(500, {"detail": "boom"})
        assert self.h.text("#add-game-message") == "Failed to add game: boom"

        self.library.hide_add_game_form()
        self.open_add_form()
        self.fill_add_form()
        self.h.submit("#add-game-form")
        self.h.respond(500, text="not json")
        assert self.h.text("#add-game-message") == "Failed to add game. Status: 500"

    # -- BGG add --------------------------------------------------------------------

    def test_bgg_add_validation(self):
        self.open_bgg_form()
        self.h.submit("#add-game-by-bgg-form")
        assert (
            self.h.text("#add-game-by-bgg-message")
            == "At least one BGG URL and an owner are required"
        )
        assert self.h.requests == []

    def test_bgg_add_rejects_non_bgg_lines(self):
        self.open_bgg_form()
        self.h.set_value(
            "#game-bgg-urls",
            "https://boardgamegeek.com/boardgame/1\nhttps://example.com/nope",
        )
        self.h.set_value("#game-bgg-owner", "Ada")
        self.h.submit("#add-game-by-bgg-form")
        assert self.h.text("#add-game-by-bgg-message") == (
            "Every line must be a BoardGameGeek URL:\nhttps://example.com/nope"
        )
        assert self.h.requests == []

    def test_bgg_add_batch_posts_one_at_a_time(self):
        self.open_bgg_form()
        # blank lines ignored, exact repeats deduped
        self.h.set_value(
            "#game-bgg-urls",
            "https://boardgamegeek.com/boardgame/1\n"
            "\n"
            "https://boardgamegeek.com/boardgameexpansion/2\n"
            "https://boardgamegeek.com/boardgame/1",
        )
        self.h.set_value("#game-bgg-owner", "Ada")
        self.h.submit("#add-game-by-bgg-form")

        # Only the first URL is in flight; the chain posts each next line
        # strictly after the previous response.
        assert len(self.h.requests) == 1
        assert self.h.request(0).url.endswith("/api/v1/game/action/add-game-by-bgg-link")
        assert self.h.request_body_json(0) == {
            "bgg_url": "https://boardgamegeek.com/boardgame/1",
            "owner": "Ada",
        }
        assert (
            self.h.get("#add-game-by-bgg-form .submit-btn").textContent
            == "Adding 1 of 2…"
        )
        self.h.respond(200, {"title": "El Dorado"})
        assert self.h.request_body_json(1) == {
            "bgg_url": "https://boardgamegeek.com/boardgameexpansion/2",
            "owner": "Ada",
        }
        self.h.respond(200, {"title": "Catan Exp"})

        message = self.h.text("#add-game-by-bgg-message")
        assert message.startswith("Done: 2 added")
        assert "✓ El Dorado added" in message
        assert "✓ Catan Exp added" in message
        assert self.h.get("#add-game-by-bgg-message").className == "message success"
        # Grid reloads once for the whole batch, form stays open with results
        assert self.grid.reloads == [3]
        assert self.h.get("#add-game-by-bgg-form") is not None

    def test_bgg_add_batch_reports_per_line_failures(self):
        self.open_bgg_form()
        self.h.set_value(
            "#game-bgg-urls",
            "https://boardgamegeek.com/boardgame/1\n"
            "https://boardgamegeek.com/boardgame/2",
        )
        self.h.set_value("#game-bgg-owner", "Ada")
        self.h.submit("#add-game-by-bgg-form")
        self.h.respond(404)
        self.h.respond(200, {"title": "B"})
        message = self.h.text("#add-game-by-bgg-message")
        assert message.startswith("Done: 1 added, 1 failed")
        assert (
            "✗ https://boardgamegeek.com/boardgame/1: could not extract game "
            "data — check the URL" in message
        )
        assert "✓ B added" in message
        assert self.h.get("#add-game-by-bgg-message").className == "message error"
        assert self.grid.reloads == [3]

    def test_bgg_add_cancel_mid_batch_stops_the_chain(self):
        self.open_bgg_form()
        self.h.set_value(
            "#game-bgg-urls",
            "https://boardgamegeek.com/boardgame/1\n"
            "https://boardgamegeek.com/boardgame/2",
        )
        self.h.set_value("#game-bgg-owner", "Ada")
        self.h.submit("#add-game-by-bgg-form")
        # Cancel while line 1 is in flight: the complete callback must not
        # fire line 2, and the batch finish (grid reload) never runs.
        self.h.click("#cancel-add-game-by-bgg")
        self.h.respond(200, {"title": "A"})
        assert len(self.h.requests) == 1
        assert self.grid.reloads == []

    # -- CSV upload ---------------------------------------------------------------------

    def open_csv_form(self):
        self.h.click("#upload-csv-btn")

    def test_csv_requires_file(self):
        self.open_csv_form()
        self.h.submit("#csv-upload-form")
        assert self.h.text("#csv-upload-message") == "Please select a CSV file"

    def test_csv_rejects_wrong_extension(self):
        self.open_csv_form()
        self.h.get("#csv-file").files = [self.h.make_file("games.xlsx", b"x", "application/vnd.ms-excel")]
        self.h.submit("#csv-upload-form")
        assert self.h.text("#csv-upload-message") == "Please select a valid CSV file"
        assert self.h.requests == []

    def test_csv_upload_success_clean(self):
        self.open_csv_form()
        self.h.get("#csv-file").files = [self.h.make_file("games.csv", b"title,owner\n", "text/csv")]
        self.h.submit("#csv-upload-form")
        req = self.h.request(0)
        assert req.method == "POST" and req.url.endswith("/api/v1/game/upload-csv")
        # FormData body — no JSON Content-Type, just the auth header.
        assert "Content-Type" not in req.headers
        assert req.headers["Authorization"] == "Bearer "
        field_name, file_obj = req.body.fields[0]
        assert field_name == "file" and file_obj.name == "games.csv"
        assert self.h.get("#csv-upload-form .submit-btn").text == "Uploading..."

        self.h.respond(200, {"games_added": 3, "errors": []})
        assert self.h.text("#csv-upload-message") == "Successfully added 3 game(s)"
        assert self.h.get("#csv-upload-message").className == "message success"
        assert self.h.timer.timeouts[0][1] == 3000
        self.h.fire_timeouts()
        assert self.grid.reloads == [3]

    def test_csv_upload_success_with_errors_truncated(self):
        self.open_csv_form()
        self.h.get("#csv-file").files = [self.h.make_file("games.csv", b"x", "text/csv")]
        self.h.submit("#csv-upload-form")
        errors = [f"row {i} bad" for i in range(1, 7)]
        self.h.respond(200, {"games_added": 1, "errors": errors})
        message = self.h.text("#csv-upload-message")
        assert "row 1 bad" in message and "row 5 bad" in message
        assert "row 6 bad" not in message
        assert "... and 1 more errors" in message
        assert self.h.get("#csv-upload-message").className == "message error"
        # The 3s auto-hide is scheduled for any 200, errors or not.
        assert self.h.timer.timeouts[0][1] == 3000

    def test_csv_upload_error_paths(self):
        self.open_csv_form()
        self.h.get("#csv-file").files = [self.h.make_file("games.csv", b"x", "text/csv")]
        self.h.submit("#csv-upload-form")
        self.h.respond(403)
        assert self.h.text("#csv-upload-message") == "Access denied. Contributor privileges required."
        assert self.h.get("#csv-upload-form .submit-btn").text == "Upload CSV"

        self.library.hide_csv_upload_form()
        self.open_csv_form()
        self.h.get("#csv-file").files = [self.h.make_file("games.csv", b"x", "text/csv")]
        self.h.submit("#csv-upload-form")
        self.h.respond(500, {"detail": "server sad"})
        assert self.h.text("#csv-upload-message") == "Upload failed: server sad"

        self.library.hide_csv_upload_form()
        self.open_csv_form()
        self.h.get("#csv-file").files = [self.h.make_file("games.csv", b"x", "text/csv")]
        self.h.submit("#csv-upload-form")
        self.h.respond(500, text="not json")
        assert self.h.text("#csv-upload-message") == "Upload failed with status 500"
