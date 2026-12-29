"""Pydantic models for game night routes"""

from pydantic import BaseModel, Field
from typing import Any, Dict, Optional, List
from datetime import datetime


class GameNightSessionCreate(BaseModel):
    session_date: datetime = Field(..., description="Date and time of the play session")
    location: Optional[str] = Field(None, max_length=500, description="Location of the play session")
    games_played: List[str] = Field(default_factory=list, description="List of external (GUID7 UUID) game ids that were played")
    notes: Optional[str] = Field(None, description="Notes about the play session")
    # Usernames are the transport format (owner rule 2026-12-29); each entry is
    # resolved to its canonical users.email server-side before the row is
    # written (emails still accepted for legacy clients/CSV-style input).
    attendees: Optional[List[str]] = Field(None, description="Usernames of group members who attended; each must resolve to a member of the session's game group")
    game_group_id: Optional[str] = Field(None, description="External (GUID7 UUID) id of the game group this session belongs to; defaults to the Default group")


class GameNightCommentCreate(BaseModel):
    comment_text: str = Field(..., min_length=1, max_length=5000, description="Comment text")
    contributor_name: Optional[str] = Field(None, max_length=255, description="Optional display name for guest users")
    game_group_id: Optional[str] = Field(None, description="External (GUID7 UUID) id of the game group this comment belongs to; defaults to the Default group")


# --- Response models (attached via response_model= on the routes) ---
# Session/comment/game rows come straight from the database (psycopg2 returns
# uuid/decimal/datetime objects that jsonable_encoder stringifies), so they stay
# Dict[str, Any]; the envelopes around them are strictly typed.


class GameNightSessionListResponse(BaseModel):
    sessions: List[Dict[str, Any]] = Field(
        description="game_night_sessions rows plus 'games_played_details' (external_id/title/image_url) and 'attendee_names'; email-bearing columns ('attendees', 'logged_by') are stripped at the route boundary"
    )
    total: int
    limit: int
    offset: int


class SessionCreateResponse(BaseModel):
    message: str
    session_id: str


class SessionDeleteResponse(BaseModel):
    message: str
    session_id: str


class RequestedGamesResponse(BaseModel):
    games: List[Dict[str, Any]] = Field(
        description="Top-voted games: external_id, title, bgg_rating, short_description, image_url, bgg_link, rules_link, min_players, max_players, next_play_vote_count"
    )


class VoteCountsResponse(BaseModel):
    vote_counts: Dict[str, int] = Field(description="game external id -> active vote count")
    cutoff: str = Field(description="ISO timestamp of the oldest vote still counted")


class VotersResponse(BaseModel):
    voters: List[str] = Field(description="Usernames of members with active votes (user records without a username are omitted, never their email)")
    cutoff: str


class GroupMemberItem(BaseModel):
    # Username only (owner rule 2026-12-29): /group-members feeds the session
    # form's attendee picker and the library owner dropdown — neither needs the
    # email, so it is never serialized here.
    username: str


class GroupMembersResponse(BaseModel):
    members: List[GroupMemberItem]


class DiscussionCommentsResponse(BaseModel):
    comments: List[Dict[str, Any]] = Field(
        description="game_night_comments rows (display_name is the author transport; 'author_email' is stripped at the route boundary)"
    )


class CommentCreateResponse(BaseModel):
    message: str
    comment_id: str


class CommentDeleteResponse(BaseModel):
    message: str
    comment_id: str
