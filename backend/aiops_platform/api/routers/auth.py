"""认证接口：登录、当前用户、修改密码。"""
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ...config import get_settings
from ...core.security import create_access_token, hash_password, verify_password
from ...db.models_user import User
from ..deps import CurrentUser, get_current_user, get_db

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    username: str
    role: str
    expires_minutes: int


class UserInfo(BaseModel):
    username: str
    role: str


class ChangePasswordRequest(BaseModel):
    old_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


@router.post("/login", response_model=TokenResponse)
def login(body: LoginRequest, db: Session = Depends(get_db)):
    settings = get_settings()
    user = db.scalar(select(User).where(User.username == body.username))
    # 用户不存在与密码错误返回同一文案，避免用户名枚举
    if user is None or not user.is_active or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="用户名或密码错误")
    token = create_access_token(
        subject=user.username,
        secret=settings.jwt_secret_key,
        expires_minutes=settings.jwt_expire_minutes,
        role=user.role,
    )
    return TokenResponse(
        access_token=token,
        username=user.username,
        role=user.role,
        expires_minutes=settings.jwt_expire_minutes,
    )


@router.get("/me", response_model=UserInfo)
def me(current: CurrentUser = Depends(get_current_user)):
    return UserInfo(username=current.username, role=current.role)


@router.post("/change-password")
def change_password(
    body: ChangePasswordRequest,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not get_settings().auth_enabled:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="认证未启用，无需修改密码")
    user = db.scalar(select(User).where(User.username == current.username))
    if user is None or not verify_password(body.old_password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="原密码错误")
    user.password_hash = hash_password(body.new_password)
    db.commit()
    return {"status": "ok"}


def ensure_initial_admin(db: Session) -> None:
    """users 表为空时创建初始 admin（密码来自 ADMIN_INITIAL_PASSWORD，首次登录后应立即修改）。"""
    settings = get_settings()
    if not settings.auth_enabled:
        return
    if db.scalar(select(User).limit(1)) is not None:
        return
    db.add(User(username="admin", password_hash=hash_password(settings.admin_initial_password), role="admin"))
    db.commit()
