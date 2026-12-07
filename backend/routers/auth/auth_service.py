import os
import secrets
import re
from datetime import datetime, timedelta, timezone
import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, VerificationError, InvalidHashError

from jwt_config import JWT_PAYLOAD_VERSION, JWTConfig


class AuthService:
    """Service for handling authentication token generation and management"""

    def __init__(self, db_service):
        """
        Initialize auth service with configuration from environment variables

        Args:
            db_service: DatabaseService instance for storing tokens
        """
        self.base_url = os.getenv("BASE_URL", "http://localhost:8080")
        self.db_service = db_service
        # No default: a misconfigured deploy must fail loudly rather than
        # silently sign tokens with a well-known key (see jwt_config).
        self.jwt_secret = JWTConfig().get_jwt_secret()
        self.jwt_algorithm = "HS256"
        self._ph = PasswordHasher()

    def verify_user_exists(self, email: str) -> bool:
        """
        Check if a user with the given email exists in the database

        Args:
            email: User's email address to check

        Returns:
            True if user exists, False otherwise
        """
        results = self.db_service.read_table(
            table_name="users", filter_criteria=[{"col": "email", "op": "=", "val": email}]
        )
        return len(results) > 0

    def generate_auth_token(self) -> str:
        """Generate a secure random authentication token"""
        return secrets.token_urlsafe(32)

    def get_token_expiration(self, minutes: int = 15) -> datetime:
        """
        Calculate token expiration timestamp

        Args:
            minutes: Number of minutes until expiration (default: 15)

        Returns:
            Expiration timestamp
        """
        return datetime.now(timezone.utc) + timedelta(minutes=minutes)

    def build_magic_link(
        self, email: str, minutes: int = 15, base_url: str = None, one_time_link: bool = True
    ) -> str:
        """
        Generate token, store it in database, and build the magic link URL

        Args:
            email: User's email address
            minutes: Number of minutes until expiration (default: 15)
            base_url: Base URL to use for the magic link (optional, uses self.base_url if not provided)
            one_time_link: If True, the link is invalidated after first use (default: True)

        Returns:
            Complete magic link URL
        """
        # Generate secure random token
        token = self.generate_auth_token()

        # Set expiration time
        expires_at = self.get_token_expiration(minutes=minutes)

        # Store token in database
        self.store_auth_token(email, token, expires_at, one_time_link=one_time_link)

        # Use provided base_url or fall back to environment variable
        url_base = base_url if base_url else self.base_url

        # Build and return magic link
        return f"{url_base}/auth/action/verify-link?token={token}"

    def verify_token(self, token: str) -> dict:
        """
        Verify authentication token and mark it as used

        Args:
            token: Authentication token to verify

        Returns:
            Dictionary with email if valid

        Raises:
            ValueError: If token is invalid, expired, or already used
        """
        # Retrieve token from database
        results = self.db_service.read_table(
            table_name="auth_links",
            filter_criteria=[{"col": "token", "op": "=", "val": token}],
            columns=["email", "expires_at", "used", "one_time_link", "created_at"],
        )
        token_data = results[0] if results else None

        if not token_data:
            raise ValueError("Invalid token")

        # Check if token is already used
        if token_data["used"]:
            raise ValueError("Token has already been used")

        # Expiry is enforced for every link, one-time or reusable — a
        # reusable (admin resend) link must not outlive its expires_at.
        if datetime.now(timezone.utc) > token_data["expires_at"]:
            raise ValueError("Token has expired")

        # One-time links die on first use; reusable links stay valid until
        # expiry but are retired once they are more than 24 hours old.
        elapsed = datetime.now(timezone.utc) - token_data["created_at"]
        if token_data["one_time_link"] or elapsed >= timedelta(hours=24):
            self.mark_token_as_used(token)

        # Generate JWT for frontend
        jwt_token = self.create_jwt(token_data["email"])
        return {"email": token_data["email"], "jwt": jwt_token}

    def store_auth_token(self, email: str, token: str, expires_at: datetime, one_time_link: bool = True):
        """
        Store authentication token in the database

        Args:
            email: User's email address
            token: Generated authentication token
            expires_at: Token expiration timestamp
            one_time_link: If True, the link is invalidated after first use (default: True)
        """
        # Use upsert to insert the new token
        records = [
            (
                {},  # key_fields - empty for insert-only
                {
                    "email": email,
                    "token": token,
                    "expires_at": expires_at,
                    "one_time_link": one_time_link,
                },  # update_fields
            )
        ]

        successful_ids, errors = self.db_service.upsert_records("auth_links", records)

        if errors:
            raise ValueError(f"Failed to store auth token: {errors[0]['error']}")

    def mark_token_as_used(self, token: str):
        """
        Mark authentication token as used

        Args:
            token: Authentication token to mark as used
        """
        # Use upsert to update the token record
        records = [
            (
                {"token": token},  # key_fields - identifies the record
                {"used": True, "used_at": datetime.now(timezone.utc)},  # update_fields
            )
        ]

        successful_ids, errors = self.db_service.upsert_records("auth_links", records)

        if errors:
            raise ValueError(f"Failed to mark token as used: {errors[0]['error']}")

    def create_jwt(self, email: str, expires_in_hours: int = 8760) -> str:
        """
        Create a JWT token for authenticated user

        The payload carries the user's authorizations **per game group**
        (``group_authorizations``: ``{game group external id: [authorizations]}``,
        read straight from ``game_group_users``) so routers can check
        group-level permissions from the token without a DB query, plus the
        flat cross-group union (``authorizations``) that ``/auth/me`` and the
        frontend UI gating use.  Authorizations are baked at login — changes
        only take effect after logout/login (same as before).

        The payload also carries ``token_version`` (``jwt_config.JWT_PAYLOAD_VERSION``):
        the schema version of the claim set.  ``AuthDependencies.verify_jwt_token``
        rejects tokens whose version is missing or stale with a 401, which the
        frontend turns into a forced logout/re-login — so a claim-schema change
        (bump the constant) cleanly retires every token minted under the old
        schema instead of leaving them to fail as 403s.

        Args:
            email: User's email address
            expires_in_hours: Number of hours until JWT expiration (default: 8760)

        Returns:
            Encoded JWT token string
        """
        user_rows = self.db_service.read_table(
            table_name="users",
            filter_criteria=[{"col": "email", "op": "=", "val": email}],
            columns=["username"],
            limit=1,
        )
        user_data = user_rows[0] if user_rows else None

        memberships = self.db_service.read_table(
            table_name="game_group_users",
            filter_criteria=[{"col": "user_email", "op": "=", "val": email}],
            columns=["game_group_external_id", "authorizations"],
        )
        group_authorizations = {}
        for membership in memberships:
            auths = membership.get("authorizations") or ""
            group_authorizations[str(membership["game_group_external_id"])] = [
                k.strip() for k in auths.split(",") if k.strip()
            ]
        # Flat union across groups — kept for /auth/me, the frontend, and the
        # coarse require_* gates on non-group-scoped endpoints.
        union = sorted({a for auths in group_authorizations.values() for a in auths})

        payload = {
            "email": email,
            "username": (user_data or {}).get("username", ""),
            "exp": datetime.now(timezone.utc) + timedelta(hours=expires_in_hours),
            "iat": datetime.now(timezone.utc),
            "authorizations": union,
            "group_authorizations": group_authorizations,
            "token_version": JWT_PAYLOAD_VERSION,
        }

        # Payload is logged by design; the signing secret never is.
        print(f"Creating JWT with payload: {payload}")
        return jwt.encode(payload, self.jwt_secret, algorithm=self.jwt_algorithm)

    # ------------------------------------------------------------------
    # PIN backup authentication
    # ------------------------------------------------------------------

    _PIN_RE = re.compile(r"^\d{4,8}$")

    def validate_pin_format(self, pin: str) -> None:
        """Raise ValueError if pin does not match the required format (4–8 digits)."""
        if not self._PIN_RE.match(pin):
            raise ValueError("PIN must be 4–8 digits")

    def set_pin(self, email: str, pin: str) -> None:
        """
        Hash pin with Argon2id and store it in the users table.

        Args:
            email: Authenticated user's email address
            pin: Plain-text PIN to hash and store
        """
        self.validate_pin_format(pin)
        pin_hash = self._ph.hash(pin)
        records = [
            (
                {"email": email},
                {"pin_hash": pin_hash},
            )
        ]
        successful_ids, errors = self.db_service.upsert_records("users", records)
        if errors:
            raise ValueError(f"Failed to store PIN: {errors[0]['error']}")

    def verify_pin_and_reactivate_link(self, email: str, pin: str) -> None:
        """
        Verify the PIN for a user and reactivate their most-recent magic-link
        token (reset to unused, extend expiry by 15 minutes).

        The caller must subsequently click the reactivated magic link to obtain
        a JWT — this method intentionally does NOT issue one directly, so that
        both the link and the PIN are required to authenticate (2FA).

        Args:
            email: User's email address
            pin: Plain-text PIN supplied by the user

        Raises:
            ValueError: If the email doesn't exist, no PIN is set, the PIN is
                        wrong, or there is no prior magic-link to reactivate.
        """
        self.validate_pin_format(pin)

        # 1. Look up the user and their stored PIN hash
        results = self.db_service.read_table(
            table_name="users",
            filter_criteria=[{"col": "email", "op": "=", "val": email}],
            columns=["email", "pin_hash"],
        )
        if not results:
            raise ValueError("Email not found")

        user = results[0]
        stored_hash = user.get("pin_hash")
        if not stored_hash:
            raise ValueError("No PIN is set for this account")

        # 2. Verify the PIN
        try:
            self._ph.verify(stored_hash, pin)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            raise ValueError("Incorrect PIN")

        # 3. Rehash if needed (Argon2 parameter upgrade)
        if self._ph.check_needs_rehash(stored_hash):
            self.set_pin(email, pin)

        # 4. Reactivate the most-recent magic-link token — raises if none exists
        self._reactivate_last_token(email)

    def _reactivate_last_token(self, email: str) -> None:
        """
        Find the most-recently-created auth_link for *email* and reset it to
        unused with an expiry 15 minutes from now.

        Raises:
            ValueError: If no prior magic-link exists for this email.
        """
        results = self.db_service.read_table(
            table_name="auth_links",
            filter_criteria=[{"col": "email", "op": "=", "val": email}],
            columns=["token"],
            sort_by="created_at",
            sort_order="DESC",
            limit=1,
        )
        if not results:
            raise ValueError("No magic link found for this account. Please request a new one.")

        token = results[0]["token"]
        new_expiry = datetime.now(timezone.utc) + timedelta(minutes=15)
        records = [
            (
                {"token": token},
                {"used": False, "used_at": None, "expires_at": new_expiry},
            )
        ]
        self.db_service.upsert_records("auth_links", records)
