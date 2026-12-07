"""Unit tests for AuthService: magic links, JWT baking, and PIN flows."""

from datetime import datetime, timedelta, timezone

import jwt as pyjwt
import pytest

from harness import Dataset, Emails, FakeDatabaseService, Ids
from jwt_config import JWT_PAYLOAD_VERSION
import os
from routers.auth.auth_service import AuthService


class TestVerifyUserExists:
    def setup_method(self):
        self.fake = FakeDatabaseService()
        Dataset.build(self.fake)
        self.service = AuthService(self.fake)

    def test_known_email(self):
        assert self.service.verify_user_exists(Emails.OWNER) is True

    def test_unknown_email(self):
        assert self.service.verify_user_exists("nobody@example.com") is False


class TestMagicLinks:
    def setup_method(self):
        self.fake = FakeDatabaseService()
        Dataset.build(self.fake)
        self.service = AuthService(self.fake)

    @staticmethod
    def _seed_token(fake, token, *, used=False, one_time=True, expires_in=timedelta(minutes=15), created_ago=timedelta(seconds=1)):
        now = datetime.now(timezone.utc)
        fake.rows("auth_links").append(
            {
                "external_id": token,
                "token": token,
                "email": Emails.OWNER,
                "used": used,
                "one_time_link": one_time,
                "expires_at": now + expires_in,
                "created_at": now - created_ago,
                "used_at": None,
            }
        )

    def test_build_magic_link_stores_row_and_returns_url(self):
        link = self.service.build_magic_link(Emails.OWNER, base_url="https://app.example")
        assert "/auth/action/verify-link?token=" in link
        assert link.startswith("https://app.example")
        rows = self.fake.rows("auth_links")
        assert len(rows) == 1
        assert rows[0]["email"] == Emails.OWNER
        assert rows[0]["one_time_link"] is True
        # store_auth_token never writes ``used`` — the DB column default
        # (false) is what makes a fresh link usable.
        assert "used" not in rows[0]

    def test_verify_token_happy_path_marks_one_time_used(self):
        self._seed_token(self.fake, "tok-fresh")
        result = self.service.verify_token("tok-fresh")
        assert result["email"] == Emails.OWNER
        payload = pyjwt.decode(
            result["jwt"], os.environ["JWT_PRIVATE_KEY"], algorithms=["HS256"]
        )
        assert payload["email"] == Emails.OWNER
        row = next(r for r in self.fake.rows("auth_links") if r["token"] == "tok-fresh")
        assert row["used"] is True

    def test_unknown_token(self):
        with pytest.raises(ValueError, match="Invalid token"):
            self.service.verify_token("nope")

    def test_used_token(self):
        self._seed_token(self.fake, "tok-used", used=True)
        with pytest.raises(ValueError, match="already been used"):
            self.service.verify_token("tok-used")

    def test_expired_token(self):
        self._seed_token(self.fake, "tok-old", expires_in=timedelta(minutes=-1))
        with pytest.raises(ValueError, match="expired"):
            self.service.verify_token("tok-old")

    def test_reusable_fresh_link_not_consumed(self):
        self._seed_token(self.fake, "tok-reuse", one_time=False)
        self.service.verify_token("tok-reuse")
        row = next(r for r in self.fake.rows("auth_links") if r["token"] == "tok-reuse")
        assert row["used"] is False

    def test_reusable_link_retired_after_24h(self):
        self._seed_token(
            self.fake, "tok-stale", one_time=False, created_ago=timedelta(hours=25)
        )
        self.service.verify_token("tok-stale")
        row = next(r for r in self.fake.rows("auth_links") if r["token"] == "tok-stale")
        assert row["used"] is True


