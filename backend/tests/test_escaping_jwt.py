"""Unit tests for the wire-escaping response class, JWTConfig, and the
auth dependency gates (AuthDependencies)."""

import os
from datetime import timedelta

import jwt as pyjwt
import pytest
from fastapi import HTTPException

from auth_dependencies import AuthDependencies
from escaping_response import EscapingJSONResponse
from harness import Ids, TokenFactory
from jwt_config import JWT_PAYLOAD_VERSION, JWTConfig


class TestEscapingJSONResponse:
    def setup_method(self):
        self.response = EscapingJSONResponse(content={})

    def test_strings_escaped_incl_quotes(self):
        value = {"detail": "Bring <script> \"snacks\" & 'chips'"}
        out = self.response.escape_strings(value)
        assert out["detail"] == "Bring &lt;script&gt; &quot;snacks&quot; &amp; &#x27;chips&#x27;"

    def test_dict_keys_not_escaped(self):
        out = self.response.escape_strings({"<b>key</b>": "<b>value</b>"})
        assert "<b>key</b>" in out
        assert out["<b>key</b>"] == "&lt;b&gt;value&lt;/b&gt;"

    def test_nested_and_non_strings(self):
        value = {"games": [{"title": "a & b", "rating": 5.4, "count": 2, "image": None}]}
        out = self.response.escape_strings(value)
        game = out["games"][0]
        assert game["title"] == "a &amp; b"
        assert game["rating"] == 5.4 and game["count"] == 2 and game["image"] is None

    def test_render_escapes_on_the_wire(self):
        rendered = self.response.render({"detail": "<b>x</b>"})
        assert b"&lt;b&gt;x&lt;/b&gt;" in rendered


class TestJWTConfig:
    def test_returns_env_secret(self):
        assert JWTConfig().get_jwt_secret() == os.environ["JWT_PRIVATE_KEY"]

    def test_missing_secret_raises(self):
        saved = os.environ.pop("JWT_PRIVATE_KEY", None)
        try:
            with pytest.raises(ValueError):
                JWTConfig().get_jwt_secret()
        finally:
            if saved is not None:
                os.environ["JWT_PRIVATE_KEY"] = saved

    def test_placeholder_secret_rejected(self):
        saved = os.environ.get("JWT_PRIVATE_KEY")
        os.environ["JWT_PRIVATE_KEY"] = "your-secret-key-change-in-production"
        try:
            with pytest.raises(ValueError):
                JWTConfig().get_jwt_secret()
        finally:
            if saved is not None:
                os.environ["JWT_PRIVATE_KEY"] = saved


class TestVerifyJwtToken:
    def setup_method(self):
        self.deps = AuthDependencies()

    def test_valid_token_roundtrip(self):
        token = TokenFactory.mint("someone@example.com", "Someone", ["is_viewer"])
        payload = self.deps.verify_jwt_token(token)
        assert payload["email"] == "someone@example.com"
        assert payload["token_version"] == JWT_PAYLOAD_VERSION

    def test_expired_token_401(self):
        token = TokenFactory.mint(
            "someone@example.com", expires_in=timedelta(hours=-1)
        )
        with pytest.raises(HTTPException) as exc:
            self.deps.verify_jwt_token(token)
        assert exc.value.status_code == 401
        assert "expired" in exc.value.detail.lower()

    def test_wrong_signature_401(self):
        token = pyjwt.encode(
            {"email": "someone@example.com", "token_version": JWT_PAYLOAD_VERSION},
            "not-the-real-secret",
            algorithm="HS256",
        )
        with pytest.raises(HTTPException) as exc:
            self.deps.verify_jwt_token(token)
        assert exc.value.status_code == 401
        assert exc.value.detail == "Invalid token"

    def test_missing_token_version_401(self):
        token = TokenFactory.mint("someone@example.com", token_version=None)
        # TokenFactory always sets the claim; strip it explicitly.
        claims = pyjwt.decode(
            token, os.environ["JWT_PRIVATE_KEY"], algorithms=["HS256"]
        )
        claims.pop("token_version")
        bare = pyjwt.encode(
            claims, os.environ["JWT_PRIVATE_KEY"], algorithm="HS256"
        )
        with pytest.raises(HTTPException) as exc:
            self.deps.verify_jwt_token(bare)
        assert exc.value.status_code == 401

    def test_stale_token_version_401(self):
        token = TokenFactory.mint("someone@example.com", token_version=JWT_PAYLOAD_VERSION - 1)
        with pytest.raises(HTTPException) as exc:
            self.deps.verify_jwt_token(token)
        assert exc.value.status_code == 401


