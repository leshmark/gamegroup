"""Unit tests for ``frontend/user_admin.py`` — the admin panel: game-group
selector, users table, add/update/delete users, magic links, group CRUD
(including the logo upload round-trip), group membership and vote history.

Style: no module-level functions (project policy) — helpers are methods on
``TestUserAdmin`` or staticmethods on the ``Rows`` factory class.
"""

import base64

from harness import FakeUser, Harness

PNG_BYTES = b"\x89PNG-fake-logo"
BIG_BYTES = b"x" * (5 * 1024 * 1024 + 1)  # 5 MB + 1 byte


class Rows:
    """Payload factories for the group/user JSON shapes the backend returns."""

    @staticmethod
    def user(
        email="alice@example.com",
        username="alice",
        authorizations="is_viewer",
        created_at="2026-01-02T03:04:05.000Z",
    ):
        return {
            "email": email,
            "username": username,
            "authorizations": authorizations,
            "created_at": created_at,
        }

    @staticmethod
    def group(external_id="grp1", name="Weekers", member_count=2, **overrides):
        group = {
            "external_id": external_id,
            "name": name,
            "member_count": member_count,
        }
        group.update(overrides)
        return group


class TestUserAdmin:
    FULL = ["is_admin", "is_groups_admin"]

    def setup_method(self):
        self.h = Harness()
        self.h.setup()  # Page.STANDARD: every admin-section id is present
        self.h.set_token("tok")
        from user_admin import UserAdmin

        self.UserAdmin = UserAdmin
        self.admin = UserAdmin(FakeUser(authorizations=self.FULL))

    # -- helpers (methods on the class, per project policy) --------------------

    def notification(self):
        el = self.h.get("#admin-message")
        return el.text, el.attrs.get("class", "")

    def fire_group_load(self, groups):
        """load_game_groups() + canned 200 (leaves its users/history requests pending)."""
        self.admin.load_game_groups()
        self.h.respond(200, {"game_groups": groups}, index=0)

    def load_users_with(self, users):
        """load_users() + canned 200 for the users request (vote history left pending)."""
        self.admin.load_users()
        self.h.respond(200, {"users": users}, index=len(self.h.requests) - 2)

    def select_checkboxes(self, *usernames):
        for cb in self.h.all(".user-select-checkbox"):
            if cb.attrs.get("data-username") in usernames:
                cb.checked = True

    def set_group_image_files(self, *files):
        self.h.get("#group-image").files = list(files)

    # -- constructor & authorization gating ----------------------------------

    def test_constructor_wires_state_not_dom(self):
        guest = FakeUser(logged_in=False, authorizations=[])
        admin = self.UserAdmin(guest)
        assert admin.game_groups == []
        assert admin.current_group_id is None
        assert admin.group_form_mode is None
        assert admin._group_ui_bound is False
        assert admin.current_users == []
        assert admin.current_user is guest  # constructor DI, no App injection
        assert self.h.requests == []
        # Pin: __init__ binds NO DOM handlers at all; all wiring happens later
        # in render_group_selector / _bind_users_table_events.
        assert admin.has_authorization("is_admin") is False  # logged-out safe

    def test_is_groups_admin_is_not_is_admin(self):
        self.admin.current_user = FakeUser(authorizations=["is_groups_admin"])
        assert self.admin.has_authorization("is_groups_admin") is True
        # Pin: exact-membership semantics — "is_admin" is a *substring* of
        # "is_groups_admin", but authorization checks are list membership, so
        # a groups admin does NOT satisfy an "is_admin" check.
        assert self.admin.has_authorization("is_admin") is False

    # -- load_users -------------------------------------------------------------

    def test_load_users_url_scoped_by_group(self):
        self.admin.load_users()
        assert "Loading users..." in self.h.get("#users-list-container").innerHTML
        assert self.h.request(0).method == "GET"
        assert self.h.request(0).url == "http://api.test/api/v1/admin/user"
        assert self.h.request(0).headers["Authorization"] == "Bearer tok"
        # load_users ALWAYS chains a vote-history request.
        assert self.h.request(1).url == "http://api.test/api/v1/admin/vote-history"
        self.admin.current_group_id = "grp7"
        self.admin.load_users()
        assert self.h.request(2).url == "http://api.test/api/v1/admin/game-group/grp7/user"
        assert (
            self.h.request(3).url
            == "http://api.test/api/v1/admin/vote-history?game_group_id=grp7"
        )

    def test_users_table_renders_rows_badges_and_data_attrs(self):
        self.load_users_with(
            [
                Rows.user(),
                Rows.user(
                    email="gina@example.com",
                    username="gina",
                    authorizations="is_viewer,is_groups_admin",
                ),
            ]
        )
        html = self.h.get("#users-list-container").innerHTML
        assert 'data-email="alice@example.com"' in html
        assert 'data-username="gina"' in html
        assert 'data-authorizations="is_viewer,is_groups_admin"' in html
        assert 'class="user-auth-badge viewer"' in html
        assert 'class="user-auth-badge admin"' in html
        assert "2026-01-02" in html  # created_at truncated at "T"
        assert "gina@example.com" in html
        # Pin: badge classes are substring-matched — "is_groups_admin" gets
        # the "admin" badge because "admin" is inside the token.

    def test_empty_table_message_depends_on_group_selection(self):
        self.load_users_with([])
        assert "No users found." in self.h.get("#users-list-container").innerHTML
        self.admin.current_group_id = "grp1"
        self.load_users_with([])
        assert (
            "No users in this game group."
            in self.h.get("#users-list-container").innerHTML
        )

    def test_load_users_403_denies_without_table(self):
        self.admin.load_users()
        self.h.respond(403, index=0)
        assert (
            "Access denied. Admin privileges required."
            in self.h.get("#users-list-container").innerHTML
        )
        assert self.h.get("#add-user-btn") is None  # no table, no bound buttons

    def test_select_all_toggles_and_indeterminate(self):
        self.load_users_with([Rows.user(), Rows.user(username="bob", email="b@x.com")])
        select_all = self.h.get("#select-all-users")
        select_all.checked = True
        self.h.change("#select-all-users")
        assert all(cb.checked for cb in self.h.all(".user-select-checkbox"))
        one = self.h.all(".user-select-checkbox")[0]
        one.checked = False
        self.h.change(one)
        assert select_all.checked is False
        assert select_all.indeterminate is True  # partial selection

    # -- add user form ------------------------------------------------------------

    def test_add_user_form_show_and_cancel(self):
        self.load_users_with([Rows.user()])
        self.h.click("#add-user-btn")
        assert self.h.get("#add-user-form") is not None
        assert self.h.style("#add-user-btn") == "none"
        self.h.click("#cancel-add-user")
        assert self.h.get("#add-user-form") is None
        assert self.h.style("#add-user-btn") == ""

    def test_add_user_submit_requires_email_and_username(self):
        self.load_users_with([Rows.user()])
        self.h.click("#add-user-btn")
        self.h.submit("#add-user-form")
        assert self.notification() == (
            "Email and username are required.",
            "message error",
        )
        assert len(self.h.requests) == 2  # users + vote history only

    def test_add_user_submit_posts_scoped_body_then_reloads_groups(self):
        self.load_users_with([Rows.user()])
        self.admin.current_group_id = "grp1"
        self.h.click("#add-user-btn")
        self.h.set_value("#user-email", "  dana@example.com  ")
        self.h.set_value("#user-username", " dana ")
        self.h.set_checked("#user-is-viewer")
        self.h.set_checked("#user-is-admin")
        self.h.submit("#add-user-form")
        req = self.h.request(2)
        assert req.method == "POST"
        assert req.url == "http://api.test/api/v1/admin/user"
        assert self.h.request_body_json(2) == {
            "email": "dana@example.com",
            "username": "dana",
            "is_viewer": True,
            "is_contributor": False,
            "is_admin": True,
            "is_groups_admin": False,
            "game_group_id": "grp1",  # created directly in the selected group
        }
        self.h.respond(200, index=2)
        assert self.notification() == (
            "User 'dana' added successfully!",
            "message success",
        )
        assert self.h.get("#add-user-form") is None
        # Success reloads the GROUP LIST (which chains users + history).
        assert self.h.request(3).url == "http://api.test/api/v1/admin/game-group"

    def test_add_user_without_group_omits_game_group_id(self):
        self.load_users_with([Rows.user()])
        self.h.click("#add-user-btn")
        self.h.set_value("#user-email", "dana@example.com")
        self.h.set_value("#user-username", "dana")
        self.h.submit("#add-user-form")
        assert "game_group_id" not in self.h.request_body_json(2)

    def test_add_user_failure_detail_and_status(self):
        self.load_users_with([Rows.user()])
        self.h.click("#add-user-btn")
        self.h.set_value("#user-email", "dana@example.com")
        self.h.set_value("#user-username", "dana")
        self.h.submit("#add-user-form")
        self.h.respond(500, {"detail": "dupe"}, index=2)
        assert self.notification() == ("Failed to add user: dupe", "message error")
        self.h.submit("#add-user-form")
        self.h.respond(500, text="not json", index=3)
        assert self.notification() == (
            "Failed to add user. Status: 500",
            "message error",
        )

    # -- update authorizations form ----------------------------------------------

    def open_update_form(self, users=("alice", "bob")):
        self.load_users_with(
            [
                Rows.user(),
                Rows.user(
                    email="bob@example.com",
                    username="bob",
                    authorizations="is_viewer,is_contributor",
                ),
            ]
        )
        self.select_checkboxes(*users)
        self.h.click("#update-auth-btn")

    def test_update_auth_form_requires_selection(self):
        self.load_users_with([Rows.user()])
        self.h.click("#update-auth-btn")
        assert self.notification() == (
            "Please select at least one user to update.",
            "message error",
        )
        assert self.h.get("#update-auth-form") is None

    def test_update_auth_form_prechecks_only_shared_tokens(self):
        # alice: "is_viewer" only; bob: "is_viewer,is_groups_admin".
        self.load_users_with(
            [
                Rows.user(),
                Rows.user(
                    email="gina@example.com",
                    username="gina",
                    authorizations="is_viewer,is_groups_admin",
                ),
            ]
        )
        self.select_checkboxes("alice", "gina")
        self.h.click("#update-auth-btn")
        assert self.h.get("#update-is-viewer").checked is True  # shared by both
        assert self.h.get("#update-is-contributor").checked is False
        assert self.h.get("#update-is-admin").checked is False
        # Pin: token membership, not substring — gina's "is_groups_admin"
        # contains "is_admin" but the Admin box is still NOT pre-checked.
        assert self.h.get("#update-is-groups-admin").checked is False
        assert self.h.style("#update-auth-btn") == "none"

    def test_update_auth_comma_split_has_no_strip(self):
        # Quirk pin: the "all selected users share this token" check splits on
        # "," WITHOUT stripping, so authorizations stored as "is_viewer,
        # is_contributor" (with a space) never pre-check is_contributor.
        self.load_users_with(
            [
                Rows.user(authorizations="is_viewer, is_contributor"),
                Rows.user(username="bob", email="b@x.com", authorizations="is_viewer,is_contributor"),
            ]
        )
        self.select_checkboxes("alice", "bob")
        self.h.click("#update-auth-btn")
        assert self.h.get("#update-is-viewer").checked is True
        assert self.h.get("#update-is-contributor").checked is False

    def test_update_auth_submit_aggregates_mixed_results(self):
        self.open_update_form()
        self.h.set_checked("#update-is-viewer")
        self.h.submit("#update-auth-form")
        assert len(self.h.requests) == 4
        # Pin: authorizations are POSTed to the global upsert URL even when a
        # group is selected — group scoping travels only in the body.
        for i in (2, 3):
            assert self.h.request(i).method == "POST"
            assert self.h.request(i).url == "http://api.test/api/v1/admin/user"
            assert "game_group_id" not in self.h.request_body_json(i)
        # done-counter: nothing happens until every request has completed.
        self.h.respond(200, index=2)
        assert self.notification() == ("", "message")
        assert len(self.h.requests) == 4
        old_btn = self.h.get("#update-auth-btn")
        self.h.respond(400, {"detail": "boom"}, index=3)
        assert self.notification() == ("Updated 1 user(s). Failed: 1", "message error")
        # One notification, then hide + reload (users + vote history).
        assert self.h.get("#update-auth-form") is None
        assert old_btn.style.display == ""  # button un-hidden before the table reload
        assert len(self.h.requests) == 6
        assert self.h.request(4).url == "http://api.test/api/v1/admin/user"

    def test_update_auth_submit_includes_game_group_id_when_group_selected(self):
        self.open_update_form()
        self.admin.current_group_id = "grp1"
        self.h.submit("#update-auth-form")
        assert self.h.request(2).url == "http://api.test/api/v1/admin/user"
        assert self.h.request_body_json(2)["game_group_id"] == "grp1"

    def test_update_auth_all_success(self):
        self.open_update_form()
        self.h.submit("#update-auth-form")
        self.h.respond(200, index=2)
        self.h.respond(200, index=3)
        assert self.notification() == (
            "Successfully updated 2 user(s)",
            "message success",
        )

    def test_update_auth_all_failed_shows_first_failure(self):
        self.open_update_form()
        self.h.submit("#update-auth-form")
        self.h.respond(500, text="oops", index=2)
        self.h.respond(500, text="oops", index=3)
        assert self.notification() == (
            "Failed to update all users. alice: Status 500",
            "message error",
        )

    def test_update_auth_submit_alerts_when_selection_cleared(self):
        self.open_update_form()
        for cb in self.h.all(".user-select-checkbox"):
            cb.checked = False
        self.h.submit("#update-auth-form")
        # Pin: this guard uses window.alert, unlike every other error path,
        # which is an inline #admin-message notification.
        assert self.h.alerts() == ["No users selected."]
        assert self.notification() == ("", "message")
        assert len(self.h.requests) == 2

    # -- delete selected users -----------------------------------------------------

    def test_delete_users_requires_selection(self):
        self.load_users_with([Rows.user()])
        self.h.click("#delete-selected-users-btn")
        assert self.notification() == (
            "Please select at least one user to delete.",
            "message error",
        )
        assert self.h.window.confirm_messages == []

    def test_delete_users_confirm_gate(self):
        self.load_users_with([Rows.user()])
        self.select_checkboxes("alice")
        self.h.window.confirms = [False]
        self.h.click("#delete-selected-users-btn")
        assert self.h.window.confirm_messages == [
            "Are you sure you want to delete 1 user(s)?\n\nUsers: alice"
        ]
        assert len(self.h.requests) == 2  # no DELETE fired

    def test_delete_users_success_issues_per_username_delete_then_reloads(self):
        self.load_users_with(
            [Rows.user(), Rows.user(username="bob", email="b@x.com")]
        )
        self.select_checkboxes("alice", "bob")
        self.h.click("#delete-selected-users-btn")
        # Pin: usernames are interpolated raw into the DELETE URL — no URL
        # encoding, so a username with spaces/specials would mangle the path.
        assert self.h.request(2).method == "DELETE"
        assert self.h.request(2).url == "http://api.test/api/v1/admin/user/alice"
        assert self.h.request(3).url == "http://api.test/api/v1/admin/user/bob"
        self.h.respond(200, index=2)
        assert self.notification() == ("", "message")  # waits for all to finish
        self.h.respond(200, index=3)
        assert self.notification() == (
            "Successfully deleted 2 user(s).",
            "message success",
        )
        assert len(self.h.requests) == 6  # reload: users + vote history
        assert self.h.request(4).url == "http://api.test/api/v1/admin/user"

    def test_delete_users_all_failed_prefers_detail(self):
        self.load_users_with(
            [Rows.user(), Rows.user(username="bob", email="b@x.com")]
        )
        self.select_checkboxes("alice", "bob")
        self.h.click("#delete-selected-users-btn")
        self.h.respond(403, {"detail": "nope"}, index=2)
        self.h.respond(500, text="not json", index=3)
        assert self.notification() == (
            "Failed to delete all users. alice: nope",
            "message error",
        )

    def test_delete_users_mixed_counts(self):
        self.load_users_with(
            [Rows.user(), Rows.user(username="bob", email="b@x.com")]
        )
        self.select_checkboxes("alice", "bob")
        self.h.click("#delete-selected-users-btn")
        self.h.respond(200, index=2)
        self.h.respond(403, {"detail": "nope"}, index=3)
        assert self.notification() == ("Deleted 1 user(s). Failed: 1", "message error")

    # -- magic link --------------------------------------------------------------------

    def test_magic_link_requires_exactly_one_selection(self):
        self.load_users_with(
            [Rows.user(), Rows.user(username="bob", email="b@x.com")]
        )
        self.h.click("#get-magic-link-btn")
        assert self.notification() == (
            "Please select exactly one user to generate a login link.",
            "message error",
        )
        self.select_checkboxes("alice", "bob")
        self.h.click("#get-magic-link-btn")
        assert self.notification()[0] == (
            "Please select exactly one user to generate a login link."
        )
        assert len(self.h.requests) == 2

    def test_magic_link_panel_copy_and_close(self):
        self.load_users_with([Rows.user()])
        self.select_checkboxes("alice")
        self.h.click("#get-magic-link-btn")
        req = self.h.request(2)
        assert req.method == "POST"
        assert req.url == "http://api.test/api/v1/admin/user/magic-link"
        assert self.h.request_body_json(2) == {"email": "alice@example.com"}
        self.h.respond(200, {"magic_link": "https://login.test/abc"}, index=2)
        assert self.h.value("#magic-link-display") == "https://login.test/abc"
        assert self.h.style("#get-magic-link-btn") == "none"
        self.h.click("#copy-magic-link-btn")
        assert self.h.window.navigator.clipboard.written == ["https://login.test/abc"]
        assert self.h.text("#copy-magic-link-btn") == "Copied!"
        assert len(self.h.timer.timeouts) == 1
        assert self.h.timer.timeouts[0][1] == 2000
        self.h.fire_timeouts()
        assert self.h.text("#copy-magic-link-btn") == "Copy"
        self.h.click("#close-magic-link")
        assert self.h.get("#add-user-form-container").innerHTML == ""
        assert self.h.style("#get-magic-link-btn") == ""

    def test_magic_link_missing_link_in_response(self):
        self.load_users_with([Rows.user()])
        self.select_checkboxes("alice")
        self.h.click("#get-magic-link-btn")
        self.h.respond(200, {}, index=2)
        assert self.notification() == (
            "No magic link returned from server.",
            "message error",
        )
        assert self.h.get("#magic-link-display") is None

    def test_magic_link_failure_detail_and_status(self):
        self.load_users_with([Rows.user()])
        self.select_checkboxes("alice")
        self.h.click("#get-magic-link-btn")
        self.h.respond(500, {"detail": "nope"}, index=2)
        assert self.notification() == (
            "Failed to generate link: nope",
            "message error",
        )
        self.h.click("#get-magic-link-btn")
        self.h.respond(500, text="not json", index=3)
        assert self.notification() == (
            "Failed to generate link. Status: 500",
            "message error",
        )

    # -- game groups: loading & selector ----------------------------------------------

    def test_load_game_groups_selects_default_and_chains_loads(self):
        groups = [
            Rows.group(external_id="d1", name="Default", member_count=1),
            Rows.group(external_id="grp1", name="Weekers", member_count=2),
        ]
        self.fire_group_load(groups)
        assert self.admin.game_groups == groups
        assert self.admin.current_group_id == "d1"  # Default fallback
        assert self.h.value("#group-select") == "d1"
        options = self.h.get("#group-select").innerHTML
        assert "Default (1)" in options and "Weekers (2)" in options
        assert len(self.h.requests) == 3  # groups -> users -> vote history
        assert self.h.request(1).url == "http://api.test/api/v1/admin/game-group/d1/user"
        assert self.h.style("#new-group-btn") == ""  # groups admin sees CRUD

    def test_group_selection_fallback_chain(self):
        groups = [
            Rows.group(external_id="grp1", name="Alpha"),
            Rows.group(external_id="grp2", name="Beta"),
        ]
        self.fire_group_load(groups)
        assert self.admin.current_group_id == "grp1"  # no Default -> first
        self.admin.current_group_id = "grp2"
        self.fire_group_load(groups)
        assert self.admin.current_group_id == "grp2"  # keep current when present
        self.admin.current_group_id = "gone"
        self.fire_group_load(groups)
        assert self.admin.current_group_id == "grp1"  # vanished -> fallback

    def test_group_selector_change_switches_group(self):
        self.fire_group_load([Rows.group(external_id="d1", name="Default")])
        assert self.h.request(1).url.endswith("/game-group/d1/user")
        self.h.set_value("#group-select", "grpX")
        self.h.change("#group-select")
        assert self.admin.current_group_id == "grpX"
        assert self.h.request(3).url == (
            "http://api.test/api/v1/admin/game-group/grpX/user"
        )

    def test_group_ui_bound_only_once(self):
        self.fire_group_load([Rows.group()])
        self.fire_group_load([Rows.group()])
        assert len(self.h.get("#new-group-btn").handlers_for("click")) == 1
        assert len(self.h.get("#group-select").handlers_for("change")) == 1

    def test_non_200_groups_still_chains_load_users(self):
        self.admin.load_game_groups()
        self.h.respond(500, index=0)
        assert self.notification() == (
            "Failed to load game groups.",
            "message error",
        )
        # Quirk pin: the error branch STILL calls load_users() — users and
        # vote-history requests fire even though the group fetch failed.
        assert len(self.h.requests) == 3
        assert self.h.request(1).url == "http://api.test/api/v1/admin/user"

    def test_non_200_groups_still_gates_static_group_buttons_by_role(self):
        # A groups-admin-only user gets a 403 on the group list read, but the
        # empty selector must still render so the static group buttons (their
        # working mutations) are shown — not left in the raw index.html state.
        self.admin.current_user = FakeUser(authorizations=["is_groups_admin"])
        self.admin.load_game_groups()
        self.h.respond(403, index=0)
        assert self.h.get("#group-select").innerHTML == ""
        assert self.h.style("#new-group-btn") == ""
        assert self.h.style("#edit-group-btn") == ""
        assert self.h.style("#delete-group-btn") == ""

    def test_plain_admin_gets_hidden_group_buttons_and_no_membership_buttons(self):
        self.admin.current_user = FakeUser(authorizations=["is_admin"])
        # Pin: exact-membership again — having "is_admin" does NOT grant the
        # "is_groups_admin" check that drives group CRUD buttons.
        self.fire_group_load([Rows.group()])
        assert self.h.style("#new-group-btn") == "none"
        assert self.h.style("#edit-group-btn") == "none"
        assert self.h.style("#delete-group-btn") == "none"
        # current_group_id is set (grp1) but membership buttons are gated on
        # is_groups_admin too:
        self.load_users_with([Rows.user()])
        assert self.h.get("#add-existing-user-btn") is None
        assert self.h.get("#remove-from-group-btn") is None

    def test_membership_buttons_require_group_and_groups_admin(self):
        self.fire_group_load([Rows.group()])
        self.load_users_with([Rows.user()])
        assert self.h.get("#add-existing-user-btn") is not None
        assert self.h.get("#remove-from-group-btn") is not None

    def test_user_crud_buttons_require_is_admin(self):
        # Pin: Add User / Delete Selected / Update Authorizations / Get Login
        # Link hit /admin/user endpoints that require is_admin — a
        # groups-admin-only user gets no user mutation controls at all.
        self.admin.current_user = FakeUser(authorizations=["is_groups_admin"])
        self.fire_group_load([Rows.group()])
        self.load_users_with([Rows.user()])
        assert self.h.get("#add-user-btn") is None
        assert self.h.get("#delete-selected-users-btn") is None
        assert self.h.get("#update-auth-btn") is None
        assert self.h.get("#get-magic-link-btn") is None
        # …while their group membership buttons stay available.
        assert self.h.get("#add-existing-user-btn") is not None

    # -- group form: create / edit -------------------------------------------------------

    def test_group_form_create_flow(self):
        self.fire_group_load([Rows.group()])
        self.h.click("#new-group-btn")
        assert self.admin.group_form_mode == "new"
        assert "New Game Group" in self.h.get("#group-form-container").innerHTML
        self.h.set_value("#group-name", "  New Group  ")
        self.h.submit("#group-form")
        req = self.h.request(3)
        assert req.method == "POST"
        assert req.url == "http://api.test/api/v1/admin/game-group"
        # Create body carries NO external_id.
        assert self.h.request_body_json(3) == {
            "name": "New Group",
            "description": "",
        }
        self.h.respond(200, index=3)
        assert self.notification() == (
            "Game group 'New Group' saved successfully!",
            "message success",
        )
        assert self.h.get("#group-form") is None
        assert self.admin.group_form_mode is None
        assert self.h.request(4).url == "http://api.test/api/v1/admin/game-group"

    def test_group_form_name_required(self):
        self.fire_group_load([Rows.group()])
        self.h.click("#new-group-btn")
        self.h.submit("#group-form")
        assert self.notification() == ("Group name is required.", "message error")
        assert len(self.h.requests) == 3

    def test_group_form_edit_prefills_and_sends_external_id(self):
        self.fire_group_load(
            [Rows.group(name="Weekers", description="Fun nights", has_image=True)]
        )
        self.h.click("#edit-group-btn")
        assert self.admin.group_form_mode == "edit"
        html = self.h.get("#group-form-container").innerHTML
        assert "Edit Game Group: Weekers" in html
        assert self.h.value("#group-name") == "Weekers"
        assert self.h.value("#group-description") == "Fun nights"
        # has_image -> preview pointing at the public image endpoint.
        assert "/api/v1/auth/game-group/grp1/image" in html
        self.h.submit("#group-form")
        body = self.h.request_body_json(3)
        # Edit mode (and ONLY edit mode) includes external_id.
        assert body["external_id"] == "grp1"

    def test_group_form_edit_without_current_group_notifies(self):
        self.fire_group_load([Rows.group(external_id="zzz")])
        self.admin.current_group_id = "gone"
        self.h.click("#edit-group-btn")
        assert self.notification() == (
            "Select a game group to edit first.",
            "message error",
        )
        assert self.h.get("#group-form") is None

    def test_group_form_image_validation_size_and_type(self):
        self.fire_group_load([Rows.group()])
        self.h.click("#new-group-btn")
        self.h.set_value("#group-name", "Pic")
        self.set_group_image_files(self.h.make_file("big.png", BIG_BYTES))
        self.h.submit("#group-form")
        assert self.notification() == (
            "Image exceeds the 5 MB limit.",
            "message error",
        )
        assert len(self.h.requests) == 3  # the group POST was aborted
        self.set_group_image_files(
            self.h.make_file("doc.pdf", b"pdf", content_type="application/pdf")
        )
        self.h.submit("#group-form")
        assert self.notification() == ("Please choose an image file.", "message error")
        assert len(self.h.requests) == 3

    def test_group_image_upload_round_trip(self):
        self.fire_group_load([Rows.group()])
        self.h.click("#new-group-btn")
        self.h.set_value("#group-name", "Pic")
        self.set_group_image_files(self.h.make_file("logo.png", PNG_BYTES))
        self.h.submit("#group-form")
        # Pin: the upsert response key read for the follow-up upload is
        # "group_id" (NOT "external_id").
        self.h.respond(200, {"group_id": "g9"}, index=3)
        assert self.h.window.eval_calls == ["new FileReader()"]  # Brython idiom
        upload = self.h.request(4)
        assert upload.method == "POST"
        assert upload.url == "http://api.test/api/v1/admin/game-group/g9/image"
        body = self.h.request_body_json(4)
        assert body["image_base64"] == base64.b64encode(PNG_BYTES).decode("ascii")
        assert body["content_type"] == "image/png"
        self.h.respond(200, index=4)
        assert self.notification() == ("Group image uploaded!", "message success")
        assert [ev.name for ev in self.h.window.events] == ["group-image-updated"]
        assert self.h.get("#group-form") is None
        assert self.h.request(5).url == "http://api.test/api/v1/admin/game-group"

    def test_group_upload_falls_back_to_current_group_id(self):
        # Quirk pin: on create the upload URL uses response key "group_id";
        # anything else (e.g. "external_id") is ignored and the stale
        # current_group_id (None on a fresh panel) lands in the URL literally.
        self.admin.show_group_form("new")
        self.h.set_value("#group-name", "Pic")
        self.set_group_image_files(self.h.make_file("logo.png", PNG_BYTES))
        self.h.submit("#group-form")
        self.h.respond(200, {"external_id": "g5"}, index=0)
        assert self.h.request(1).url == (
            "http://api.test/api/v1/admin/game-group/None/image"
        )

    def test_group_save_failure_messages(self):
        self.fire_group_load([Rows.group()])
        self.h.click("#new-group-btn")
        self.h.set_value("#group-name", "X")
        self.h.submit("#group-form")
        self.h.respond(500, {"detail": "dupe"}, index=3)
        assert self.notification() == (
            "Failed to save game group: dupe",
            "message error",
        )
        self.h.submit("#group-form")
        self.h.respond(502, text="bad gateway", index=4)
        assert self.notification() == (
            "Failed to save game group. Status: 502",
            "message error",
        )

    def test_group_image_upload_failure(self):
        self.admin.show_group_form("new")
        self.h.set_value("#group-name", "Pic")
        self.set_group_image_files(self.h.make_file("logo.png", PNG_BYTES))
        self.h.submit("#group-form")
        self.h.respond(200, {"group_id": "g9"}, index=0)
        self.h.respond(500, {"detail": "too big"}, index=1)
        assert self.notification() == (
            "Failed to upload group image: too big",
            "message error",
        )
        assert self.h.window.events == []  # no nav-refresh event on failure

    # -- delete group -----------------------------------------------------------------------

    def test_delete_group_guards(self):
        # no group selected
        self.admin.delete_selected_group()
        assert self.notification() == (
            "Select a game group to delete first.",
            "message error",
        )
        # Default is protected
        self.fire_group_load([Rows.group(external_id="d1", name="Default")])
        self.h.click("#delete-group-btn")
        assert self.notification() == (
            "The Default game group cannot be deleted.",
            "message error",
        )
        assert self.h.window.confirm_messages == []
        assert len(self.h.requests) == 3

    def test_delete_group_confirm_gate(self):
        self.fire_group_load([Rows.group(name="Weekers")])
        self.h.window.confirms = [False]
        self.h.click("#delete-group-btn")
        assert self.h.window.confirm_messages == [
            "Are you sure you want to delete game group 'Weekers'?\n\n"
            "Its memberships will be removed. Groups with recorded "
            "activity cannot be deleted."
        ]
        assert len(self.h.requests) == 3

    def test_delete_group_success_reloads_and_clears_selection(self):
        self.fire_group_load([Rows.group(name="Weekers")])
        self.h.click("#delete-group-btn")
        req = self.h.request(3)
        assert req.method == "DELETE"
        assert req.url == "http://api.test/api/v1/admin/game-group/grp1"
        self.h.respond(200, index=3)
        assert self.notification() == (
            "Game group 'Weekers' deleted successfully!",
            "message success",
        )
        assert self.admin.current_group_id is None
        assert self.h.request(4).url == "http://api.test/api/v1/admin/game-group"

    def test_delete_group_failure_detail(self):
        self.fire_group_load([Rows.group(name="Weekers")])
        self.h.click("#delete-group-btn")
        self.h.respond(409, {"detail": "has activity"}, index=3)
        assert self.notification() == (
            "Failed to delete game group: has activity",
            "message error",
        )
        assert self.admin.current_group_id == "grp1"

    # -- add existing user to group --------------------------------------------------------

    def test_add_existing_requires_group(self):
        self.admin.show_add_existing_user_form()
        assert self.notification() == ("Select a game group first.", "message error")
        assert self.h.requests == []

    def open_add_existing_form(self, member=True):
        self.fire_group_load([Rows.group()])
        members = [Rows.user()] if member else []
        self.load_users_with(members)  # self.admin.current_users = members
        self.h.click("#add-existing-user-btn")

    def test_add_existing_form_lists_only_non_members(self):
        self.open_add_existing_form(member=True)
        # The GET (all accounts, limit=1000) is always the freshest request:
        # each load_users chains a vote-history request behind it.
        req = self.h.request(-1)
        assert req.method == "GET"
        assert req.url == "http://api.test/api/v1/admin/user?limit=1000"
        self.h.respond(
            200,
            {
                "users": [
                    Rows.user(),  # already a member (same email as current_users)
                    Rows.user(email="out@x.com", username="out"),
                ]
            },
            index=-1,
        )
        html = self.h.get("#add-user-form-container").innerHTML
        assert "Add Existing User to Group: Weekers" in html
        assert 'value="out@x.com"' in html
        assert 'value="alice@example.com"' not in html  # member excluded

    def test_add_existing_form_all_members_message(self):
        self.open_add_existing_form(member=True)
        self.h.respond(200, {"users": [Rows.user()]}, index=-1)
        assert (
            self.h.get("#add-user-form-container").innerHTML
            == "<p>All existing users are already members of this group.</p>"
        )

    def test_add_existing_form_failure_clears_container(self):
        self.open_add_existing_form(member=False)
        assert "Loading users..." in self.h.get("#add-user-form-container").innerHTML
        self.h.respond(500, index=-1)
        assert self.h.get("#add-user-form-container").innerHTML == ""
        assert self.notification() == ("Failed to load users.", "message error")

    def fill_add_existing_form(self):
        self.open_add_existing_form(member=True)
        self.h.respond(
            200,
            {"users": [Rows.user(), Rows.user(email="out@x.com", username="out")]},
            index=-1,
        )

    def test_add_existing_submit_accepts_201(self):
        # 201 since the response-models change; 200 tolerated for rollout.
        self.fill_add_existing_form()
        self.h.set_value("#existing-user-select", " out@x.com ")  # .value.strip()
        self.h.submit("#add-existing-user-form")
        req = self.h.request(-1)
        assert req.method == "POST"
        assert req.url == "http://api.test/api/v1/admin/game-group/grp1/user"
        assert self.h.request_body_json(-1) == {"email": "out@x.com"}
        self.h.respond(201, index=-1)
        assert self.notification() == (
            "User 'out@x.com' added to the group!",
            "message success",
        )
        assert self.h.get("#add-existing-user-form") is None
        assert self.h.request(-1).url == "http://api.test/api/v1/admin/game-group"

    def test_add_existing_submit_also_accepts_200(self):
        self.fill_add_existing_form()
        self.h.set_value("#existing-user-select", "out@x.com")
        self.h.submit("#add-existing-user-form")
        self.h.respond(200, index=-1)
        assert self.notification() == (
            "User 'out@x.com' added to the group!",
            "message success",
        )

    def test_add_existing_submit_409_detail(self):
        # already-a-member now arrives as 409 and its detail is surfaced.
        self.fill_add_existing_form()
        self.h.set_value("#existing-user-select", "out@x.com")
        self.h.submit("#add-existing-user-form")
        self.h.respond(409, {"detail": "already a member"}, index=-1)
        assert self.notification() == (
            "Failed to add user to group: already a member",
            "message error",
        )

    def test_add_existing_submit_empty_select_notifies(self):
        self.fill_add_existing_form()
        self.h.set_value("#existing-user-select", "")
        before = len(self.h.requests)
        self.h.submit("#add-existing-user-form")
        assert self.notification() == ("Please choose a user.", "message error")
        assert len(self.h.requests) == before  # no POST

    # -- remove selected from group --------------------------------------------------------

    def test_remove_from_group_requires_group(self):
        self.admin.remove_selected_from_group()
        assert self.notification() == ("Select a game group first.", "message error")

    def test_remove_from_group_requires_selection(self):
        self.fire_group_load([Rows.group()])
        self.load_users_with([Rows.user()])
        self.h.click("#remove-from-group-btn")
        assert self.notification() == (
            "Please select at least one user to remove from the group.",
            "message error",
        )
        assert self.h.window.confirm_messages == []

    def test_remove_from_group_confirm_gate(self):
        self.fire_group_load([Rows.group(name="Weekers")])
        self.load_users_with([Rows.user()])
        self.select_checkboxes("alice")
        self.h.window.confirms = [False]
        self.h.click("#remove-from-group-btn")
        assert self.h.window.confirm_messages == [
            "Remove 1 user(s) from game group 'Weekers'?\n\n"
            "Users: alice\n\nTheir accounts are kept."
        ]
        # groups + users + history (from fire_group_load), users + history
        # (from load_users_with) — and no DELETE.
        assert len(self.h.requests) == 5

    def test_remove_from_group_success_and_reload(self):
        self.fire_group_load([Rows.group()])
        self.load_users_with([Rows.user()])
        self.select_checkboxes("alice")
        self.h.click("#remove-from-group-btn")
        req = self.h.request(-1)
        assert req.method == "DELETE"
        assert req.url == (
            "http://api.test/api/v1/admin/game-group/grp1/user/alice@example.com"
        )
        self.h.respond(200, index=-1)
        assert self.notification() == (
            "Removed 1 user(s) from the group.",
            "message success",
        )
        # Completion always re-reads the group list.
        assert self.h.request(-1).url == "http://api.test/api/v1/admin/game-group"

    def test_remove_from_group_failure_ignores_detail(self):
        # Quirk pin: the remove path never parses the JSON body — the failure
        # line is always "{email}: Status {status}" even when a "detail" is
        # available (unlike delete_selected_users, which shows the detail).
        self.fire_group_load([Rows.group()])
        self.load_users_with(
            [Rows.user(), Rows.user(username="bob", email="b@x.com")]
        )
        self.select_checkboxes("alice", "bob")
        self.h.click("#remove-from-group-btn")
        first, second = len(self.h.requests) - 2, len(self.h.requests) - 1
        self.h.respond(200, index=first)
        self.h.respond(403, {"detail": "last member"}, index=second)
        assert self.notification() == (
            "Removed 1 user(s). Failed: 1",
            "message error",
        )
        # Second round, all failing — the line stays "email: Status N" even
        # though the body carries a detail.
        self.h.click("#remove-from-group-btn")  # selection is still checked
        third, fourth = len(self.h.requests) - 2, len(self.h.requests) - 1
        self.h.respond(403, {"detail": "last member"}, index=third)
        self.h.respond(403, {"detail": "last member"}, index=fourth)
        assert self.notification() == (
            "Failed to remove users from the group. alice@example.com: Status 403",
            "message error",
        )

    # -- vote history ----------------------------------------------------------------------

    def test_vote_history_filters_zero_totals(self):
        self.admin.load_vote_history()
        assert "Loading vote history..." in self.h.get(
            "#vote-history-container"
        ).innerHTML
        self.h.respond(
            200,
            {
                "weeks": ["w1", "w2"],
                "games": [
                    {
                        "title": "El Dorado",
                        "weekly_votes": [{"vote_count": 3}, {"vote_count": 1}],
                    },
                    {"title": "Zero", "weekly_votes": [{"vote_count": 0}]},
                ],
            },
            index=0,
        )
        html = self.h.get("#vote-history-container").innerHTML
        assert "El Dorado" in html and "Zero" not in html
        assert '<span class="vote-total-value">4</span>' in html
        assert "width: 100.0%" in html  # bar scaled to the max total

    def test_vote_history_all_zero_message(self):
        self.admin.load_vote_history()
        self.h.respond(
            200,
            {"weeks": [], "games": [{"title": "Z", "weekly_votes": [{"vote_count": 0}]}]},
            index=0,
        )
        assert (
            "No votes recorded in the last 12 weeks."
            in self.h.get("#vote-history-container").innerHTML
        )

    def test_vote_history_failure(self):
        self.admin.load_vote_history()
        self.h.respond(500, index=0)
        assert (
            "Failed to load vote history. Status: 500"
            in self.h.get("#vote-history-container").innerHTML
        )
