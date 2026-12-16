"""HTTP-level tests for the admin and auth routers: coarse authorization
gates, game-group administration (incl. the logo-upload validation order),
group membership, user upsert/delete, magic links, and the PIN flow.
"""

import base64
import os
from datetime import datetime, timedelta, timezone

import jwt as pyjwt

from harness import Emails, Harness, Ids

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


class TestAdminGatesHttp:
    def setup_method(self):
        self.harness = Harness()
        self.client = self.harness.client

    def test_authorization_list(self):
        r = self.client.get(
            "/api/v1/admin/authorization",
            headers=self.harness.headers_for(Emails.ADMIN),
        )
        assert r.status_code == 200
        assert r.json()["authorizations"] == [
            "is_viewer",
            "is_contributor",
            "is_admin",
            "is_groups_admin",
        ]

    def test_viewer_denied(self):
        r = self.client.get(
            "/api/v1/admin/authorization",
            headers=self.harness.headers_for(Emails.VIEWER),
        )
        assert r.status_code == 403
        assert r.json()["detail"] == "Admin access required"

    def test_groups_admin_is_not_admin_for_read_endpoints(self):
        # require_admin is deliberately strict ("is_admin" only): is_groups_admin
        # alone does not open the read-only admin panel endpoints.
        r = self.client.get(
            "/api/v1/admin/game-group",
            headers=self.harness.headers_for(Emails.GROUPS_ADMIN),
        )
        assert r.status_code == 403

    def test_unauthenticated(self):
        r = self.client.get("/api/v1/admin/authorization")
        assert r.status_code == 401


class TestVoteHistoryHttp:
    def setup_method(self):
        self.harness = Harness()
        self.client = self.harness.client
        self.fake = self.harness.fake

    def test_vote_history_shape(self):
        self.fake.queue_sql(
            [
                (
                    Ids.GAME_CAT,
                    "Cat <b>Cafe</b> & Co",
                    [{"week_start": "2026-01-05", "vote_count": 2}],
                )
            ]
        )
        r = self.client.get(
            "/api/v1/admin/vote-history",
            headers=self.harness.headers_for(Emails.ADMIN),
        )
        assert r.status_code == 200
        body = r.json()
        assert body["weeks"] == ["2026-01-05"]
        assert body["games"][0]["game_id"] == Ids.GAME_CAT
        assert body["games"][0]["weekly_votes"][0]["vote_count"] == 2
        assert body["games"][0]["title"] == "Cat &lt;b&gt;Cafe&lt;/b&gt; &amp; Co"

    def test_unknown_group_404(self):
        r = self.client.get(
            "/api/v1/admin/vote-history?game_group_id=00000000-0000-4000-8000-000000000999",
            headers=self.harness.headers_for(Emails.ADMIN),
        )
        assert r.status_code == 404


class TestGameGroupsAdminHttp:
    def setup_method(self):
        self.harness = Harness()
        self.client = self.harness.client
        self.fake = self.harness.fake

    def test_list_groups_with_member_counts(self):
        r = self.client.get(
            "/api/v1/admin/game-group",
            headers=self.harness.headers_for(Emails.ADMIN),
        )
        assert r.status_code == 200
        body = r.json()
        assert body["count"] == 2
        by_name = {g["name"]: g for g in body["game_groups"]}
        assert by_name["Default"]["member_count"] == 5
        assert by_name["Default"]["has_image"] is True
        assert by_name["Other"]["member_count"] == 1
        assert by_name["Other"]["has_image"] is False

    def test_create_group(self):
        r = self.client.post(
            "/api/v1/admin/game-group",
            json={"name": "Fresh Group", "description": "d"},
            headers=self.harness.headers_for(Emails.GROUPS_ADMIN),
        )
        assert r.status_code == 200
        body = r.json()
        assert body["name"] == "Fresh Group"
        assert any(g["name"] == "Fresh Group" for g in self.fake.rows("game_groups"))

    def test_rename_onto_existing_name_409(self):
        r = self.client.post(
            "/api/v1/admin/game-group",
            json={"external_id": Ids.OTHER_GROUP, "name": "Default"},
            headers=self.harness.headers_for(Emails.GROUPS_ADMIN),
        )
        assert r.status_code == 409
        assert "already exists" in r.json()["detail"]

    def test_update_unknown_group_404(self):
        r = self.client.post(
            "/api/v1/admin/game-group",
            json={
                "external_id": "00000000-0000-4000-8000-000000000999",
                "name": "Ghost",
            },
            headers=self.harness.headers_for(Emails.GROUPS_ADMIN),
        )
        assert r.status_code == 404

    def test_contributor_denied(self):
        r = self.client.post(
            "/api/v1/admin/game-group",
            json={"name": "Nope"},
            headers=self.harness.headers_for(Emails.CONTRIBUTOR),
        )
        assert r.status_code == 403

    def test_delete_default_group_409(self):
        r = self.client.delete(
            f"/api/v1/admin/game-group/{Ids.DEFAULT_GROUP}",
            headers=self.harness.headers_for(Emails.GROUPS_ADMIN),
        )
        assert r.status_code == 409
        assert "Cannot delete the Default game group" in r.json()["detail"]

    def test_delete_group_with_activity_409(self):
        # Other holds the 30-day-old vote (one activity record).
        r = self.client.delete(
            f"/api/v1/admin/game-group/{Ids.OTHER_GROUP}",
            headers=self.harness.headers_for(Emails.GROUPS_ADMIN),
        )
        assert r.status_code == 409
        assert "1 activity record(s)" in r.json()["detail"]

    def test_delete_clean_group(self):
        created = self.client.post(
            "/api/v1/admin/game-group",
            json={"name": "Throwaway"},
            headers=self.harness.headers_for(Emails.GROUPS_ADMIN),
        )
        group_id = created.json()["group_id"]
        r = self.client.delete(
            f"/api/v1/admin/game-group/{group_id}",
            headers=self.harness.headers_for(Emails.GROUPS_ADMIN),
        )
        assert r.status_code == 200
        assert not any(
            g["external_id"] == group_id for g in self.fake.rows("game_groups")
        )


