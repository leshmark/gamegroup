"""Pydantic models for game routes"""

from pydantic import BaseModel, Field, model_validator
from typing import Any, Dict, Optional, List


class GameCreate(BaseModel):
    game_id: Optional[str] = None  # External GUID7 id, for updating an existing game
    title: Optional[str] = Field(None, min_length=1, max_length=255)
    # Username is the transport format (owner rule 2026-12-29); emails are
    # still accepted and decoded to canonical users.email on write.
    owner: Optional[str] = Field(None, min_length=1, max_length=255, description="Username of the owner (email accepted for legacy clients)")
    min_players: Optional[int] = Field(None, ge=1)
    max_players: Optional[int] = Field(None, ge=1)
    description: Optional[str] = None
    short_description: Optional[str] = Field(None, max_length=2000)
    tags: Optional[List[str]] = None
    image_url: Optional[str] = Field(None, max_length=25000)
    bgg_link: Optional[str] = Field(None, max_length=500)
    bgg_rating: Optional[float] = Field(None, ge=0, le=9.9)
    favorited_by: Optional[List[str]] = Field(
        None,
        description="Full favorite set as usernames (matches the favorited_by array the games_with_users view returns); entries that match no user are dropped",
    )

    @model_validator(mode="before")
    def check_validity(cls, values):
        min_players = values.get('min_players')
        max_players = values.get('max_players')
        if min_players is not None and max_players is not None:
            if min_players > max_players:
                raise ValueError("Minimum players cannot be greater than maximum players")
        bgg_rating = values.get('bgg_rating')
        if bgg_rating is not None:
            if bgg_rating < 0 or bgg_rating > 9.9:
                raise ValueError("BGG rating must be between 0 and 9.9")
        return values


class AddGameByBGGLink(BaseModel):
    bgg_url: str = Field(..., description="BoardGameGeek URL for the game")
    owner: str = Field(..., min_length=1, max_length=255, description="Username of the owner (email accepted for legacy clients)")
    use_cached_info: bool = Field(
        False,
        description="Use cached BGG info from games_json when available before scraping BGG",
    )


class VoteRequest(BaseModel):
    vote: bool = Field(..., description="Vote value: true to vote, false to remove vote")
    game_group_id: Optional[str] = Field(None, description="External (GUID7 UUID) id of the game group the vote belongs to; defaults to the Default group")


# --- Response models (attached via response_model= on the routes) ---
# Rows that come straight from the games_with_users view stay Dict[str, Any]:
# the optional `columns` query parameter makes the per-row shape dynamic, and a
# strict model would silently drop columns the caller asked for.


class GameListResponse(BaseModel):
    games: List[Dict[str, Any]] = Field(
        description="Rows from the games_with_users view (username-keyed display columns; the email-bearing join keys 'owner_email'/'contributor_email' are stripped at the route boundary)"
    )
    total: int
    limit: int
    offset: int


class GameUpsertResponse(BaseModel):
    message: str
    game_id: str = Field(description="External GUID7 id of the added/updated game")


class AddGameByBGGResponse(BaseModel):
    message: str
    game_id: str
    bgg_id: int
    title: str
    owner: str


class CSVUploadResponse(BaseModel):
    message: str
    games_added: int
    errors: Optional[List[str]] = Field(
        None,
        description="Per-row import failures ('Row N: ...'); present (null) when the import is clean. Partial success stays HTTP 200 by design.",
    )


class GameDeleteResponse(BaseModel):
    message: str
    game_id: str


class VoteStatusResponse(BaseModel):
    game_id: str
    total_votes: int
    user_has_voted: bool


class VoteToggleResponse(BaseModel):
    message: str
    vote_id: Optional[str] = Field(None, description="External id of the created vote row; absent when a vote was removed")
    game_id: str
    voted: bool
