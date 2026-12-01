"""Pydantic models for game night routes"""

from pydantic import BaseModel, EmailStr, Field
from typing import Optional, List
from datetime import datetime


class GameNightSessionCreate(BaseModel):
    session_date: datetime = Field(..., description="Date and time of the play session")
    location: Optional[str] = Field(None, max_length=500, description="Location of the play session")
    games_played: List[str] = Field(default_factory=list, description="List of external (GUID7 UUID) game ids that were played")
    notes: Optional[str] = Field(None, description="Notes about the play session")
    attendees: Optional[List[EmailStr]] = Field(None, description="Emails of group members who attended; each must be a member of the session's game group")
    game_group_id: Optional[str] = Field(None, description="External (GUID7 UUID) id of the game group this session belongs to; defaults to the Default group")


class GameNightCommentCreate(BaseModel):
    comment_text: str = Field(..., min_length=1, max_length=5000, description="Comment text")
    contributor_name: Optional[str] = Field(None, max_length=255, description="Optional display name for guest users")
    game_group_id: Optional[str] = Field(None, description="External (GUID7 UUID) id of the game group this comment belongs to; defaults to the Default group")
