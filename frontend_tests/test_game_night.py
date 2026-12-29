"""Unit tests for ``frontend/game_night.py`` — the Game Night section:
the six-GET load fan-out, the UTC/local date seams, the requested-games
table, quick-vote wiring, the log-entry form (game picker, populate from
votes, submit), the past-sessions list with pagination, and the
discussion comments sub-section."""

import json
from datetime import datetime

import pytest
from fake_browser import FakeDate, FakeEvent
from harness import FakeUser, Harness

VIEWER = ["is_viewer"]
CONTRIBUTOR = ["is_viewer", "is_contributor"]
ADMIN = ["is_viewer", "is_contributor", "is_admin"]

CATAN = {
    "external_id": "g-1",
    "title": "Catan",
    "next_play_vote_count": 3,
    "min_players": 3,
    "max_players": 6,
    "bgg_rating": "7.4",
    "bgg_link": None,
    "image_url": None,
    "short_description": "",
}
AZUL = {
    "external_id": "g-2",
    "title": "Azul",
    "next_play_vote_count": 1,
    "min_players": 2,
    "max_players": 4,
    "bgg_rating": None,
    "bgg_link": None,
    "image_url": None,
    "short_description": "",
}
SESSION_ONE = {
    "external_id": "s-1",
    "session_date": "2026-12-08T19:00:00",
    "location": None,
    "notes": "Great night",
    "attendee_names": ["Ada", "Ben"],
    "games_played_details": [{"title": "Catan"}],
}
COMMENT_ONE = {
    "external_id": "c-1",
    "display_name": "Ada",
    "created_at": "2026-12-08T19:00:00",
    "comment_text": "I will bring Catan.",
}


class TestLoadFanout:
    """load() fires the six GETs; group selection adds game_group_id."""

    def setup_method(self):
        self.h = Harness()
        self.h.setup()
        from game_night import GameNight

        self.GameNight = GameNight

        self.user = FakeUser(authorizations=CONTRIBUTOR)
        self.gn = self.GameNight(current_user=self.user)

    @staticmethod
    def respond_load(h, requested=None, voters=None, sessions=None,
                     games=None, members=None, comments=None):
        """Answer the six GETs fired by load(), in order (0..5)."""
        h.respond(200, requested if requested is not None else {"games": []}, index=0)
        h.respond(200, voters if voters is not None else {"voters": []}, index=1)
        h.respond(200, sessions if sessions is not None else {"sessions": [], "total": 0}, index=2)
        h.respond(200, games if games is not None else {"games": []}, index=3)
        h.respond(200, members if members is not None else {"members": []}, index=4)
        h.respond(200, comments if comments is not None else {"comments": []}, index=5)

    def test_load_fires_six_gets_without_group(self):
        self.gn.load()
        urls = [r.url for r in self.h.requests]
        assert [r.method for r in self.h.requests] == ["GET"] * 6
        assert urls == [
            "http://api.test/api/v1/game-night/requested-games?limit=10",
            "http://api.test/api/v1/game-night/voters",
            "http://api.test/api/v1/game-night?limit=5&offset=0",
            "http://api.test/api/v1/game?limit=1000&offset=0",
            "http://api.test/api/v1/game-night/group-members",
            "http://api.test/api/v1/game-night/discussion",
        ]
        assert all("game_group_id" not in u for u in urls)

    def test_load_urls_include_group_when_selected(self):
        self.h.set_group("grp-9")
        self.gn.load()
        urls = [r.url for r in self.h.requests]
        assert urls == [
            "http://api.test/api/v1/game-night/requested-games?limit=10&game_group_id=grp-9",
            "http://api.test/api/v1/game-night/voters?game_group_id=grp-9",
            "http://api.test/api/v1/game-night?limit=5&offset=0&game_group_id=grp-9",
            "http://api.test/api/v1/game?limit=1000&offset=0&game_group_id=grp-9",
            "http://api.test/api/v1/game-night/group-members?game_group_id=grp-9",
            "http://api.test/api/v1/game-night/discussion?game_group_id=grp-9",
        ]

    def test_contributor_sees_log_panel_and_bound_button(self):
        self.gn.load()
        assert self.h.style("#game-night-form-panel") == "block"
        assert self.h.get("#log-a-play-btn").handlers_for("click")
        assert self.h.style("#quick-vote-row") == ""

    def test_viewer_hides_panel_button_and_quick_vote(self):
        gn = self.GameNight(current_user=FakeUser(authorizations=VIEWER))
        gn.load()
        assert self.h.style("#game-night-form-panel") == "none"
        assert self.h.style("#log-a-play-btn") == "none"
        assert self.h.get("#log-a-play-btn").handlers_for("click") == []
        assert self.h.style("#quick-vote-row") == "none"