class TestCreateJwt:
    def setup_method(self):
        self.fake = FakeDatabaseService()
        Dataset.build(self.fake)
        self.service = AuthService(self.fake)

    def test_claims_shape(self):
        # OWNER is a plain member of both seeded groups.
        token = self.service.create_jwt(Emails.OWNER)
        payload = pyjwt.decode(
            token, os.environ["JWT_PRIVATE_KEY"], algorithms=["HS256"]
        )
        assert payload["email"] == Emails.OWNER
        assert payload["username"] == "Owner User"
        assert payload["token_version"] == JWT_PAYLOAD_VERSION
        assert payload["authorizations"] == ["is_viewer"]
        assert payload["group_authorizations"] == {
            Ids.DEFAULT_GROUP: ["is_viewer"],
            Ids.OTHER_GROUP: ["is_viewer"],
        }

    def test_union_across_groups(self):
        self.fake.rows("game_group_users").append(
            {
                "game_group_external_id": Ids.OTHER_GROUP,
                "user_email": Emails.CONTRIBUTOR,
                "authorizations": "is_viewer,is_contributor",
            }
        )
        payload = pyjwt.decode(
            self.service.create_jwt(Emails.CONTRIBUTOR),
            os.environ["JWT_PRIVATE_KEY"],
            algorithms=["HS256"],
        )
        # Flat union is deduped and sorted across all memberships.
        assert payload["authorizations"] == ["is_contributor", "is_viewer"]
        assert set(payload["group_authorizations"][Ids.OTHER_GROUP]) == {
            "is_viewer",
            "is_contributor",
        }


class TestPinFlow:
    def setup_method(self):
        self.fake = FakeDatabaseService()
        Dataset.build(self.fake)
        self.service = AuthService(self.fake)

    def test_validate_pin_format(self):
        self.service.validate_pin_format("1234")
        self.service.validate_pin_format("12345678")
        for bad in ("123", "123456789", "abcd", "12 34", ""):
            with pytest.raises(ValueError, match="PIN"):
                self.service.validate_pin_format(bad)

    def test_set_pin_stores_argon2_hash(self):
        self.service.set_pin(Emails.OWNER, "12345")
        row = next(r for r in self.fake.rows("users") if r["email"] == Emails.OWNER)
        assert str(row["pin_hash"]).startswith("$argon2")

    def test_rejects_bad_pin_format_on_set(self):
        with pytest.raises(ValueError, match="PIN"):
            self.service.set_pin(Emails.OWNER, "12")

    @staticmethod
    def _seed_link(fake, email, token="tok-pin"):
        now = datetime.now(timezone.utc)
        fake.rows("auth_links").append(
            {
                "external_id": token,
                "token": token,
                "email": email,
                "used": True,
                "one_time_link": True,
                "expires_at": now - timedelta(minutes=5),
                "created_at": now - timedelta(minutes=20),
                "used_at": now - timedelta(minutes=10),
            }
        )

    def test_verify_pin_reactivates_last_link(self):
        self.service.set_pin(Emails.OWNER, "12345")
        self._seed_link(self.fake, Emails.OWNER)
        self.service.verify_pin_and_reactivate_link(Emails.OWNER, "12345")
        row = next(r for r in self.fake.rows("auth_links") if r["token"] == "tok-pin")
        assert row["used"] is False
        # NB: upsert_records(exclude_none=True) drops the used_at=None reset;
        # verify_token gates on `used`, so this is informational only.
        assert row["expires_at"] > datetime.now(timezone.utc)

    def test_incorrect_pin(self):
        self.service.set_pin(Emails.OWNER, "12345")
        self._seed_link(self.fake, Emails.OWNER)
        with pytest.raises(ValueError, match="Incorrect PIN"):
            self.service.verify_pin_and_reactivate_link(Emails.OWNER, "99999")

    def test_no_pin_set(self):
        with pytest.raises(ValueError, match="No PIN is set"):
            self.service.verify_pin_and_reactivate_link(Emails.OWNER, "12345")

    def test_unknown_email(self):
        with pytest.raises(ValueError, match="Email not found"):
            self.service.verify_pin_and_reactivate_link("nobody@example.com", "12345")

    def test_no_magic_link(self):
        self.service.set_pin(Emails.OWNER, "12345")
        with pytest.raises(ValueError, match="No magic link found"):
            self.service.verify_pin_and_reactivate_link(Emails.OWNER, "12345")
