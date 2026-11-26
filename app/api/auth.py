import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_refresh_token,
    hash_password,
    verify_password,
)
from app.db import get_db
from app.models import User
from app.schemas.auth import (
    RefreshTokenRequest,
    TokenRefreshResponse,
    TokenResponse,
    UserLoginRequest,
    UserResponse,
    UserSignupRequest,
)

logger = logging.getLogger("app.auth")
router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post(
    "/signup",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new recruiter/user",
)
async def signup(
    data: UserSignupRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> TokenResponse:
    clean_email = data.email.lower().strip()
    existing_user = await db.scalar(select(User).where(User.email == clean_email))
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="User with this email already exists",
        )

    assigned_role = data.role.strip() if data.role and data.role.strip() else "HR"
    new_user = User(
        name=data.name.strip(),
        email=clean_email,
        password_hash=hash_password(data.password.strip()),
        role=assigned_role,
    )
    db.add(new_user)
    await db.commit()
    await db.refresh(new_user)

    user_id_str = str(new_user.id)
    access_token = create_access_token(
        {
            "sub": user_id_str,
            "email": new_user.email,
            "role": new_user.role,
        }
    )
    refresh_token = create_refresh_token(
        {
            "sub": user_id_str,
            "email": new_user.email,
        }
    )

    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
        user=UserResponse.model_validate(new_user),
    )


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Authenticate user and retrieve access & refresh tokens",
)
async def login(
    data: UserLoginRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> TokenResponse:
    clean_email = data.email.lower().strip()
    user = await db.scalar(select(User).where(User.email == clean_email))

    password_valid = False
    if user:
        password_valid = verify_password(data.password, user.password_hash) or verify_password(
            data.password.strip(), user.password_hash
        )

    if not user or not password_valid:
        logger.warning(
            "Failed login attempt for email: %r (user exists in db: %s)",
            clean_email,
            bool(user),
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_id_str = str(user.id)
    access_token = create_access_token(
        {
            "sub": user_id_str,
            "email": user.email,
            "role": user.role,
        }
    )
    refresh_token = create_refresh_token(
        {
            "sub": user_id_str,
            "email": user.email,
        }
    )

    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
        user=UserResponse.model_validate(user),
    )


@router.post(
    "/refresh",
    response_model=TokenRefreshResponse,
    summary="Exchange refresh token for new access & refresh tokens",
)
async def refresh_tokens(
    data: RefreshTokenRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> TokenRefreshResponse:
    payload = decode_refresh_token(data.refresh_token.strip())
    if not payload or not payload.get("sub"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        user_uuid = uuid.UUID(str(payload["sub"]))
    except (ValueError, TypeError) as err:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid user identifier in refresh token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from err

    user = await db.scalar(select(User).where(User.id == user_uuid))
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User belonging to this token no longer exists",
            headers={"WWW-Authenticate": "Bearer"},
        )

    new_access_token = create_access_token(
        {
            "sub": str(user.id),
            "email": user.email,
            "role": user.role,
        }
    )
    new_refresh_token = create_refresh_token(
        {
            "sub": str(user.id),
            "email": user.email,
        }
    )

    return TokenRefreshResponse(
        access_token=new_access_token,
        refresh_token=new_refresh_token,
        token_type="bearer",
    )


@router.get(
    "/me",
    response_model=UserResponse,
    summary="Get profile details of the authenticated user",
)
async def get_me(
    current_user: Annotated[User, Depends(get_current_user)],
) -> UserResponse:
    return UserResponse.model_validate(current_user)


@router.get(
    "/users",
    response_model=list[UserResponse],
    summary="Get all registered/seeded users",
)
async def get_users(
    _current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[UserResponse]:
    users = await db.scalars(select(User).order_by(User.created_at.asc()))
    return [UserResponse.model_validate(u) for u in users]


@router.post(
    "/logout",
    summary="Log out current user (client clears JWT tokens)",
)
async def logout() -> dict[str, str]:
    return {"message": "Logged out successfully"}