class TestDateSeams:
    """Pure conversions used for display and for the submit payload."""

    def setup_method(self):
        self.h = Harness()
        self.h.setup()
        from game_night import GameNight

        self.GameNight = GameNight

        self.gn = self.GameNight(current_user=FakeUser(authorizations=CONTRIBUTOR))

    def test_utc_string_to_local_zero_offset(self):
        assert self.GameNight._utc_string_to_local("2026-12-08T19:00:00") == datetime(2026, 12, 8, 19, 0)

    def test_utc_string_to_local_positive_utc_offset(self):
        # Pin the sign: getTimezoneOffset() is UTC-minus-local, so a UTC+2
        # browser reports -120 and local = utc + 2h.
        FakeDate.set_offset(-120)
        assert self.GameNight._utc_string_to_local("2026-12-08T19:00:00") == datetime(2026, 12, 8, 21, 0)

    def test_local_input_to_utc_iso_zero_offset(self):
        assert self.GameNight._local_input_to_utc_iso("2026-12-08T19:00") == "2026-12-08T19:00:00Z"

    def test_local_input_to_utc_iso_positive_utc_offset(self):
        FakeDate.set_offset(-120)  # local is UTC+2, so 19:00 local is 17:00Z
        assert self.GameNight._local_input_to_utc_iso("2026-12-08T19:00") == "2026-12-08T17:00:00Z"

    def test_next_tuesday_6pm_invariants(self):
        # datetime.now() has no seam in the fake window; pin the invariants.
        result = self.gn._next_tuesday_6pm()
        dt = datetime.strptime(result, "%Y-%m-%dT%H:%M")
        today = datetime.now()
        assert dt.weekday() == 1
        assert (dt.hour, dt.minute, dt.second) == (18, 0, 0)
        days_ahead = (dt.date() - today.date()).days
        assert days_ahead == (1 - today.weekday()) % 7
        assert 0 <= days_ahead <= 6


class TestRequestedGamesTable:
    def setup_method(self):
        self.h = Harness()
        self.h.setup()
        from game_night import GameNight

        self.GameNight = GameNight

        self.gn = self.GameNight(current_user=FakeUser(authorizations=CONTRIBUTOR))

    def test_placeholder_while_loading(self):
        self.gn._load_requested_games()
        assert self.h.text("#requested-games-body") == "Loading…"

    def test_no_votes_yet(self):
        self.gn._load_requested_games()
        self.h.respond(200, {"games": []})
        assert self.h.text("#requested-games-body") == "No votes yet."

    def test_failure_message(self):
        self.gn._load_requested_games()
        self.h.respond(500)
        assert self.h.text("#requested-games-body") == "Failed to load requested games."

    def test_contributor_rows_have_checkboxes_and_vote_buttons(self):
        self.gn._load_requested_games()
        self.h.respond(200, {"games": [CATAN, AZUL]})
        checks = self.h.all(".requested-game-check")
        assert [c.attrs["data-game-id"] for c in checks] == ["g-1", "g-2"]
        assert checks[0].attrs["data-game-title"] == "Catan"
        buttons = self.h.all(".requested-game-vote-btn")
        assert [b.text for b in buttons] == ["Vote +/- 3", "Vote +/- 1"]
        assert all(b.handlers_for("click") for b in buttons)

    def test_viewer_rows_show_plain_count(self):
        gn = self.GameNight(current_user=FakeUser(authorizations=VIEWER))
        gn._load_requested_games()
        self.h.respond(200, {"games": [CATAN]})
        assert self.h.all(".requested-game-vote-btn") == []
        strong = self.h.get("td strong")
        assert strong is not None and strong.text == "3"