class TestGroupImageUploadHttp:
    def setup_method(self):
        self.harness = Harness()
        self.client = self.harness.client
        self.fake = self.harness.fake

    def _upload(self, image_bytes, content_type, group_id=Ids.OTHER_GROUP):
        return self.client.post(
            f"/api/v1/admin/game-group/{group_id}/image",
            json={
                "image_base64": base64.b64encode(image_bytes).decode("ascii"),
                "content_type": content_type,
            },
            headers=self.harness.headers_for(Emails.GROUPS_ADMIN),
        )

    def test_unsupported_mime_415(self):
        r = self._upload(PNG_MAGIC, "image/tiff")
        assert r.status_code == 415
        assert "Unsupported image type" in r.json()["detail"]

    def test_bad_base64_400(self):
        r = self.client.post(
            f"/api/v1/admin/game-group/{Ids.OTHER_GROUP}/image",
            json={"image_base64": "!!!not base64!!!", "content_type": "image/png"},
            headers=self.harness.headers_for(Emails.GROUPS_ADMIN),
        )
        assert r.status_code == 400
        assert "not valid base64" in r.json()["detail"]

    def test_empty_image_400(self):
        r = self._upload(b"", "image/png")
        assert r.status_code == 400
        assert r.json()["detail"] == "Image is empty"

    def test_oversized_413(self):
        r = self._upload(PNG_MAGIC + b"x" * (5 * 1024 * 1024), "image/png")
        assert r.status_code == 413
        assert "5 MB limit" in r.json()["detail"]

    def test_signature_mismatch_400(self):
        r = self._upload(b"definitely not a png", "image/png")
        assert r.status_code == 400
        assert "does not match its declared type" in r.json()["detail"]

    def test_valid_upload_commits(self):
        payload = PNG_MAGIC + b"PNGDATA"
        r = self._upload(payload, "image/png")
        assert r.status_code == 200
        body = r.json()
        assert body["size"] == len(payload)
        assert body["group_id"] == Ids.OTHER_GROUP
        # BYTEA goes through a direct parameterized UPDATE, not the upsert.
        assert self.fake.commits == 1

    def test_unknown_group_404(self):
        r = self._upload(
            PNG_MAGIC, "image/png", group_id="00000000-0000-4000-8000-000000000999"
        )
        assert r.status_code == 404


