"""Unit tests for ``frontend/navigation.py`` — nav visibility gating, the
group switcher (fetch/render/persist/logo), and hash-driven section routing."""

from harness import FakeUser, Harness


class Stub:
    """Records which entry points Navigation calls."""

    def __init__(self):
        self.calls = []

    def load_game_groups(self):
        self.calls.append("load_game_groups")

    def load_games(self):
        self.calls.append("load_games")

    def load(self):
        self.calls.append("load")

    def refresh_open_owner_dropdowns(self):
        self.calls.append("refresh_open_owner_dropdowns")

    def display_user_info(self, info):
        self.calls.append(("display_user_info", info))


class TestNavigation:
    def setup_method(self):
        self.h = Harness()
        self.h.setup()
        from navigation import Navigation

        self.Navigation = Navigation

    def make_nav(self, user=None, game_night="auto"):
        self.user = user if user is not None else FakeUser(logged_in=False)
        self.admin_stub = Stub()
        self.grid_stub = Stub()
        self.login_stub = Stub()
        self.night_stub = Stub() if game_night == "auto" else game_night
        self.lib_stub = Stub()
        self.nav = self.Navigation(
            self.user,
            self.admin_stub,
            self.grid_stub,
            self.login_stub,
            self.night_stub,
            self.lib_stub,
        )
        return self.nav

    def go(self, hash_value, user=None, game_night="auto"):
        """Build the nav for ``user`` and navigate to ``hash_value``."""
        self.make_nav(user=user, game_night=game_night)
        self.h.window.location.hash = hash_value
        self.nav.update_navigation()

    def resolve_groups(self, groups):
        self.h.respond(200, {"game_groups": groups})

    # -- wiring ---------------------------------------------------------------

    def test_hashchange_window_binding(self):
        self.make_nav(FakeUser(logged_in=False))
        self.h.window.location.hash = "#about"
        self.h.window.fire("hashchange")
        assert self.h.style("#about") == "block"

    # -- nav link visibility ----------------------------------------------------

    def test_logged_out_shows_login_link(self):
        self.go("#about")
        assert self.h.text("a[href='#login']") == "Login"
        assert self.h.style(".login-container") == "block"
        assert self.h.style(".logout-container") == "none"
        assert self.h.style("#admin_nav") == "none"
        assert self.h.style("#games_nav") == "none"
        assert self.h.requests == []

    def test_logged_in_viewer_shows_name_and_viewer_nav(self):
        self.go("#about", FakeUser(authorizations=["is_viewer"]))
        assert self.h.text("a[href='#login']") == "Test User"
        assert self.h.style(".login-container") == "none"
        assert self.h.style(".logout-container") == "block"
        assert self.h.style("#games_nav") == "block"
        assert self.h.style("#game_night_nav") == "block"
        assert self.h.style("#admin_nav") == "none"
        # Viewer-eligible users trigger the one-time group fetch.
        req = self.h.request(0)
        assert req.method == "GET"
        assert req.url.endswith("/api/v1/auth/game-group")

    def test_admin_nav_shown_for_either_admin_role(self):
        # Pin (backend matrix): is_admin manages users and is_groups_admin
        # manages groups — either role alone reveals the admin nav item.
        # Viewers/contributors stay hidden (pinned elsewhere).
        self.go("#about", FakeUser(authorizations=["is_groups_admin"]))
        assert self.h.style("#admin_nav") == "block"
        self.make_nav(FakeUser(authorizations=["is_admin"]))
        self.h.window.location.hash = "#about"
        self.nav.update_navigation()
        assert self.h.style("#admin_nav") == "block"

    def test_unknown_user_falls_back_to_login_link(self):
        user = FakeUser(info={"username": "unknown user"})
        self.go("#about", user)
        assert self.h.text("a[href='#login']") == "Login"
        assert self.h.style(".login-container") == "block"

    # -- group switcher ----------------------------------------------------------

    def load_groups(self, groups, stored=None):
        self.make_nav(FakeUser(authorizations=["is_viewer"]))
        self.h.window.location.hash = "#about"
        if stored:
            self.h.storage["game_group_id"] = stored
        self.nav.update_navigation()
        self.resolve_groups(groups)

    def test_switcher_renders_options_and_persists_selection(self):
        self.load_groups(
            [
                {"external_id": "g1", "name": "Alpha", "has_image": True},
                {"external_id": "g2", "name": "Beta", "has_image": False},
            ]
        )
        assert self.h.style("#nav-group-select") == "inline-block"
        assert [o.value for o in self.h.all("#nav-group-select option")] == ["g1", "g2"]
        assert self.h.value("#nav-group-select") == "g1"
        assert self.h.storage["game_group_id"] == "g1"

    def test_still_valid_stored_group_is_restored(self):
        self.load_groups(
            [
                {"external_id": "g1", "name": "Alpha", "has_image": True},
                {"external_id": "g2", "name": "Beta", "has_image": False},
            ],
            stored="g2",
        )
        assert self.h.value("#nav-group-select") == "g2"

    def test_stale_stored_group_falls_back_to_first(self):
        self.load_groups(
            [{"external_id": "g1", "name": "Alpha", "has_image": True}],
            stored="deleted-group",
        )
        assert self.h.value("#nav-group-select") == "g1"

    def test_nav_logo_follows_has_image(self):
        self.load_groups(
            [
                {"external_id": "g1", "name": "Alpha", "has_image": True},
                {"external_id": "g2", "name": "Beta", "has_image": False},
            ]
        )
        assert self.h.get("#nav-logo").src == "http://api.test/api/v1/auth/game-group/g1/image"
        # Switching to a group without an image reverts to the site logo.
        self.h.set_value("#nav-group-select", "g2")
        self.h.change("#nav-group-select")
        assert self.h.get("#nav-logo").src == "logo.png"

    def test_group_change_persists_and_reloads_visible_section(self):
        self.load_groups(
            [
                {"external_id": "g1", "name": "Alpha", "has_image": False},
                {"external_id": "g2", "name": "Beta", "has_image": False},
            ]
        )
        self.h.window.location.hash = "#games"
        self.h.set_value("#nav-group-select", "g2")
        self.h.change("#nav-group-select")
        assert self.h.storage["game_group_id"] == "g2"
        assert "load_games" in self.grid_stub.calls
        # An open add-game form's owner dropdown must be re-filled for the
        # new group (member lists are group-scoped).
        assert "refresh_open_owner_dropdowns" in self.lib_stub.calls

    def test_group_change_on_other_section_skips_library_refresh(self):
        self.load_groups(
            [
                {"external_id": "g1", "name": "Alpha", "has_image": False},
                {"external_id": "g2", "name": "Beta", "has_image": False},
            ]
        )
        self.h.window.location.hash = "#game-night"
        self.h.set_value("#nav-group-select", "g2")
        self.h.change("#nav-group-select")
        assert "load" in self.night_stub.calls
        assert "refresh_open_owner_dropdowns" not in self.lib_stub.calls

    def test_group_change_reloads_game_night_on_that_hash(self):
        self.load_groups(
            [{"external_id": "g1", "name": "Alpha", "has_image": False}]
        )
        self.h.window.location.hash = "#game-night"
        self.h.set_value("#nav-group-select", "g1")
        self.h.change("#nav-group-select")
        assert self.night_stub.calls == ["load"]

    def test_empty_group_list_hides_switcher(self):
        self.load_groups([])
        assert self.h.style("#nav-group-select") == "none"

    def test_failed_group_fetch_retries_next_navigation(self):
        self.make_nav(FakeUser(authorizations=["is_viewer"]))
        self.h.window.location.hash = "#about"
        self.nav.update_navigation()
        self.h.respond(500)
        self.nav.update_navigation()
        assert len(self.h.requests) == 2

    def test_group_image_updated_event_refetches_groups(self):
        self.load_groups([{"external_id": "g1", "name": "Alpha", "has_image": False}])
        self.h.window.fire("group-image-updated")
        assert len(self.h.requests) == 2  # forced re-fetch to pick up the new logo

    # -- section routing -----------------------------------------------------------

    def test_sections_hidden_before_target_shown(self):
        self.go("#about", FakeUser(authorizations=["is_admin"]))
        assert self.h.style("#login") == "none"
        assert self.h.style("#games") == "none"
        assert self.h.style("#about") == "block"

    def test_admin_section_gated_on_is_admin(self):
        self.go("#admin", FakeUser(authorizations=["is_viewer"]))
        # Not an admin -> bounced to About instead of loading admin data.
        assert self.h.window.location.hash == "#about"
        assert self.h.style("#about") == "block"
        assert self.admin_stub.calls == []

    def test_admin_section_loads_groups_for_admin(self):
        self.go("#admin", FakeUser(authorizations=["is_admin"]))
        assert self.h.style("#admin") == "block"
        assert self.admin_stub.calls == ["load_game_groups"]

    def test_admin_section_opens_for_groups_admin(self):
        # A groups-admin-only user can open the panel (their group mutations
        # work); per-role control gating happens inside UserAdmin.
        self.go("#admin", FakeUser(authorizations=["is_groups_admin"]))
        assert self.h.window.location.hash == "#admin"
        assert self.h.style("#admin") == "block"
        assert self.admin_stub.calls == ["load_game_groups"]

    def test_games_section_contributor_sees_forms_viewer_grid(self):
        self.go("#games", FakeUser(authorizations=["is_contributor"]))
        assert self.h.style("#add-game-container") == "block"
        assert self.h.style("#add-game-by-bgg-container") == "block"
        assert self.h.style("#csv-upload-container") == "block"
        # Contributor alone does not get the grid (needs is_viewer).
        assert self.h.style("#games-grid-container") != "block"
        assert self.grid_stub.calls == []

    def test_games_section_viewer_gets_grid_and_load(self):
        self.go("#games", FakeUser(authorizations=["is_viewer"]))
        assert self.h.style("#add-game-container") == "none"
        assert self.h.style("#games-grid-container") == "block"
        assert self.grid_stub.calls == ["load_games"]

    def test_games_section_unauthorized_redirects_to_about(self):
        self.go("#games", FakeUser(authorizations=["is_groups_admin"]))
        assert self.h.window.location.hash == "#about"
        assert self.grid_stub.calls == []

    def test_login_section_delegates_current_info(self):
        user = FakeUser(authorizations=["is_viewer"])
        self.go("#login", user)
        assert self.h.style("#login") == "block"
        assert self.login_stub.calls == [("display_user_info", user.current_user_info)]

    def test_game_night_section_requires_viewer(self):
        self.go("#game-night", FakeUser(authorizations=["is_contributor"]))
        assert self.h.window.location.hash == "#about"
        assert self.night_stub.calls == []

    def test_game_night_section_without_component_redirects(self):
        self.go("#game-night", FakeUser(authorizations=["is_viewer"]), game_night=None)
        assert self.h.style("#game-night") == "none"
        assert self.h.window.location.hash == "#about"

    # -- empty hash (the "/" landing page) ------------------------------------------

    def test_empty_hash_guest_goes_to_login(self):
        # Pin: the guest check is a case-SENSITIVE substring test for
        # "gamegroupguest" (navigation.py) — guest usernames are lowercase.
        guest = FakeUser(info={"username": "gamegroupguest-7", "authorizations": []})
        self.go("", guest)
        assert self.h.window.location.hash == "#login"

    def test_empty_hash_logged_in_viewer_goes_to_game_night(self):
        self.go("", FakeUser(authorizations=["is_viewer"]))
        assert self.h.window.location.hash == "#game-night"

    def test_empty_hash_logged_out_shows_about(self):
        self.go("", FakeUser(logged_in=False))
        assert self.h.style("#about") == "block"
        assert self.h.window.location.hash == ""