class TestRequestedGamesCheckboxPersistence:
    """Selection survives every table rebuild (votes, section re-show, log
    form); it clears only on Populate from Votes or a full page refresh."""

    def setup_method(self):
        self.h = Harness()
        self.h.setup()
        from game_night import GameNight

        self.GameNight = GameNight

        self.gn = self.GameNight(current_user=FakeUser(authorizations=CONTRIBUTOR))
        self.gn._bind_select_all()  # load() does this in the app

    def load_rows(self, games=None):
        self.gn._load_requested_games()
        self.h.respond(200, {"games": games if games is not None else [CATAN, AZUL]})

    def test_ticked_row_survives_rebuild(self):
        self.load_rows()
        self.h.set_checked('.requested-game-check[data-game-id="g-1"]')
        self.h.change('.requested-game-check[data-game-id="g-1"]')
        self.load_rows()  # what on_votes_changed / load() triggers
        assert self.h.get('.requested-game-check[data-game-id="g-1"]').checked is True
        assert self.h.get('.requested-game-check[data-game-id="g-2"]').checked is False

    def test_unchecking_persists_across_rebuild(self):
        self.load_rows()
        self.h.set_checked('.requested-game-check[data-game-id="g-1"]')
        self.h.change('.requested-game-check[data-game-id="g-1"]')
        self.h.set_checked('.requested-game-check[data-game-id="g-1"]', False)
        self.h.change('.requested-game-check[data-game-id="g-1"]')
        self.load_rows()
        assert self.h.get('.requested-game-check[data-game-id="g-1"]').checked is False

    def test_row_change_handlers_bind_each_rebuild(self):
        self.load_rows()
        self.load_rows()  # fresh elements — one handler each, not two
        cb = self.h.get('.requested-game-check[data-game-id="g-1"]')
        assert len(cb.handlers_for("change")) == 1

    def test_select_all_checks_every_row(self):
        self.load_rows()
        self.h.set_checked("#requested-games-select-all")
        self.h.change("#requested-games-select-all")
        assert all(cb.checked for cb in self.h.all(".requested-game-check"))
        assert self.gn._checked_game_ids == {"g-1", "g-2"}

    def test_select_all_uncheck_clears_every_row(self):
        self.load_rows()
        self.h.set_checked("#requested-games-select-all")
        self.h.change("#requested-games-select-all")
        self.h.set_checked("#requested-games-select-all", False)
        self.h.change("#requested-games-select-all")
        assert all(not cb.checked for cb in self.h.all(".requested-game-check"))
        assert self.gn._checked_game_ids == set()

    def test_select_all_checked_only_when_all_rows_ticked(self):
        self.load_rows()
        assert self.h.get("#requested-games-select-all").checked is False
        self.h.set_checked('.requested-game-check[data-game-id="g-1"]')
        self.h.change('.requested-game-check[data-game-id="g-1"]')
        assert self.h.get("#requested-games-select-all").checked is False
        self.h.set_checked('.requested-game-check[data-game-id="g-2"]')
        self.h.change('.requested-game-check[data-game-id="g-2"]')
        assert self.h.get("#requested-games-select-all").checked is True

    def test_empty_table_leaves_select_all_unchecked(self):
        self.load_rows()
        self.h.set_checked("#requested-games-select-all")
        self.h.change("#requested-games-select-all")
        self.load_rows(games=[])
        assert self.h.get("#requested-games-select-all").checked is False

    def test_select_all_binds_once_across_loads(self):
        self.gn.load()
        self.gn.load()
        assert len(self.h.get("#requested-games-select-all").handlers_for("change")) == 1

    def test_populate_from_votes_clears_the_selection(self):
        self.gn._render_log_form()
        self.load_rows()
        self.h.set_checked('.requested-game-check[data-game-id="g-1"]')
        self.h.change('.requested-game-check[data-game-id="g-1"]')
        self.h.click("#populate-from-votes-btn")
        data = json.loads(self.h.get("#games-played-data").value)
        assert data == [{"id": "g-1", "title": "Catan"}]
        assert all(not cb.checked for cb in self.h.all(".requested-game-check"))
        assert self.gn._checked_game_ids == set()
        assert self.h.get("#requested-games-select-all").checked is False
        self.load_rows()  # still empty after the next rebuild
        assert all(not cb.checked for cb in self.h.all(".requested-game-check"))