class TestGroupMembershipHttp:
    def setup_method(self):
        self.harness = Harness()
        self.client = self.harness.client
        self.fake = self.harness.fake

    def test_group_users_per_group_authorizations(self):
        r = self.client.get(
            f"/api/v1/admin/game-group/{Ids.DEFAULT_GROUP}/user",
            headers=self.harness.headers_for(Emails.ADMIN),
        )
        assert r.status_code == 200
        body = r.json()
        # Only VIEWER exists in the seeded users_with_authorizations view.
        assert body["count"] == 1
        assert body["users"][0]["email"] == Emails.VIEWER
        # The view's cross-group union is replaced by this group's value.
        assert body["users"][0]["authorizations"] == "is_viewer"

    def test_add_member_201(self):
        r = self.client.post(
            f"/api/v1/admin/game-group/{Ids.OTHER_GROUP}/user",
            json={"email": Emails.OUTSIDER},
            headers=self.harness.headers_for(Emails.GROUPS_ADMIN),
        )
        assert r.status_code == 201
        row = next(
            m
            for m in self.fake.rows("game_group_users")
            if m["user_email"] == Emails.OUTSIDER
        )
        assert row["game_group_external_id"] == Ids.OTHER_GROUP
        assert row["authorizations"] == ""

    def test_add_existing_member_409(self):
        r = self.client.post(
            f"/api/v1/admin/game-group/{Ids.DEFAULT_GROUP}/user",
            json={"email": Emails.OWNER},
            headers=self.harness.headers_for(Emails.GROUPS_ADMIN),
        )
        assert r.status_code == 409
        assert "already a member" in r.json()["detail"]

    def test_add_unknown_user_404(self):
        r = self.client.post(
            f"/api/v1/admin/game-group/{Ids.DEFAULT_GROUP}/user",
            json={"email": "nobody@example.com"},
            headers=self.harness.headers_for(Emails.GROUPS_ADMIN),
        )
        assert r.status_code == 404
        assert "not found" in r.json()["detail"]

    def test_remove_member(self):
        r = self.client.delete(
            f"/api/v1/admin/game-group/{Ids.DEFAULT_GROUP}/user/{Emails.VIEWER}",
            headers=self.harness.headers_for(Emails.GROUPS_ADMIN),
        )
        assert r.status_code == 200
        assert not any(
            m["user_email"] == Emails.VIEWER
            and m["game_group_external_id"] == Ids.DEFAULT_GROUP
            for m in self.fake.rows("game_group_users")
        )

    def test_remove_non_member_404(self):
        r = self.client.delete(
            f"/api/v1/admin/game-group/{Ids.DEFAULT_GROUP}/user/{Emails.OUTSIDER}",
            headers=self.harness.headers_for(Emails.GROUPS_ADMIN),
        )
        assert r.status_code == 404
        assert "not a member" in r.json()["detail"]

    def test_contributor_denied(self):
        r = self.client.post(
            f"/api/v1/admin/game-group/{Ids.DEFAULT_GROUP}/user",
            json={"email": Emails.OUTSIDER},
            headers=self.harness.headers_for(Emails.CONTRIBUTOR),
        )
        assert r.status_code == 403


class TestUsersAdminHttp:
    def setup_method(self):
        self.harness = Harness()
        self.client = self.harness.client
        self.fake = self.harness.fake

    def test_list_users(self):
        r = self.client.get(
            "/api/v1/admin/user", headers=self.harness.headers_for(Emails.ADMIN)
        )
        assert r.status_code == 200
        body = r.json()
        assert body["count"] == 1
        assert body["users"][0]["email"] == Emails.VIEWER

    def test_upsert_user_defaults_to_default_group(self):
        r = self.client.post(
            "/api/v1/admin/user",
            json={
                "email": "fresh@example.com",
                "username": "Fresh User",
                "is_viewer": True,
                "is_contributor": True,
            },
            headers=self.harness.headers_for(Emails.ADMIN),
        )
        assert r.status_code == 200
        assert r.json()["username"] == "Fresh User"
        assert any(u["username"] == "Fresh User" for u in self.fake.rows("users"))
        row = next(
            m
            for m in self.fake.rows("game_group_users")
            if m["user_email"] == "fresh@example.com"
        )
        assert row["game_group_external_id"] == Ids.DEFAULT_GROUP
        assert row["authorizations"] == "is_viewer,is_contributor"

    def test_upsert_user_scoped_to_named_group(self):
        r = self.client.post(
            "/api/v1/admin/user",
            json={
                "email": "fresh2@example.com",
                "username": "Fresh Two",
                "is_admin": True,
                "game_group_id": Ids.OTHER_GROUP,
            },
            headers=self.harness.headers_for(Emails.ADMIN),
        )
        assert r.status_code == 200
        row = next(
            m
            for m in self.fake.rows("game_group_users")
            if m["user_email"] == "fresh2@example.com"
        )
        assert row["game_group_external_id"] == Ids.OTHER_GROUP
        assert row["authorizations"] == "is_admin"

    def test_magic_link_known_user(self):
        r = self.client.post(
            "/api/v1/admin/user/magic-link",
            json={"email": Emails.OWNER},
            headers=self.harness.headers_for(Emails.ADMIN),
        )
        assert r.status_code == 200
        assert "/auth/action/verify-link?token=" in r.json()["magic_link"]
        row = self.fake.rows("auth_links")[0]
        assert row["one_time_link"] is False  # reusable by construction

    def test_magic_link_unknown_user_404(self):
        r = self.client.post(
            "/api/v1/admin/user/magic-link",
            json={"email": "nobody@example.com"},
            headers=self.harness.headers_for(Emails.ADMIN),
        )
        assert r.status_code == 404

    def test_delete_user(self):
        r = self.client.delete(
            "/api/v1/admin/user/Outsider",
            headers=self.harness.headers_for(Emails.ADMIN),
        )
        assert r.status_code == 200
        assert not any(u["username"] == "Outsider" for u in self.fake.rows("users"))

    def test_delete_unknown_username_404(self):
        r = self.client.delete(
            "/api/v1/admin/user/Nobody",
            headers=self.harness.headers_for(Emails.ADMIN),
        )
        assert r.status_code == 404
        assert "not found" in r.json()["detail"]


