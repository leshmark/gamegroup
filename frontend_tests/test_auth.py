"""Unit tests for ``frontend/auth.py`` — magic-link and PIN login requests
and their button/message state machines."""

from harness import Harness


class TestMagicLinkLogin:
    def setup_method(self):
        self.h = Harness()
        self.h.setup()
        from auth import Auth

        self.auth = Auth()
        self.email_input = self.h.get("#email")
        self.message = self.h.get("#login-message")
        self.btn = self.h.get("#login-form .submit-btn")

    def submit(self, email="ada@example.com"):
        self.auth.submit_login_request(email, self.email_input, self.message, self.btn)

    def test_request_shape(self):
        self.submit()
        req = self.h.request(0)
        assert req.method == "POST"
        assert req.url.endswith("/api/v1/auth/action/request-link")
        assert req.headers["Content-Type"] == "application/json"
        assert self.h.request_body_json(0) == {"email": "ada@example.com"}

    def test_button_locked_during_request(self):
        self.submit()
        assert self.btn.disabled is True
        assert self.btn.text == "Sending..."
        assert self.message.text == ""
        assert self.message.className == "message"

    def test_success_message_clears_email_and_reenables(self):
        self.email_input.value = "ada@example.com"
        self.submit()
        self.h.respond(200)
        assert self.btn.disabled is False
        assert self.btn.text == "Send Login Link"
        assert self.message.text == "Check your email! We've sent you a login link."
        assert self.message.className == "message success"
        assert self.email_input.value == ""

    def test_error_detail_shown_verbatim(self):
        self.submit()
        self.h.respond(429, {"detail": "Too many requests"})
        assert self.message.text == "Too many requests"
        assert self.message.className == "message error"
        assert self.btn.disabled is False

    def test_unparseable_error_body_uses_fallback(self):
        self.submit()
        self.h.respond(500, text="gateway error, not json")
        assert self.message.text == "Failed to send login link. Please try again."
        assert self.message.className == "message error"

    def test_network_error_callback(self):
        self.submit()
        self.h.network_error(0)
        assert self.message.text == "Network error. Please check your connection and try again."
        assert self.btn.disabled is False
        assert self.btn.text == "Send Login Link"


class TestPinLogin:
    def setup_method(self):
        self.h = Harness()
        self.h.setup()
        from auth import Auth

        self.auth = Auth()
        self.email_input = self.h.get("#pin-email")
        self.pin_input = self.h.get("#pin-input")
        self.message = self.h.get("#login-message")
        self.btn = self.h.get("#pin-login-form .submit-btn")

    def submit(self):
        self.auth.submit_pin_login_request(
            "ada@example.com", "12345", self.email_input, self.pin_input, self.message, self.btn
        )

    def test_request_body_carries_email_and_pin(self):
        self.submit()
        req = self.h.request(0)
        assert req.url.endswith("/api/v1/auth/action/login-with-pin")
        assert self.h.request_body_json(0) == {"email": "ada@example.com", "pin": "12345"}
        assert self.btn.text == "Verifying..."

    def test_success_clears_both_fields(self):
        self.email_input.value = "ada@example.com"
        self.pin_input.value = "12345"
        self.submit()
        self.h.respond(200)
        assert self.email_input.value == ""
        assert self.pin_input.value == ""
        assert self.btn.text == "Login with PIN"
        assert self.message.text.startswith("PIN verified!")
        assert "15 minutes" in self.message.text
        assert self.message.className == "message success"

    def test_failure_detail_or_default(self):
        self.submit()
        self.h.respond(401, {"detail": "Invalid email or PIN"})
        assert self.message.text == "Invalid email or PIN"
        assert self.message.className == "message error"

    def test_network_error_resets_pin_button(self):
        self.submit()
        self.h.network_error(0)
        assert self.btn.text == "Login with PIN"
        assert self.message.className == "message error"