class TestQuickVote:
    def setup_method(self):
        self.h = Harness()
        self.h.setup()
        from game_night import GameNight

        self.GameNight = GameNight

        self.gn = self.GameNight(current_user=FakeUser(authorizations=CONTRIBUTOR))

    def test_bindings_are_one_time(self):
        self.gn.load()
        self.gn.load()
        assert len(self.h.get("#quick-vote-btn").handlers_for("click")) == 1
        assert len(self.h.get("#quick-vote-select").handlers_for("change")) == 1
        # Quirk pin: unlike the quick-vote widgets, #log-a-play-btn is
        # re-bound on EVERY load() — handlers accumulate.
        assert len(self.h.get("#log-a-play-btn").handlers_for("click")) == 2

    def test_select_filled_sorted_and_button_reset(self):
        self.gn.load()
        self.h.respond(200, {"games": [{"external_id": "e1", "title": "Catan"},
                                       {"external_id": "e2", "title": "azul"}]}, index=3)
        options = self.h.all("#quick-vote-select option")
        assert options[0].text == "Choose a game to vote on…"
        assert [o.text for o in options[1:]] == ["azul", "Catan"]
        assert self.h.get("#quick-vote-btn").disabled is True

    def test_select_no_games_placeholder(self):
        self.gn.load()
        self.h.respond(200, {"games": []}, index=3)
        assert self.h.text("#quick-vote-select option") == "No games found"


class TestGamePicker:
    """_update_game_select filtering for the log-form picker."""

    def setup_method(self):
        self.h = Harness()
        self.h.setup()
        from game_night import GameNight

        self.GameNight = GameNight

        self.gn = self.GameNight(current_user=FakeUser(authorizations=CONTRIBUTOR))
        self.gn._render_log_form()
        self.gn._all_games = [
            {"external_id": "e1", "title": "Catan"},
            {"external_id": "e2", "title": "azul"},
            {"external_id": "e3", "title": "Carcassonne"},
        ]

    def test_query_is_stripped_lowered_substring(self):
        self.gn._update_game_select("  CAT ")
        options = self.h.all("#games-played-select option")
        assert [(o.value, o.text) for o in options] == [("e1", "Catan")]

    def test_sorted_by_lowered_title(self):
        self.gn._update_game_select("")
        assert [o.value for o in self.h.all("#games-played-select option")] == ["e2", "e3", "e1"]

    def test_excludes_already_selected(self):
        self.gn._set_selected_games([{"id": "e1", "title": "Catan"}])
        self.gn._update_game_select("cat")
        options = self.h.all("#games-played-select option")
        assert len(options) == 1
        assert options[0].value == ""
        assert options[0].text == "No matches"

    def test_without_open_form_is_noop(self):
        self.h.setup()  # wipe the form; select no longer exists
        self.gn._update_game_select("cat")  # must not raise


class TestPopulateFromVotes:
    def setup_method(self):
        self.h = Harness()
        self.h.setup()
        from game_night import GameNight

        self.GameNight = GameNight

        self.gn = self.GameNight(current_user=FakeUser(authorizations=CONTRIBUTOR))
        self.gn._load_requested_games()
        self.h.respond(200, {"games": [CATAN, AZUL]})
        self.gn._render_log_form()
        self.gn._all_games = [
            {"external_id": "g-1", "title": "Catan"},
            {"external_id": "g-2", "title": "Azul"},
        ]

    def test_checked_rows_only(self):
        self.h.get('.requested-game-check[data-game-id="g-1"]').checked = True
        self.h.click("#populate-from-votes-btn")
        data = json.loads(self.h.get("#games-played-data").value)
        assert data == [{"id": "g-1", "title": "Catan"}]
        assert [o.value for o in self.h.all("#games-played-select option")] == ["g-2"]

    def test_none_checked_falls_back_to_all(self):
        self.h.click("#populate-from-votes-btn")
        data = json.loads(self.h.get("#games-played-data").value)
        assert data == [{"id": "g-1", "title": "Catan"}, {"id": "g-2", "title": "Azul"}]
        assert self.h.all("#games-played-select option")[0].text == "No matches"

    def test_remove_selected_game(self):
        self.h.click("#populate-from-votes-btn")
        self.h.click('.game-night-remove-game[data-game-id="g-1"]')
        data = json.loads(self.h.get("#games-played-data").value)
        assert data == [{"id": "g-2", "title": "Azul"}]

    def test_malformed_hidden_json_raises(self):
        # Quirk pin: no guard around json.loads of the hidden games field —
        # corrupt data propagates the exception out of the click handler.
        self.h.get("#games-played-data").value = "{not json"
        with pytest.raises(ValueError):
            self.gn._populate_from_votes(FakeEvent())