class TestAuthEndpointsHttp:
    def setup_method(self):
        self.harness = Harness()
        self.client = self.harness.client
        self.fake = self.harness.fake

    def test_me(self):
        r = self.client.get("/api/v1/auth/me", headers=self.harness.headers_for(Emails.VIEWER))
        assert r.status_code == 200
        body = r.json()
        assert body["email"] == Emails.VIEWER
        assert body["username"] == "View User"
        assert body["authorizations"] == ["is_viewer"]

    def test_me_unauthenticated(self):
        r = self.client.get("/api/v1/auth/me")
        assert r.status_code == 401

    def test_request_link_known_email_sends_email(self):
        r = self.client.post(
            "/api/v1/auth/action/request-link", json={"email": Emails.OWNER}
        )
        assert r.status_code == 200
        # Anti-enumeration: never the link itself, only the message.
        assert set(r.json()) == {"message"}
        assert len(self.harness.email_service.sent) == 1
        email, link = self.harness.email_service.sent[0]
        assert email == Emails.OWNER
        assert "/auth/action/verify-link?token=" in link
        row = self.fake.rows("auth_links")[0]
        assert row["one_time_link"] is True

    def test_request_link_unknown_email_same_response(self):
        r = self.client.post(
            "/api/v1/auth/action/request-link", json={"email": "nobody@example.com"}
        )
        assert r.status_code == 200
        assert r.json() == {"message": "Authentication link sent to your email"}
        assert self.harness.email_service.sent == []
        assert self.fake.rows("auth_links") == []

    @staticmethod
    def _seed_link(fake, token, email, *, used=False, one_time=True):
        now = datetime.now(timezone.utc)
        fake.rows("auth_links").append(
            {
                "external_id": token,
                "token": token,
                "email": email,
                "used": used,
                "one_time_link": one_time,
                "expires_at": now + timedelta(minutes=15),
                "created_at": now,
                "used_at": None,
            }
        )

    def test_verify_link_success(self):
        self._seed_link(self.fake, "tok-http", Emails.OWNER)
        r = self.client.post(
            "/api/v1/auth/action/verify-link", json={"token": "tok-http"}
        )
        assert r.status_code == 200
        body = r.json()
        assert body["user_email"] == Emails.OWNER
        payload = pyjwt.decode(
            body["jwt"], os.environ["JWT_PRIVATE_KEY"], algorithms=["HS256"]
        )
        assert payload["email"] == Emails.OWNER
        row = next(x for x in self.fake.rows("auth_links") if x["token"] == "tok-http")
        assert row["used"] is True

    def test_verify_link_invalid_400(self):
        r = self.client.post(
            "/api/v1/auth/action/verify-link", json={"token": "nope"}
        )
        assert r.status_code == 400
        assert r.json()["detail"] == "Invalid token"

    def test_set_pin(self):
        r = self.client.post(
            "/api/v1/auth/action/set-pin",
            json={"pin": "12345"},
            headers=self.harness.headers_for(Emails.OWNER),
        )
        assert r.status_code == 200
        row = next(u for u in self.fake.rows("users") if u["email"] == Emails.OWNER)
        assert str(row["pin_hash"]).startswith("$argon2")

    def test_set_pin_bad_format_400(self):
        r = self.client.post(
            "/api/v1/auth/action/set-pin",
            json={"pin": "12"},
            headers=self.harness.headers_for(Emails.OWNER),
        )
        assert r.status_code == 400

    def test_set_pin_requires_auth(self):
        r = self.client.post("/api/v1/auth/action/set-pin", json={"pin": "12345"})
        assert r.status_code == 401

    def test_login_with_pin_unknown_email_401(self):
        r = self.client.post(
            "/api/v1/auth/action/login-with-pin",
            json={"email": "nobody@example.com", "pin": "12345"},
        )
        assert r.status_code == 401
        assert "Invalid email or PIN" in r.json()["detail"]

    def test_login_with_pin_reactivates_last_link(self):
        self.client.post(
            "/api/v1/auth/action/set-pin",
            json={"pin": "12345"},
            headers=self.harness.headers_for(Emails.OWNER),
        )
        self._seed_link(self.fake, "tok-pin", Emails.OWNER, used=True)
        r = self.client.post(
            "/api/v1/auth/action/login-with-pin",
            json={"email": Emails.OWNER, "pin": "12345"},
        )
        assert r.status_code == 200
        assert "PIN verified" in r.json()["message"]
        row = next(x for x in self.fake.rows("auth_links") if x["token"] == "tok-pin")
        assert row["used"] is False


