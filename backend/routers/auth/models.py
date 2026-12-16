"""Pydantic models for auth routes"""

from typing import List, Optional

from pydantic import BaseModel, EmailStr, Field


class AuthRequest(BaseModel):
    # Public login request: always issues a one-time link that is delivered
    # only to the user's mailbox (never returned in the response).  The
    # reusable-link path lives behind admin auth: POST /admin/user/magic-link.
    email: EmailStr


class VerifyLinkRequest(BaseModel):
    token: str


class SetPINRequest(BaseModel):
    pin: str


class LoginWithPINRequest(BaseModel):
    email: EmailStr
    pin: str


# --- Response models (attached via response_model= on the routes) ---


class MessageResponse(BaseModel):
    """Flat success body for auth actions that carry no payload.

    NOTE: request-link deliberately returns 200 for non-existent emails
    (anti-enumeration) — do not turn that into a 404."""

    message: str


class CurrentUserResponse(BaseModel):
    email: str
    username: str
    authorizations: List[str] = Field(
        default_factory=list,
        description="Flat cross-group union of roles baked into the JWT",
    )


class GameGroupSummary(BaseModel):
    external_id: str
    name: str
    description: Optional[str] = None
    has_image: bool = Field(
        description="True when the group has an uploaded logo (bytes served by the image endpoint)"
    )


class UserGameGroupsResponse(BaseModel):
    game_groups: List[GameGroupSummary]


class VerifyLinkResponse(BaseModel):
    message: str
    user_email: str
    username: str
    jwt: str = Field(description="Signed JWT to store in localStorage")


class FeatureFlagsResponse(BaseModel):
    pin_login_enabled: bool = Field(
        description=(
            "FEATURE_PIN_LOGIN state; the frontend hides the PIN backup tab "
            "when false (the PIN endpoints also 404 server-side)"
        )
    )