class TestLogFormFlow:
    def setup_method(self):
        self.h = Harness()
        self.h.setup()
        from game_night import GameNight

        self.GameNight = GameNight

        self.gn = self.GameNight(current_user=FakeUser(authorizations=CONTRIBUTOR))

    @staticmethod
    def respond_load(h, index=0):
        for i in range(index, index + 6):
            h.respond(200, {}, index=i)

    def test_open_button_renders_form_and_reloads(self):
        self.gn.load()
        TestLoadFanout.respond_load(self.h)
        assert len(self.h.requests) == 6
        self.h.click("#log-a-play-btn")
        assert self.h.get("#game-night-form") is not None
        assert self.h.style("#log-a-play-btn") == "none"
        # _show_log_form() calls load() again — six more GETs cascade.
        assert len(self.h.requests) == 12

    def test_cancel_hides_form_and_restores_button(self):
        self.gn._render_log_form()
        self.h.click("#cancel-log-play-btn")
        assert self.h.get("#game-night-form") is None
        assert self.h.style("#log-a-play-btn") == ""

    def test_attendees_render_from_group_members(self):
        self.gn._render_log_form()
        self.gn._load_group_members()
        # /group-members is username-only now (owner rule 2026-12-29); a
        # membership whose users row is gone arrives as "Unknown member".
        self.h.respond(200, {"members": [{"username": "Ada"},
                                         {"username": "Unknown member"}]})
        checks = self.h.all(".session-attendee-check")
        assert [c.attrs["data-username"] for c in checks] == ["Ada", "Unknown member"]
        assert "Unknown member" in self.h.text("#session-attendees")


class TestSubmit:
    def setup_method(self):
        self.h = Harness()
        self.h.setup()
        from game_night import GameNight

        self.GameNight = GameNight

        self.gn = self.GameNight(current_user=FakeUser(authorizations=CONTRIBUTOR))
        self.gn._render_log_form()
        self.gn._load_group_members()
        self.h.respond(200, {"members": [{"username": "Ada"}]})

    def fill(self):
        self.h.set_value("#session-date", "2026-12-08T19:00")
        self.h.set_value("#session-location", "Mark's place")
        self.h.set_value("#session-notes", "great night")
        self.h.get('.session-attendee-check[data-username="Ada"]').checked = True
        self.gn._set_selected_games([{"id": "g-1", "title": "Catan"}])

    def test_missing_date_shows_error_and_sends_nothing(self):
        self.h.set_value("#session-date", "")
        event = self.h.submit("#game-night-form")
        assert event.default_prevented
        assert self.h.text("#game-night-message") == "Please select a session date."
        assert self.h.get("#game-night-message").className == "message error"
        assert len(self.h.requests) == 1  # only the group-members GET

    def test_success_payload_201_resets_hides_and_reloads(self):
        self.fill()
        self.h.set_group("grp-9")
        form = self.h.get("#game-night-form")
        message = self.h.get("#game-night-message")
        before = len(self.h.requests)
        self.h.submit("#game-night-form")
        post = self.h.request(-1)
        assert post.method == "POST"
        assert post.url == "http://api.test/api/v1/game-night"
        assert json.loads(post.body) == {
            "session_date": "2026-12-08T19:00:00Z",
            "location": "Mark's place",
            "games_played": ["g-1"],
            "notes": "great night",
            "attendees": ["Ada"],
            "game_group_id": "grp-9",
        }
        self.h.respond(201, index=before)
        assert message.text == "Game night session saved!"
        assert message.className == "message success"
        assert form.reset_calls == 1
        assert self.h.get("#game-night-form") is None  # form hidden
        # POST + the _load_sessions(1) GET fired by the success path.
        assert len(self.h.requests) == before + 2
        assert "limit=5&offset=0" in self.h.request(-1).url
        assert self.h.timer.timeouts[-1][1] == 4000
        self.h.fire_timeouts()
        assert message.text == ""
        assert message.className == "message"

    def test_no_group_selected_omits_game_group_id(self):
        self.fill()
        self.h.submit("#game-night-form")
        assert "game_group_id" not in json.loads(self.h.request(-1).body)

    def test_failure_status_reported(self):
        self.fill()
        self.h.submit("#game-night-form")
        self.h.respond(500, index=len(self.h.requests) - 1)
        assert self.h.text("#game-night-message") == "Failed to save session. Status: 500"
        assert self.h.get("#game-night-message").className == "message error"