class TestPinFeatureFlagHttp:
    """FEATURE_PIN_LOGIN (see backend/feature_flags.py): off must make the
    PIN endpoints indistinguishable from absent routes (404) and flip the
    public /auth/feature-flags value the frontend uses to hide the tab."""

    def setup_method(self):
        self.harness = Harness()
        self.client = self.harness.client

    def test_flags_endpoint_on_by_default(self):
        # No FEATURE_PIN_LOGIN in the test environment -> default "true".
        r = self.client.get("/api/v1/auth/feature-flags")
        assert r.status_code == 200
        assert r.json() == {"pin_login_enabled": True}

    def test_off_404s_both_pin_endpoints(self, monkeypatch):
        monkeypatch.setenv("FEATURE_PIN_LOGIN", "false")
        r = self.client.get("/api/v1/auth/feature-flags")
        assert r.json() == {"pin_login_enabled": False}

        r = self.client.post(
            "/api/v1/auth/action/login-with-pin",
            json={"email": Emails.OWNER, "pin": "12345"},
        )
        assert r.status_code == 404
        assert r.json()["detail"] == "Not Found"

        # Even a valid viewer token cannot use set-pin while flagged off.
        r = self.client.post(
            "/api/v1/auth/action/set-pin",
            json={"pin": "12345"},
            headers=self.harness.headers_for(Emails.OWNER),
        )
        assert r.status_code == 404

    def test_parsing_tolerates_whitespace_and_case(self, monkeypatch):
        # Parsing convention mirrors FLARESOLVERR_ENABLED: anything not in
        # 1/true/yes/on is off, and whitespace/case are tolerated on the way in.
        monkeypatch.setenv("FEATURE_PIN_LOGIN", " TRUE ")
        r = self.client.get("/api/v1/auth/feature-flags")
        assert r.json() == {"pin_login_enabled": True}
        r = self.client.post(
            "/api/v1/auth/action/login-with-pin",
            json={"email": "nobody@example.com", "pin": "12345"},
        )
        assert r.status_code == 401  # reached the handler (not 404)


class TestAuthGameGroupsHttp:
    def setup_method(self):
        self.harness = Harness()
        self.client = self.harness.client
        self.fake = self.harness.fake

    def test_my_groups(self):
        r = self.client.get(
            "/api/v1/auth/game-group", headers=self.harness.headers_for(Emails.OWNER)
        )
        assert r.status_code == 200
        groups = r.json()["game_groups"]
        assert [g["name"] for g in groups] == ["Default", "Other"]
        assert groups[0]["has_image"] is True
        assert groups[1]["has_image"] is False

    def test_my_groups_single_membership(self):
        r = self.client.get(
            "/api/v1/auth/game-group", headers=self.harness.headers_for(Emails.VIEWER)
        )
        groups = r.json()["game_groups"]
        assert [g["external_id"] for g in groups] == [Ids.DEFAULT_GROUP]

    def test_my_groups_requires_auth(self):
        r = self.client.get("/api/v1/auth/game-group")
        assert r.status_code == 401

    def test_serve_group_image_unauthenticated(self):
        self.fake.queue_sql([(b"PNGDATA", "image/png")])
        r = self.client.get(f"/api/v1/auth/game-group/{Ids.DEFAULT_GROUP}/image")
        assert r.status_code == 200
        assert r.content == b"PNGDATA"
        assert r.headers["content-type"] == "image/png"

    def test_image_non_uuid_404(self):
        r = self.client.get("/api/v1/auth/game-group/junk/image")
        assert r.status_code == 404
        assert "not found" in r.json()["detail"]

    def test_image_missing_404(self):
        self.fake.queue_sql([])
        r = self.client.get(f"/api/v1/auth/game-group/{Ids.OTHER_GROUP}/image")
        assert r.status_code == 404
        assert r.json()["detail"] == "No image for this game group"
