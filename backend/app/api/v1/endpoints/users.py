from typing import List
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.db.repositories.user_repo import UserRepository
from app.core.security import require_role, get_current_active_user
from app.models.orm.user import User, UserRole
from app.schemas.auth import UserOut, UserRoleUpdate

router = APIRouter()


@router.get("/me", response_model=UserOut, summary="Get current logged in user")
async def get_me(current_user: User = Depends(get_current_active_user)):
    """Returns the current authenticated user profile."""
    return current_user


@router.get("", response_model=List[UserOut], summary="List all users (Admin only)")
async def list_users(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    current_user: User = Depends(require_role(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Lists all users in the system. Restricted to administrators."""
    user_repo = UserRepository(db)
    return await user_repo.list_all(skip=skip, limit=limit)


@router.patch("/{user_id}/role", response_model=UserOut, summary="Update user role (Admin only)")
async def update_user_role(
    user_id: str,
    payload: UserRoleUpdate,
    current_user: User = Depends(require_role(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Updates a user's role. Restricted to administrators."""
    user_repo = UserRepository(db)
    user = await user_repo.get_by_id(user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    user.role = payload.role
    return await user_repo.update(user)
