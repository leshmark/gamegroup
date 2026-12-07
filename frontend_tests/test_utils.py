"""Unit tests for ``frontend/utils.py`` — the shared helpers every
component depends on."""

from harness import FakeUser, Harness


class TestUtils:
    def setup_method(self):
        self.h = Harness()
        self.h.setup()
        from utils import Utils

        self.utils = Utils()

    # -- rulespal_url ------------------------------------------------------

    def test_slug_from_title(self):
        assert (
            self.utils.rulespal_url("The Quest for El Dorado")
            == "https://www.rulespal.com/the-quest-for-el-dorado/rulebook"
        )

    def test_punctuation_collapses_to_single_hyphens(self):
        url = self.utils.rulespal_url("Pandemic: Legacy -- Second Edition!")
        assert url == "https://www.rulespal.com/pandemic-legacy-second-edition/rulebook"

    def test_title_with_no_alphanumerics_has_no_url(self):
        assert self.utils.rulespal_url("  !!?? ") == ""

    def test_unicode_letters_are_kept(self):
        url = self.utils.rulespal_url("Café Magic")
        assert url == "https://www.rulespal.com/café-magic/rulebook"

    # -- show_inline_notification -------------------------------------------

    def test_notification_writes_message_and_class(self):
        self.h.doc["admin-message"]
        self.utils.show_inline_notification("admin-message", "Saved!", "success")
        assert self.h.text("#admin-message") == "Saved!"
        assert self.h.get("#admin-message").className == "message success"
        assert len(self.h.timer.timeouts) == 1
        assert self.h.timer.timeouts[0][1] == 4000

    def test_notification_auto_hides_after_duration(self):
        self.utils.show_inline_notification("admin-message", "Oops", "error", 1000)
        assert self.h.text("#admin-message") == "Oops"
        self.h.fire_timeouts()
        assert self.h.text("#admin-message") == ""
        assert self.h.get("#admin-message").className == "message"

    def test_missing_message_div_is_a_silent_noop(self):
        self.utils.show_inline_notification("no-such-div", "hello")
        assert self.h.timer.timeouts == []

    # -- authorizations helpers ----------------------------------------------

    def test_authorizations_of_logged_out(self):
        assert self.utils.authorizations_of(None) == []
        assert self.utils.authorizations_of(FakeUser(info={})) == []

    def test_authorizations_of_returns_list(self):
        user = FakeUser(authorizations=["is_viewer", "is_contributor"])
        assert self.utils.authorizations_of(user) == ["is_viewer", "is_contributor"]

    def test_has_authorization_is_exact_token_membership(self):
        # Deliberate pin: token membership, NOT substring matching — an
        # is_groups_admin user must NOT satisfy has_authorization("is_admin")
        # (matches the backend's coarse require_admin semantics).
        groups_admin = FakeUser(authorizations=["is_groups_admin"])
        assert self.utils.has_authorization(groups_admin, "is_groups_admin")
        assert not self.utils.has_authorization(groups_admin, "is_admin")
        assert not self.utils.has_authorization(None, "is_viewer")

    # -- group_suffix ----------------------------------------------------------

    def test_group_suffix_empty_when_no_group_selected(self):
        assert self.utils.group_suffix() == ""
        assert self.utils.group_suffix(sep="?") == ""

    def test_group_suffix_uses_requested_separator(self):
        # The bare-& convention (see project notes): '?' for the first query
        # param, '&' for later ones.
        self.h.set_group("11111111-1111-4111-8111-111111111111")
        assert self.utils.group_suffix(sep="?") == "?game_group_id=11111111-1111-4111-8111-111111111111"
        assert self.utils.group_suffix() == "&game_group_id=11111111-1111-4111-8111-111111111111"
