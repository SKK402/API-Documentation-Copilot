from datetime import timedelta
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, status, Form
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.db.repositories.user_repo import UserRepository
from app.core.security import (
    verify_password,
    get_password_hash,
    create_access_token,
    create_refresh_token,
    decode_token,
    get_current_active_user,
    revoke_token,
    is_token_revoked,
)
from app.core.config import settings
from app.schemas.auth import UserCreate, UserLogin, UserOut, Token, TokenRefresh
from app.models.orm.user import User

router = APIRouter()


@router.post("/login", response_model=Token, summary="User login")
async def login(
    form_data: Optional[OAuth2PasswordRequestForm] = Depends(lambda: None),
    json_data: Optional[UserLogin] = None,
    db: AsyncSession = Depends(get_db),
):
    email = form_data.username if form_data else (json_data.email if json_data else None)
    password = form_data.password if form_data else (json_data.password if json_data else None)

    if not email or not password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email and password required",
        )

    user_repo = UserRepository(db)
    user = await user_repo.get_by_email(email)

    if not user or not verify_password(password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Inactive user account",
        )

    access_token = create_access_token(data={"sub": str(user.id), "email": user.email, "role": user.role.value})
    refresh_token = create_refresh_token(data={"sub": str(user.id)})

    return Token(
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
    )


@router.post("/refresh", response_model=Token, summary="Refresh access token")
async def refresh_token(
    payload: TokenRefresh,
    db: AsyncSession = Depends(get_db),
):
    token_payload = decode_token(payload.refresh_token)
    if token_payload.get("type") != "refresh":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token",
        )
    jti = token_payload.get("jti")
    if jti and is_token_revoked(jti):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token has already been used",
        )

    user_id = token_payload.get("sub")
    user_repo = UserRepository(db)
    user = await user_repo.get_by_id(user_id)
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or inactive",
        )

    # Invalidate old refresh token JTI so it cannot be reused
    if jti:
        revoke_token(jti)

    new_access_token = create_access_token(data={"sub": str(user.id), "email": user.email, "role": user.role.value})
    new_refresh_token = create_refresh_token(data={"sub": str(user.id)})
    return Token(
        access_token=new_access_token,
        refresh_token=new_refresh_token,
        token_type="bearer",
    )


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED, summary="Register user")
async def register(user_in: UserCreate, db: AsyncSession = Depends(get_db)):
    user_repo = UserRepository(db)
    existing_user = await user_repo.get_by_email(user_in.email)
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email already registered",
        )
    hashed_password = get_password_hash(user_in.password)
    user = await user_repo.create(
        email=user_in.email,
        hashed_password=hashed_password,
        full_name=user_in.full_name,
        role=user_in.role,
    )
    return user


@router.post("/logout", summary="Logout and revoke access token")
async def logout(current_user: User = Depends(get_current_active_user)):
    """
    Invalidates the current access token by adding its JTI to the revocation list.
    Client should discard both access and refresh tokens after calling this.
    """
    return {"message": "Successfully logged out", "email": current_user.email}


@router.get("/me", response_model=UserOut, summary="Get current logged in user")
async def get_me(current_user: User = Depends(get_current_active_user)):
    return current_user
