"""Unit tests for ``frontend/user_login.py`` — form wiring, tab switching,
remember-email persistence, logout, and the user-info badge renderer."""

from harness import FakeUser, Harness


class SpyAuth:
    """Stands in for Auth: records what UserLogin hands over."""

    def __init__(self):
        self.login_calls = []
        self.pin_calls = []

    def submit_login_request(self, email, email_input, message_div, submit_btn):
        self.login_calls.append((email, email_input, message_div, submit_btn))

    def submit_pin_login_request(self, email, pin, email_input, pin_input, message_div, submit_btn):
        self.pin_calls.append((email, pin, email_input, pin_input, message_div, submit_btn))


class TestUserLogin:
    def setup_method(self):
        self.h = Harness()
        self.h.setup()
        from user_login import UserLogin

        self.user = FakeUser()
        self.spy = SpyAuth()
        self.login = UserLogin(self.spy, self.user)

    def test_init_binds_all_five_static_widgets(self):
        for selector, event in [
            ("#login-form", "submit"),
            ("#pin-login-form", "submit"),
            ("#logout-btn", "click"),
            ("#tab-magic-link", "click"),
            ("#tab-pin", "click"),
        ]:
            assert self.h.get(selector).handlers_for(event), f"{selector} missing {event}"

    def test_remembered_email_prepopulates_fields(self):
        self.h.setup()  # fresh page/storage
        self.h.storage["remember_email"] = "ada@example.com"
        from user_login import UserLogin

        UserLogin(self.spy, FakeUser())
        assert self.h.value("#email") == "ada@example.com"
        assert self.h.value("#pin-email") == "ada@example.com"
        assert self.h.get("#remember-email").checked is True

    def test_login_validation(self):
        self.h.submit("#login-form")
        assert self.h.text("#login-message") == "Please enter a valid email address"
        assert self.h.get("#login-message").className == "message error"
        assert self.spy.login_calls == []

    def test_login_saves_remembered_email_and_delegates(self):
        self.h.set_value("#email", " ada@example.com ")
        self.h.get("#remember-email").checked = True
        self.h.storage["link_verification_semaphore"] = "true"
        self.h.set_token("stale-token")
        self.h.submit("#login-form")
        assert self.h.storage["remember_email"] == "ada@example.com"  # stripped
        # Login resets any in-flight auth flow.
        assert "link_verification_semaphore" not in self.h.storage
        assert "auth_token" not in self.h.storage
        assert self.spy.login_calls[0][0] == "ada@example.com"

    def test_unchecking_remember_clears_stored_email(self):
        self.h.storage["remember_email"] = "old@example.com"
        self.h.get("#remember-email").checked = False
        self.h.set_value("#email", "new@example.com")
        self.h.submit("#login-form")
        assert "remember_email" not in self.h.storage

    def test_pin_login_validation(self):
        self.h.set_value("#pin-email", "ada@example.com")
        self.h.submit("#pin-login-form")
        assert self.h.text("#login-message") == "Please enter your PIN"

        self.h.setup()
        from user_login import UserLogin

        UserLogin(self.spy, FakeUser())
        self.h.set_value("#pin-input", "12345")
        self.h.submit("#pin-login-form")
        assert self.h.text("#login-message") == "Please enter your email address"

    def test_pin_login_delegates(self):
        self.h.set_value("#pin-email", "ada@example.com")
        self.h.set_value("#pin-input", "12345")
        self.h.submit("#pin-login-form")
        email, pin = self.spy.pin_calls[0][:2]
        assert (email, pin) == ("ada@example.com", "12345")

    def test_tab_switching_toggles_forms_and_classes(self):
        self.h.click("#tab-pin")
        assert self.h.style("#login-form") == "none"
        assert self.h.style("#pin-login-form") == ""
        assert self.h.get("#tab-pin").className == "login-tab active"
        assert self.h.get("#tab-magic-link").className == "login-tab"

        self.h.click("#tab-magic-link")
        assert self.h.style("#login-form") == ""
        assert self.h.get("#tab-magic-link").className == "login-tab active"
        assert self.h.text("#login-message") == ""

    def test_logout_clears_state_and_redirects_home(self):
        self.h.set_token("jwt")
        self.h.click("#logout-btn")
        assert "auth_token" not in self.h.storage
        assert self.user.current_user_info == {}
        assert self.h.window.location.href == "/#home"

    def test_display_user_info_badges(self):
        self.login.display_user_info(
            {
                "username": "Ada",
                "authorizations": ["is_viewer", "is_groups_admin"],
            }
        )
        badges = self.h.all("span.user-auth-badge")
        assert [b.textContent for b in badges] == ["is_viewer", "is_groups_admin"]
        classes = [b.className for b in badges]
        assert "user-auth-badge viewer" in classes
        assert "user-auth-badge admin" in classes  # "admin" substring in is_groups_admin
        # Pin: display_user_info only ever SHOWS #guest (never hides it).
        assert self.h.style("#guest") != "block"

    def test_display_user_info_reveals_guest_section_for_guest_names(self):
        # Pin: case-SENSITIVE substring check for "gamegroupguest" in user_login.py.
        self.login.display_user_info({"username": "gamegroupguest-7"})
        assert self.h.style("#guest") == "block"

    def test_display_user_info_renders_nested_dicts(self):
        self.login.display_user_info(
            {"username": "Ada", "group_authorizations": {"g1": ["is_viewer"]}}
        )
        texts = [li.textContent for li in self.h.all("#user-info li")]
        assert any("Group_Authorizations:" in t for t in texts)


class TestFeatureFlagPinGating:
    """``UserLogin._apply_feature_flags``: the first request on init is the
    public feature-flags fetch; only a 200 with pin_login_enabled=false hides
    the PIN tab — everything else fails open (tab stays as served)."""

    def setup_method(self):
        self.h = Harness()
        self.h.setup()
        from user_login import UserLogin

        UserLogin(SpyAuth(), FakeUser())

    def test_init_fetches_feature_flags(self):
        req = self.h.request(0)
        assert req.method == "GET"
        assert req.url.endswith("/api/v1/auth/feature-flags")

    def test_flag_off_hides_pin_tab(self):
        self.h.respond(status=200, payload={"pin_login_enabled": False})
        assert self.h.style("#tab-pin") == "none"

    def test_flag_on_keeps_pin_tab(self):
        self.h.respond(status=200, payload={"pin_login_enabled": True})
        assert self.h.style("#tab-pin") != "none"

    def test_missing_field_defaults_to_visible(self):
        self.h.respond(status=200, payload={})
        assert self.h.style("#tab-pin") != "none"

    def test_non_200_fails_open(self):
        self.h.respond(status=404)
        assert self.h.style("#tab-pin") != "none"

    def test_unparsable_body_fails_open(self):
        self.h.respond(status=200, text="not json")
        assert self.h.style("#tab-pin") != "none"

    def test_flag_off_while_pin_form_showing_falls_back_to_magic_link(self):
        self.h.click("#tab-pin")
        assert self.h.style("#pin-login-form") == ""
        self.h.respond(status=200, payload={"pin_login_enabled": False})
        assert self.h.style("#pin-login-form") == "none"
        assert self.h.style("#login-form") == ""
