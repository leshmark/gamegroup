"""Pydantic models for admin routes"""

from typing import Any, Dict, List, Optional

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


# --- Response models (attached via response_model= on the routes) ---
# users rows come from the users_with_authorizations view (dynamic columns,
# psycopg2 date objects), so those lists stay Dict[str, Any].  Group rows are
# fixed-shape and strictly typed; the router stringifies the uuid external ids
# so the models validate (jsonable_encoder used to do that on the wire).


class AuthorizationListResponse(BaseModel):
    authorizations: List[str]


class VoteHistoryWeek(BaseModel):
    week_start: str
    vote_count: int


class VoteHistoryGameItem(BaseModel):
    game_id: str
    title: str
    weekly_votes: List[VoteHistoryWeek]


class VoteHistoryResponse(BaseModel):
    weeks: List[str] = Field(description="Calendar week starts (oldest first)")
    games: List[VoteHistoryGameItem]


class GameGroupAdminItem(BaseModel):
    external_id: str
    name: str
    description: Optional[str] = None
    member_count: int
    has_image: bool


class GameGroupListResponse(BaseModel):
    game_groups: List[GameGroupAdminItem]
    count: int


class GroupUpsertResponse(BaseModel):
    message: str
    group_id: str
    name: str


class GroupImageUploadResponse(BaseModel):
    message: str
    group_id: str
    size: int = Field(description="Stored image size in bytes")


class GroupDeleteResponse(BaseModel):
    message: str
    group_id: str


class GroupUserListResponse(BaseModel):
    users: List[Dict[str, Any]] = Field(
        description="users_with_authorizations rows; 'authorizations' is this group's per-membership value"
    )
    count: int


class GroupMemberAddResponse(BaseModel):
    message: str
    group_id: str
    email: str


class GroupMemberRemoveResponse(BaseModel):
    message: str
    group_id: str
    email: str


class UserListResponse(BaseModel):
    users: List[Dict[str, Any]]
    count: int


class UserUpsertResponse(BaseModel):
    message: str
    user_id: str
    email: str
    username: str


class MagicLinkResponse(BaseModel):
    message: str
    magic_link: str = Field(description="Reusable login link for out-of-band delivery")


class UserDeleteResponse(BaseModel):
    message: str
    username: str
    user_id: str