class TestSessions:
    def setup_method(self):
        self.h = Harness()
        self.h.setup()
        from game_night import GameNight

        self.GameNight = GameNight

        self.gn = self.GameNight(current_user=FakeUser(authorizations=CONTRIBUTOR))

    def load_sessions(self, user=None, total=1, sessions=None):
        gn = self.GameNight(current_user=user or FakeUser(authorizations=CONTRIBUTOR))
        gn.load()
        TestLoadFanout.respond_load(
            self.h,
            sessions=sessions if sessions is not None else {
                "sessions": [SESSION_ONE],
                "total": total,
            },
        )
        return gn

    def test_card_rendering(self):
        self.load_sessions()
        assert self.h.text(".game-night-session-date") == "December 8, 2026 at 7:00 PM"
        assert self.h.text(".game-night-session-location") == "No location specified"
        assert self.h.text(".game-night-session-games") == "Games: Catan"
        assert "Ada, Ben" in self.h.text(".game-night-session-attendees")
        assert "Great night" in self.h.text(".game-night-session-notes")

    def test_no_empty_sessions_placeholder_row(self):
        # Pin: an empty list renders the paragraph, not the game-night card.
        self.load_sessions(sessions={"sessions": [], "total": 0})
        assert self.h.text("#game-night-sessions-list") == "No play sessions recorded yet."
        assert self.h.get("#game-night-sessions-pagination").innerHTML == ""

    def test_delete_button_absent_for_contributor(self):
        self.load_sessions()
        assert self.h.all(".game-night-delete-session-btn") == []

    def test_delete_button_only_for_admin(self):
        self.load_sessions(user=FakeUser(authorizations=ADMIN))
        btn = self.h.get(".game-night-delete-session-btn")
        assert btn.attrs["data-session-id"] == "s-1"
        assert btn.handlers_for("click")

    def test_pagination_buttons_and_active_page(self):
        self.load_sessions(total=7)  # ceil(7/5) == 2 pages
        buttons = self.h.all(".page-btn")
        # Quirk pin: "Next ›" is itself a .page-btn carrying data-page.
        assert [b.attrs["data-page"] for b in buttons] == ["1", "2", "2"]
        assert [b.text for b in buttons] == ["1", "2", "Next ›"]
        assert buttons[0].classList.contains("active")
        assert not buttons[1].classList.contains("active")

    def test_pagination_click_loads_page_and_stops_propagation(self):
        self.load_sessions(total=7)
        event = self.h.click('.page-btn[data-page="2"]')
        assert event.propagation_stopped
        assert "limit=5&offset=5" in self.h.request(-1).url

    def test_delete_immediate_then_failure_banner(self):
        gn = self.load_sessions(user=FakeUser(authorizations=ADMIN))
        assert gn is not None
        self.h.click(".game-night-delete-session-btn")
        # Quirk pin: deleting a session has NO confirm() gate.
        assert self.h.window.confirm_messages == []
        req = self.h.request(-1)
        assert req.method == "DELETE"
        assert req.url == "http://api.test/api/v1/game-night/s-1"
        self.h.respond(500, index=len(self.h.requests) - 1)
        assert "Failed to delete session. Status: 500" in self.h.text("#game-night-sessions-list")

    def test_delete_success_reloads_current_page(self):
        self.load_sessions(user=FakeUser(authorizations=ADMIN))
        before = len(self.h.requests)
        self.h.click(".game-night-delete-session-btn")
        self.h.respond(200, index=before)
        assert len(self.h.requests) == before + 2  # DELETE + sessions GET
        assert "limit=5&offset=0" in self.h.request(-1).url

    def test_render_sessions_pagination_pure(self):
        container = self.h.get("#game-night-sessions-pagination")
        self.gn._render_sessions_pagination(1, 1, container)
        assert container.innerHTML == ""
        self.gn._render_sessions_pagination(3, 2, container)
        buttons = container.select(".page-btn")
        assert [b.text for b in buttons] == ["‹ Prev", "1", "2", "3", "Next ›"]
        assert [b.attrs["data-page"] for b in buttons] == ["1", "1", "2", "3", "3"]
        assert buttons[2].attrs["class"] == "page-btn active"


