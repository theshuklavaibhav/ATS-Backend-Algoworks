import re
import uuid
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator

EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class UserSignupRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=150, description="Full name")
    email: Annotated[str, Field(min_length=3, max_length=255, description="Corporate email")]
    password: str = Field(..., min_length=6, max_length=128, description="Account password")
    role: str | None = Field(default="HR", max_length=50, description="Role in organization")

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: str) -> str:
        clean = v.strip().lower()
        if not EMAIL_REGEX.match(clean):
            raise ValueError("Invalid email format")
        return clean

    @field_validator("role", mode="before")
    @classmethod
    def normalize_role(cls, v: object) -> str:
        if v is None or not str(v).strip():
            return "HR"
        return str(v).strip()


class UserLoginRequest(BaseModel):
    email: Annotated[str, Field(min_length=3, max_length=255, description="Registered email")]
    password: str = Field(..., description="Account password")

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: str) -> str:
        clean = v.strip().lower()
        if not EMAIL_REGEX.match(clean):
            raise ValueError("Invalid email format")
        return clean


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    email: str
    role: str
    created_at: datetime


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    user: UserResponse


class RefreshTokenRequest(BaseModel):
    refresh_token: str = Field(..., description="Valid refresh token")


class TokenRefreshResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
