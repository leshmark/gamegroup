"""Unit tests for ``frontend/auth/action/verify_link_handler.py`` — the
verify-link page: magic-link verification and the feature-flag gate that
suppresses the post-login PIN setup section."""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ACTION_DIR = os.path.join(os.path.dirname(HERE), "frontend", "auth", "action")
if ACTION_DIR not in sys.path:
    sys.path.insert(0, ACTION_DIR)

from harness import Harness  # noqa: E402

# Mirrors frontend/auth/action/verify-link (the standalone page, not index.html).
VERIFY_PAGE = """
<div class="status-steps" id="status-steps">
  <div class="status-step active" id="step-main"></div>
</div>
<div id="pin-setup-section" style="display:none;">
  <form id="pin-setup-form">
    <input id="pin-new" type="password">
    <input id="pin-confirm" type="password">
    <button type="submit" class="submit-btn pin-submit-btn">Set PIN</button>
    <button type="button" id="pin-skip-btn" class="skip-btn">Skip</button>
  </form>
  <div id="pin-setup-message" class="message"></div>
</div>
"""


class TestVerifyLinkFlow:
    """Basic verify-link behavior: success/failure steps and the guest path."""

    def setup_method(self):
        self.h = Harness()
        self.h.setup(VERIFY_PAGE)
        self.h.window.location.search = "?token=abc123"
        from verify_link_handler import VerifyLinkHandler

        self.handler = VerifyLinkHandler()
        self._start_hidden()

    def _start_hidden(self):
        # The real verify-link page ships #pin-setup-section with display:none;
        # the fake HTML parser doesn't apply markup style, so set it explicitly.
        self.h.get("#pin-setup-section").style.display = "none"

    def _verify_ok(self, username="Ada"):
        assert self.h.request(0).method == "POST"
        assert self.h.request(0).url.endswith("/api/v1/auth/action/verify-link")
        self.h.respond(
            status=200,
            payload={"jwt": "jwt-token", "user_email": "ada@example.com", "username": username},
        )

    def test_missing_token_errors_without_requests(self):
        self.h.setup(VERIFY_PAGE)
        from verify_link_handler import VerifyLinkHandler

        VerifyLinkHandler()
        assert self.h.requests == []
        assert "No token found" in self.h.get("#step-main").html

    def test_verification_failure_shows_error_step(self):
        self.h.respond(status=400)
        assert "Verification failed" in self.h.get("#step-main").html
        assert len(self.h.requests) == 1  # no follow-up fetch after a failed verify

    def test_success_stores_jwt_and_semaphore(self):
        self._verify_ok()
        assert self.h.storage["auth_token"] == "jwt-token"
        assert self.h.storage["link_verification_semaphore"] == "true"
        assert "Authenticated as ada@example.com" in self.h.get("#step-main").html

    def test_guest_closes_without_pin_setup_or_flag_fetch(self):
        self._verify_ok(username="GameGroupGuest-7")
        assert len(self.h.requests) == 1  # guests never consult feature flags
        self.h.fire_timeouts()
        assert self.h.window.location.href == self.h.window.CONFIG.BASE_URL
        assert self.h.style("#pin-setup-section") == "none"


class TestFeatureFlagPinSetupGating:
    """``_maybe_show_pin_setup``: after a successful non-guest verify the
    handler consults GET /feature-flags and only hides the PIN setup section
    on an explicit pin_login_enabled=false — everything else fails open."""

    def setup_method(self):
        self.h = Harness()
        self.h.setup(VERIFY_PAGE)
        self.h.window.location.search = "?token=abc123"
        from verify_link_handler import VerifyLinkHandler

        self.handler = VerifyLinkHandler()
        # The real page ships the section hidden; fake parser ignores markup style.
        self.h.get("#pin-setup-section").style.display = "none"
        assert self.h.request(0).url.endswith("/api/v1/auth/action/verify-link")
        self.h.respond(
            status=200,
            payload={"jwt": "jwt-token", "user_email": "ada@example.com", "username": "Ada"},
        )

    def test_success_fetches_feature_flags(self):
        assert len(self.h.requests) == 2
        req = self.h.request(-1)
        assert req.method == "GET"
        assert req.url.endswith("/api/v1/auth/feature-flags")

    def test_flag_off_hides_pin_setup_and_redirects(self):
        self.h.respond(status=200, payload={"pin_login_enabled": False})
        assert self.h.style("#pin-setup-section") == "none"
        self.h.fire_timeouts()
        assert self.h.window.location.href == self.h.window.CONFIG.BASE_URL

    def test_flag_on_shows_pin_setup(self):
        self.h.respond(status=200, payload={"pin_login_enabled": True})
        assert self.h.style("#pin-setup-section") == ""

    def test_missing_field_defaults_to_shown(self):
        self.h.respond(status=200, payload={})
        assert self.h.style("#pin-setup-section") == ""

    def test_non_200_fails_open(self):
        self.h.respond(status=404)
        assert self.h.style("#pin-setup-section") == ""

    def test_unparsable_body_fails_open(self):
        self.h.respond(status=200, text="not json")
        assert self.h.style("#pin-setup-section") == ""