class TestDiscussionComments:
    def setup_method(self):
        self.h = Harness()
        self.h.setup()
        from game_night import GameNight

        self.GameNight = GameNight

        self.gn = self.GameNight(current_user=FakeUser(authorizations=CONTRIBUTOR))

    def load_discussion(self, user=None, comments=None):
        gn = self.GameNight(current_user=user or FakeUser(authorizations=CONTRIBUTOR))
        gn._load_discussion()
        self.h.respond(200, comments if comments is not None else {"comments": []})
        return gn

    def open_form(self):
        """Click the collapsed Post a Comment button to swap the form in."""
        self.h.click("#discussion-post-btn")

    def test_empty_message(self):
        self.load_discussion()
        assert "No comments yet. Be the first to post!" in self.h.text("#game-night-discussion-list")

    def test_comment_row_shape(self):
        self.load_discussion(comments={"comments": [COMMENT_ONE]})
        row = self.h.get(".discussion-comment")
        assert row.attrs["data-comment-id"] == "c-1"
        assert self.h.text(".discussion-author") == "Ada"
        assert self.h.text(".discussion-timestamp") == "Dec 8, 2026 19:00"
        assert self.h.text(".discussion-comment-body") == "I will bring Catan."

    def test_display_name_fallback_pin(self):
        # Pin: c.get("display_name", "Anonymous") only falls back when the
        # KEY is missing — an empty value renders as "", a None value as "None".
        self.load_discussion(comments={"comments": [
            {"external_id": "c-1", "comment_text": "x"},
            {"external_id": "c-2", "display_name": "", "comment_text": "y"},
            {"external_id": "c-3", "display_name": None, "comment_text": "z"},
        ]})
        authors = [a.text for a in self.h.all(".discussion-author")]
        assert authors == ["Anonymous", "", "None"]

    def test_delete_button_only_for_admin(self):
        self.load_discussion(user=FakeUser(authorizations=CONTRIBUTOR),
                             comments={"comments": [COMMENT_ONE]})
        assert self.h.all(".discussion-delete-btn") == []
        self.h.setup()
        self.load_discussion(user=FakeUser(authorizations=ADMIN),
                             comments={"comments": [COMMENT_ONE]})
        btn = self.h.get(".discussion-delete-btn")
        assert btn.attrs["data-comment-id"] == "c-1"
        assert btn.handlers_for("click")

    def test_delete_comment_failure_and_success(self):
        self.load_discussion(user=FakeUser(authorizations=ADMIN),
                             comments={"comments": [COMMENT_ONE]})
        self.h.click(".discussion-delete-btn")
        req = self.h.request(-1)
        assert req.method == "DELETE"
        assert req.url == "http://api.test/api/v1/game-night/discussion/c-1"
        self.h.respond(500, index=len(self.h.requests) - 1)
        assert "Failed to delete comment. Status: 500" in self.h.text("#game-night-discussion-list")
        self.h.setup()
        self.load_discussion(user=FakeUser(authorizations=ADMIN),
                             comments={"comments": [COMMENT_ONE]})
        before = len(self.h.requests)
        self.h.click(".discussion-delete-btn")
        self.h.respond(200, index=before)
        assert len(self.h.requests) == before + 2
        assert self.h.request(-1).url == "http://api.test/api/v1/game-night/discussion"

    def test_form_toggles_open_and_closed(self):
        # Collapsed by default (like the other forms); the button swaps in
        # the form, Cancel swaps back.
        self.load_discussion()
        assert self.h.get("#discussion-post-btn") is not None
        assert self.h.get("#discussion-form") is None
        self.open_form()
        assert self.h.get("#discussion-form") is not None
        assert self.h.get("#discussion-post-btn") is None
        self.h.click("#discussion-cancel-btn")
        assert self.h.get("#discussion-form") is None
        assert self.h.get("#discussion-post-btn") is not None

    def test_viewer_sees_no_form_only_readonly_notice(self):
        self.load_discussion(user=FakeUser(authorizations=VIEWER))
        assert self.h.get("#discussion-form") is None
        assert self.h.get("#discussion-post-btn") is None
        assert "Only contributors can post in the discussion." in self.h.text(
            "#game-night-discussion-form"
        )

    def test_guest_gets_contributor_name_field(self):
        self.load_discussion(user=FakeUser(username="GameGroupGuest-7", authorizations=CONTRIBUTOR))
        self.open_form()
        assert self.h.get("#discussion-contributor-name") is not None

    def test_member_form_has_no_name_field(self):
        self.load_discussion(user=FakeUser(username="Ada", authorizations=CONTRIBUTOR))
        self.open_form()
        assert self.h.get("#discussion-contributor-name") is None

    def test_is_guest_case_insensitive(self):
        from game_night import GameNight

        self.GameNight = GameNight

        assert self.GameNight(current_user=None)._is_guest() is False
        assert self.GameNight(current_user=FakeUser(username="X GAMEGROUPGUEST Y"))._is_guest() is True
        assert self.GameNight(current_user=FakeUser(username="Ada"))._is_guest() is False


