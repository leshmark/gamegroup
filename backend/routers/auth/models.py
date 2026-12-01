"""Pydantic models for auth routes"""

from pydantic import BaseModel, EmailStr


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
