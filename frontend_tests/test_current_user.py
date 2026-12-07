"""Unit tests for ``frontend/current_user.py`` — the /auth/me bootstrap."""

from harness import Harness


class TestCurrentUserFetch:
    def setup_method(self):
        self.h = Harness()
        self.h.setup()
        from current_user import CurrentUser

        self.CurrentUser = CurrentUser
        self.calls = []

    def _make(self):
        return self.CurrentUser(
            update_navigation=lambda: self.calls.append("nav"),
            on_ready=lambda: self.calls.append("ready"),
        )

    def test_request_shape(self):
        self.h.set_token("jwt-abc")
        cu = self._make()
        req = self.h.request(0)
        assert req.method == "GET"
        assert req.url.endswith("/api/v1/auth/me")
        assert req.headers["Authorization"] == "Bearer jwt-abc"
        # Nothing is applied before the response lands.
        assert cu.current_user_info == {}
        assert cu.logged_in is False

    def test_missing_token_sends_empty_bearer(self):
        self._make()
        assert self.h.request(0).headers["Authorization"] == "Bearer "

    def test_200_populates_user_and_fires_callbacks(self):
        cu = self._make()
        self.h.respond(200, {"username": "Ada", "authorizations": ["is_viewer"]})
        assert cu.current_user_info["username"] == "Ada"
        assert cu.logged_in is True
        assert self.calls == ["nav", "ready"]
        assert self.h.storage["link_verification_semaphore"] == "false"

    def test_non_200_clears_token_and_state(self):
        self.h.set_token("expired-jwt")
        cu = self._make()
        self.h.respond(401, {"detail": "Invalid token"})
        assert self.h.storage.get("auth_token", None) is None
        assert cu.current_user_info == {}
        assert cu.logged_in is False
        assert self.calls == ["ready"]