class TestDiscussionPosting:
    def setup_method(self):
        self.h = Harness()
        self.h.setup()
        from game_night import GameNight

        self.GameNight = GameNight

        self.gn = self.GameNight(current_user=FakeUser(authorizations=CONTRIBUTOR))
        self.gn._load_discussion()
        self.h.respond(200, {"comments": []})
        self.h.click("#discussion-post-btn")  # open the collapsed form

    def test_blank_comment_rejected(self):
        self.h.set_value("#discussion-comment-text", "   ")
        event = self.h.submit("#discussion-form")
        assert event.default_prevented
        assert self.h.text("#discussion-message") == "Please enter a comment."
        assert len(self.h.requests) == 1  # only the GET

    def test_payload_stripped_and_guest_name_only_for_guests(self):
        self.h.set_value("#discussion-comment-text", "  I bring Catan  ")
        self.h.set_group("grp-9")
        self.h.submit("#discussion-form")
        body = self.h.request_body_json(-1)
        assert body == {"comment_text": "I bring Catan", "game_group_id": "grp-9"}
        assert "contributor_name" not in body

    def test_guest_payload_includes_contributor_name(self):
        self.h.setup()
        gn = self.GameNight(current_user=FakeUser(username="GameGroupGuest-7", authorizations=CONTRIBUTOR))
        gn._load_discussion()
        self.h.respond(200, {"comments": []})
        self.h.click("#discussion-post-btn")
        self.h.set_value("#discussion-comment-text", "hi")
        self.h.set_value("#discussion-contributor-name", "  Anon ")
        self.h.submit("#discussion-form")
        body = self.h.request_body_json(-1)
        assert body == {"comment_text": "hi", "contributor_name": "Anon"}

    def test_success_collapses_form_and_reloads_thread(self):
        # Like the log-play form: a successful post collapses back to the
        # Post a Comment button (the reloaded thread is the feedback).
        self.h.set_value("#discussion-comment-text", "hi")
        before = len(self.h.requests)
        self.h.submit("#discussion-form")
        self.h.respond(200, index=before)
        assert len(self.h.requests) == before + 2  # POST + _load_discussion GET
        assert self.h.request(-1).url == "http://api.test/api/v1/game-night/discussion"
        self.h.respond(200, {"comments": [COMMENT_ONE]}, index=before + 1)
        assert self.h.get("#discussion-form") is None
        assert self.h.get("#discussion-post-btn") is not None
        assert self.h.text(".discussion-author") == "Ada"  # thread reloaded

    def test_cancel_collapses_without_posting(self):
        self.h.set_value("#discussion-comment-text", "draft")
        before = len(self.h.requests)
        self.h.click("#discussion-cancel-btn")
        assert self.h.get("#discussion-form") is None
        assert self.h.get("#discussion-post-btn") is not None
        assert len(self.h.requests) == before  # no POST fired

    def test_failure_status_reported(self):
        self.h.set_value("#discussion-comment-text", "hi")
        before = len(self.h.requests)
        self.h.submit("#discussion-form")
        self.h.respond(500, index=before)
        assert self.h.text("#discussion-message") == "Failed to post comment. Status: 500"
        assert self.h.get("#discussion-message").className == "message error"
