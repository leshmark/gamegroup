"""Pydantic models for admin routes"""

from typing import Optional

from pydantic import BaseModel, EmailStr, Field


class UserUpsert(BaseModel):
    email: EmailStr
    username: str = Field(..., min_length=1, max_length=255)
    is_viewer: bool = False
    is_contributor: bool = False
    is_admin: bool = False
    is_groups_admin: bool = False
    # GUID7 external id of the game group whose membership row carries these
    # authorizations; falls back to the Default group when omitted.
    game_group_id: Optional[str] = None


class GameGroupUpsert(BaseModel):
    # external_id (GUID7) identifies the group for updates; omitted on creates,
    # which are keyed on name.
    external_id: Optional[str] = None
    name: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = None


class GameGroupImageUpload(BaseModel):
    # Logo bytes base64-encoded (no data-URL prefix), sent as JSON so the
    # Brython frontend can reuse its existing ajax pattern.  The server
    # validates size and magic bytes before storing.
    image_base64: str
    content_type: str = Field(..., min_length=1, max_length=64)


class GameGroupMemberRequest(BaseModel):
    email: EmailStr


class MagicLinkRequest(BaseModel):
    # Admin-only reusable login link for an existing user (out-of-band
    # delivery); the public request-link endpoint never returns a link.
    email: EmailStr
