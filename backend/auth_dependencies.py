import jwt
from fastapi import Depends, Header, HTTPException

from jwt_config import JWT_PAYLOAD_VERSION, JWTConfig


class AuthDependencies:
    """Class to handle authentication dependencies for FastAPI endpoints"""

    def __init__(self):
        # No default: startup fails loudly if JWT_PRIVATE_KEY is missing
        # (see jwt_config), so the secret is guaranteed here.
        self.jwt_secret = JWTConfig().get_jwt_secret()
        self.jwt_algorithm = "HS256"

    def verify_jwt_token(self, token: str) -> dict:
        """
        Verify JWT token and extract user information

        Args:
            token: JWT token string

        Returns:
            Dictionary containing user information from token

        Raises:
            HTTPException: If token is invalid, expired, or minted under a
                stale payload schema (missing or outdated ``token_version``)
        """
        try:
            # Never log the token or the secret — docker logs are readable.
            payload = jwt.decode(
                token, self.jwt_secret, algorithms=[self.jwt_algorithm]
            )
            print(f"Decoded JWT payload: {payload}")
        except jwt.ExpiredSignatureError:
            print("JWT token has expired")
            raise HTTPException(status_code=401, detail="Token has expired")
        except jwt.InvalidTokenError:
            print("Invalid JWT token")
            raise HTTPException(status_code=401, detail="Invalid token")

        # Stale payload schema (minted before the current claim set, or
        # before a claim-schema bump): reject with 401 so the frontend's
        # existing non-200 handling clears the token and shows the login
        # view, instead of the user hitting 403s on group-scoped routes.
        if payload.get("token_version") != JWT_PAYLOAD_VERSION:
            print("JWT token has a stale payload version")
            raise HTTPException(
                status_code=401,
                detail="Token is outdated; please log out and log back in",
            )
        return payload

    def get_current_user(self, authorization: str | None = Header(None)):
        """Dependency to verify user is authenticated"""
        if not authorization:
            raise HTTPException(status_code=401, detail="Not authenticated")

        if not authorization.startswith("Bearer "):
            raise HTTPException(status_code=401, detail="Invalid authentication scheme")

        token = authorization.replace("Bearer ", "")
        user = self.verify_jwt_token(token)

        if "email" not in user:
            raise HTTPException(status_code=401, detail="Invalid token payload")

        return user

    def _get_current_user_dependency(self):
        """Helper to create a dependency for get_current_user"""

        def dependency(authorization: str | None = Header(None)):
            # The header carries the JWT — do not log it.
            return self.get_current_user(authorization)

        return dependency

    def require_contributor(self, current_user: dict):
        """Dependency to verify user has contributor access"""
        authorizations = current_user.get("authorizations", [])
        if "is_contributor" not in authorizations and "is_admin" not in authorizations:
            raise HTTPException(status_code=403, detail="Contributor access required")
        return current_user

    def _get_require_contributor_dependency(self):
        """Helper to create a dependency for require_contributor"""

        def dependency(
            current_user: dict = Depends(self._get_current_user_dependency()),  # noqa: B008
        ):
            return self.require_contributor(current_user)

        return dependency

    def require_admin(self, current_user: dict):
        """Dependency to verify user has admin access"""
        if "is_admin" not in current_user.get("authorizations", []):
            raise HTTPException(status_code=403, detail="Admin access required")
        return current_user

    def _get_require_admin_dependency(self):
        """Helper to create a dependency for require_admin"""

        def dependency(
            current_user: dict = Depends(self._get_current_user_dependency()),  # noqa: B008
        ):
            return self.require_admin(current_user)

        return dependency

    def require_groups_admin(self, current_user: dict):
        """Dependency to verify user has game group administration access"""
        if "is_groups_admin" not in current_user.get("authorizations", []):
            raise HTTPException(
                status_code=403, detail="Groups admin access required"
            )
        return current_user

    def _get_require_groups_admin_dependency(self):
        """Helper to create a dependency for require_groups_admin"""

        def dependency(
            current_user: dict = Depends(self._get_current_user_dependency()),  # noqa: B008
        ):
            return self.require_groups_admin(current_user)

        return dependency

    def require_viewer(self, current_user: dict):
        """Dependency to verify user has viewer access"""
        authorizations = current_user.get("authorizations", [])
        if not any(
            r in authorizations for r in ("is_viewer", "is_contributor", "is_admin")
        ):
            raise HTTPException(status_code=403, detail="Viewer access required")
        return current_user

    def _get_require_viewer_dependency(self):
        """Helper to create a dependency for require_viewer"""

        def dependency(
            current_user: dict = Depends(self._get_current_user_dependency()),  # noqa: B008
        ):
            return self.require_viewer(current_user)

        return dependency

    # ------------------------------------------------------------------
    # Group-scoped authorization checks — JWT payload only, no DB query.
    # The routers call these after resolving the request's game group id
    # (the id arrives in query/body/path, so a FastAPI dependency cannot
    # see it for POST bodies).  The coarse require_* dependencies above
    # stay as the gate for endpoints that are not group-scoped.
    # ------------------------------------------------------------------

    def get_group_authorizations(self, current_user: dict, game_group_id: str) -> list:
        """The authorizations this user's JWT grants them in one game group.

        Reads the ``group_authorizations`` claim baked at login
        (``{game group external id: [authorizations]}``).  A group the user
        is not a member of yields an empty list, so the caller 403s and the
        user must log out and back in to pick up group permissions.  Tokens
        minted before the claim existed are rejected earlier — the
        ``token_version`` gate in ``verify_jwt_token`` 401s them."""
        group_authorizations = current_user.get("group_authorizations") or {}
        return group_authorizations.get(str(game_group_id), [])

    def require_group_viewer(self, current_user: dict, game_group_id: str) -> dict:
        """Guard: viewer (or higher) authorization in this specific group."""
        authorizations = self.get_group_authorizations(current_user, game_group_id)
        if not any(
            r in authorizations for r in ("is_viewer", "is_contributor", "is_admin")
        ):
            raise HTTPException(
                status_code=403, detail="Viewer access required for this game group"
            )
        return current_user

    def require_group_contributor(self, current_user: dict, game_group_id: str) -> dict:
        """Guard: contributor (or admin) authorization in this specific group."""
        authorizations = self.get_group_authorizations(current_user, game_group_id)
        if "is_contributor" not in authorizations and "is_admin" not in authorizations:
            raise HTTPException(
                status_code=403, detail="Contributor access required for this game group"
            )
        return current_user

    def require_group_admin(self, current_user: dict, game_group_id: str) -> dict:
        """Guard: admin authorization in this specific group."""
        authorizations = self.get_group_authorizations(current_user, game_group_id)
        if "is_admin" not in authorizations:
            raise HTTPException(
                status_code=403, detail="Admin access required for this game group"
            )
        return current_user
