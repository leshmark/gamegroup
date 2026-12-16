"""Authentication routes for user login and verification"""

import uuid

from fastapi import APIRouter, HTTPException, Depends, Request
from fastapi.responses import Response
import logging

from ..request_helpers import RequestHelpers
from .models import (
    AuthRequest,
    CurrentUserResponse,
    FeatureFlagsResponse,
    LoginWithPINRequest,
    MessageResponse,
    SetPINRequest,
    UserGameGroupsResponse,
    VerifyLinkRequest,
    VerifyLinkResponse,
)
from .auth_service import AuthService
from .email_service import EmailService
from auth_dependencies import AuthDependencies
from database_service import DatabaseService
from feature_flags import FeatureFlags

logger = logging.getLogger(__name__)


class AuthRouter:
    def __init__(self):
        self.db_service = DatabaseService()
        self.auth_service = AuthService(self.db_service)
        self.email_service = EmailService()
        self.auth_dependencies = AuthDependencies()
        self.request_helpers = RequestHelpers()
        self.router = self._build_router()

    def _build_router(self) -> APIRouter:
        router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
        get_current_user = self.auth_dependencies._get_current_user_dependency()

        @router.get("/me", response_model=CurrentUserResponse)
        def get_current_user_info(current_user: dict = Depends(get_current_user)):
            """Get current authenticated user information from JWT token, including their authorizations"""
            return self._get_current_user_info(current_user)

        # Stays 200 for unknown emails on purpose (no user enumeration).
        @router.post("/action/request-link", response_model=MessageResponse)
        def request_auth_link(auth_request: AuthRequest, request: Request):
            """Request a one-time authentication link via email"""
            return self._request_auth_link(auth_request, request)

        @router.post("/action/verify-link", response_model=VerifyLinkResponse)
        def verify_auth_link(verify_request: VerifyLinkRequest):
            """Verify the one-time authentication link"""
            return self._verify_auth_link(verify_request)

        require_viewer = self.auth_dependencies._get_require_viewer_dependency()

        @router.get("/game-group", response_model=UserGameGroupsResponse)
        def get_user_game_groups(current_user: dict = Depends(require_viewer)):
            """List the game groups the authenticated user belongs to (viewer access required). Used by the nav group switcher."""
            return self._get_user_game_groups(current_user)

        # Deliberately unauthenticated: <img> tags cannot send the Bearer
        # header, and the GUID7 group id is an unguessable capability.  Only
        # the logo image itself is exposed.
        @router.get("/game-group/{group_id}/image")
        def get_game_group_image(group_id: str):
            """Serve a game group's uploaded logo image."""
            return self._get_game_group_image(group_id)

        # Public: the login page fetches it (before any auth) to decide
        # whether to render the PIN tab.  This only gates UI rendering —
        # the PIN actions below enforce the same flag themselves, so a
        # hidden tab is not the security boundary.
        @router.get("/feature-flags", response_model=FeatureFlagsResponse)
        def get_feature_flags():
            """Feature-flag state consumed by the frontend (UI gating only)."""
            return self._get_feature_flags()

        @router.post("/action/set-pin", response_model=MessageResponse)
        def set_pin(set_pin_request: SetPINRequest, current_user: dict = Depends(require_viewer)):
            """Set or reset the PIN for the authenticated user"""
            return self._set_pin(set_pin_request, current_user)

        @router.post("/action/login-with-pin", response_model=MessageResponse)
        def login_with_pin(login_request: LoginWithPINRequest):
            """Authenticate using email and PIN backup, returning a JWT"""
            return self._login_with_pin(login_request)

        return router

    def _get_current_user_info(self, current_user: dict):
        try:
            return {
                "email": current_user["email"],
                "username": current_user.get("username", ""),
                "authorizations": current_user.get("authorizations", []),
            }
        except Exception as e:
            raise HTTPException(
                status_code=500, detail=f"Failed to retrieve user info: {str(e)}"
            )

    def _get_user_game_groups(self, current_user: dict):
        try:
            memberships = self.db_service.read_table(
                table_name="game_group_users",
                filter_criteria=[
                    {"col": "user_email", "op": "=", "val": current_user["email"]}
                ],
                columns=["game_group_external_id"],
            )
            if not memberships:
                return {"game_groups": []}

            group_ids = [m["game_group_external_id"] for m in memberships]
            groups = self.db_service.read_table(
                table_name="game_groups",
                filter_criteria=[{"col": "external_id", "op": "IN", "val": group_ids}],
                columns=[
                    "external_id",
                    "name",
                    "description",
                    "image_content_type",
                ],
                sort_by="name",
                sort_order="ASC",
            )
            for group in groups:
                # Presence flag only; the bytes come from the image endpoint.
                # str(external_id): the strict response model can't take
                # psycopg2's uuid.UUID objects (jsonable_encoder did that).
                group["external_id"] = str(group["external_id"])
                group["has_image"] = bool(group.pop("image_content_type", None))
            return {"game_groups": groups}
        except Exception as e:
            raise HTTPException(
                status_code=500, detail=f"Failed to retrieve game groups: {str(e)}"
            )

    def _get_game_group_image(self, group_id: str):
        try:
            uuid.UUID(str(group_id))
        except ValueError:
            raise HTTPException(
                status_code=404, detail=f"Game group '{group_id}' not found"
            )

        conn = self.db_service.get_connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute(
                    "SELECT image, image_content_type FROM game_groups WHERE external_id = %s",
                    (group_id,),
                )
                row = cursor.fetchone()
        finally:
            conn.close()

        if not row or row[0] is None:
            raise HTTPException(status_code=404, detail="No image for this game group")

        return Response(
            content=bytes(row[0]),
            media_type=row[1] or "application/octet-stream",
            headers={"Cache-Control": "no-cache"},
        )

    def _request_auth_link(self, auth_request: AuthRequest, request: Request):
        """Public login-link request.

        Always issues a **one-time** link delivered only to the user's
        mailbox; the link is never included in the API response, so an
        unauthenticated caller cannot obtain a credential for someone else's
        address.  The admin-only reusable-link path is
        ``POST /api/v1/admin/user/magic-link``.
        """
        email = auth_request.email
        base_url = self.request_helpers.extract_base_url(request)
        logger.info(f"Extracted base_url: {base_url}")

        send_link = True
        try:
            if self.auth_service.verify_user_exists(email):
                magic_link = self.auth_service.build_magic_link(
                    email, base_url=base_url, one_time_link=True
                )
            else:
                logger.warning(f"Authentication requested for non-existent email: {email}")
                send_link = False
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Magic Link generation error: {str(e)}")

        try:
            if send_link:
                self.email_service.send_auth_email(email, magic_link)
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to send authentication email: {str(e)}")

        # Same response whether or not the email exists (no user enumeration),
        # and never the link itself.
        return {"message": "Authentication link sent to your email"}

    def _verify_auth_link(self, verify_request: VerifyLinkRequest):
        try:
            result = self.auth_service.verify_token(verify_request.token)
            return {
                "message": "Authentication successful",
                "user_email": result["email"],
                "username": result.get("username", ""),
                "jwt": result["jwt"],
            }
        except ValueError as e:
            logger.warning(f"Token verification failed - invalid token: {str(e)}")
            raise HTTPException(status_code=400, detail=str(e))

    def _get_feature_flags(self):
        return {"pin_login_enabled": FeatureFlags.pin_login_enabled()}

    def _set_pin(self, set_pin_request: SetPINRequest, current_user: dict):
        if not FeatureFlags.pin_login_enabled():
            # FEATURE_PIN_LOGIN off: behave exactly like a route that does
            # not exist (same body FastAPI itself would return).
            raise HTTPException(status_code=404, detail="Not Found")
        try:
            self.auth_service.set_pin(current_user["email"], set_pin_request.pin)
            return {"message": "PIN set successfully"}
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to set PIN: {str(e)}")

    def _login_with_pin(self, login_request: LoginWithPINRequest):
        if not FeatureFlags.pin_login_enabled():
            # FEATURE_PIN_LOGIN off: same route-absent 404 as _set_pin.
            raise HTTPException(status_code=404, detail="Not Found")
        try:
            self.auth_service.verify_pin_and_reactivate_link(
                login_request.email, login_request.pin
            )
            return {
                "message": "PIN verified. Your login link has been reactivated for 15 minutes — please click it to complete sign-in."
            }
        except ValueError as e:
            logger.warning(f"PIN login failed for {login_request.email}: {str(e)}")
            # Use a generic message to avoid leaking whether the email exists
            raise HTTPException(status_code=401, detail="Invalid email or PIN, or no prior login link exists for this account")
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Login error: {str(e)}")


_handler = AuthRouter()
router = _handler.router