class TestGetCurrentUserHeader:
    def setup_method(self):
        self.deps = AuthDependencies()

    def test_missing_header_401(self):
        with pytest.raises(HTTPException) as exc:
            self.deps.get_current_user(None)
        assert exc.value.status_code == 401
        assert exc.value.detail == "Not authenticated"

    def test_non_bearer_scheme_401(self):
        with pytest.raises(HTTPException) as exc:
            self.deps.get_current_user("Basic abc")
        assert exc.value.status_code == 401
        assert exc.value.detail == "Invalid authentication scheme"

    def test_token_without_email_401(self):
        token = pyjwt.encode(
            {"sub": "nope", "token_version": JWT_PAYLOAD_VERSION},
            os.environ["JWT_PRIVATE_KEY"],
            algorithm="HS256",
        )
        with pytest.raises(HTTPException) as exc:
            self.deps.get_current_user(f"Bearer {token}")
        assert exc.value.status_code == 401
        assert exc.value.detail == "Invalid token payload"

    def test_valid_bearer_returns_payload(self):
        token = TokenFactory.mint("someone@example.com", "Someone", ["is_admin"])
        user = self.deps.get_current_user(f"Bearer {token}")
        assert user["email"] == "someone@example.com"


class TestCoarseGates:
    def setup_method(self):
        self.deps = AuthDependencies()

    def test_contributor_gate(self):
        assert self.deps.require_contributor({"authorizations": ["is_contributor"]})
        assert self.deps.require_contributor({"authorizations": ["is_admin"]})
        with pytest.raises(HTTPException) as exc:
            self.deps.require_contributor({"authorizations": ["is_viewer"]})
        assert exc.value.status_code == 403

    def test_admin_gate(self):
        assert self.deps.require_admin({"authorizations": ["is_admin"]})
        with pytest.raises(HTTPException):
            self.deps.require_admin({"authorizations": ["is_contributor"]})

    def test_groups_admin_gate(self):
        assert self.deps.require_groups_admin({"authorizations": ["is_groups_admin"]})
        with pytest.raises(HTTPException):
            self.deps.require_groups_admin({"authorizations": ["is_admin"]})

    def test_viewer_gate_accepts_higher(self):
        for role in ("is_viewer", "is_contributor", "is_admin"):
            assert self.deps.require_viewer({"authorizations": [role]})
        with pytest.raises(HTTPException) as exc:
            self.deps.require_viewer({"authorizations": ["is_groups_admin"]})
        assert exc.value.status_code == 403


class TestGroupGates:
    def setup_method(self):
        self.deps = AuthDependencies()
        self.user = {
            "authorizations": ["is_contributor"],
            "group_authorizations": {Ids.DEFAULT_GROUP: ["is_contributor"]},
        }

    def test_group_viewer_ok_in_member_group(self):
        assert self.deps.require_group_viewer(self.user, Ids.DEFAULT_GROUP)

    def test_group_viewer_denied_in_other_group(self):
        with pytest.raises(HTTPException) as exc:
            self.deps.require_group_viewer(self.user, Ids.OTHER_GROUP)
        assert exc.value.status_code == 403
        assert "this game group" in exc.value.detail

    def test_group_admin_denied_for_contributor(self):
        with pytest.raises(HTTPException) as exc:
            self.deps.require_group_admin(self.user, Ids.DEFAULT_GROUP)
        assert exc.value.status_code == 403

    def test_group_contributor_ok(self):
        assert self.deps.require_group_contributor(self.user, Ids.DEFAULT_GROUP)
