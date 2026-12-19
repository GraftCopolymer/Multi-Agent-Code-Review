"""账户 API：/api/auth 下的验证码、注册、登录、密码重置与会话自省。"""

from collections.abc import Awaitable, Callable
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, Field

from code_review.auth.service import (
    AuthService,
    CodePurpose,
    InvalidCredentialsError,
    User,
)

_PURPOSES = Literal["register", "reset"]

class UserPublic(BaseModel):
    id: str
    email: str
    username: str

class TokenResponse(BaseModel):
    token: str
    expires_at: str
    user: UserPublic

class StatusResponse(BaseModel):
    status: str

class CodeRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    purpose: _PURPOSES

class RegisterRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=8)
    code: str = Field(min_length=4, max_length=12)

class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1)

class ResetRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    code: str = Field(min_length=4, max_length=12)
    new_password: str = Field(min_length=8)

def _user_public(user: User) -> UserPublic:
    return UserPublic(id=str(user.id), email=user.email, username=user.username)

def bearer_user(auth: AuthService) -> Callable[[str | None], Awaitable[User]]:
    """构造从 Authorization: Bearer 头解析当前用户的 FastAPI 依赖。"""

    async def dependency(
        authorization: Annotated[str | None, Header()] = None,
    ) -> User:
        if authorization is None or not authorization.startswith("Bearer "):
            raise InvalidCredentialsError("未登录或会话已过期")
        return await auth.require_user(authorization[len("Bearer ") :].strip())

    return dependency

def build_auth_router(auth: AuthService) -> APIRouter:
    router = APIRouter(prefix="/api/auth", tags=["auth"])

    @router.post(

        "/codes",

        response_model=StatusResponse,

        summary="发送邮箱验证码",

    )
    async def issue_code(payload: CodeRequest) -> StatusResponse:
        """按用途（注册 / 重置密码）向邮箱发送一次性验证码，带频率限制。"""
        await auth.request_code(payload.email, CodePurpose(payload.purpose))
        return StatusResponse(status="sent")

    @router.post(

        "/register",

        response_model=TokenResponse,

        summary="邮箱验证码注册",

    )
    async def register(payload: RegisterRequest) -> TokenResponse:
        """校验验证码后创建账户并登录；响应即携带会话令牌。"""
        session = await auth.register(
            payload.email, payload.username, payload.password, payload.code
        )
        user = await auth.require_user(session.token)
        return TokenResponse(
            token=session.token,
            expires_at=session.expires_at.isoformat(),
            user=_user_public(user),
        )

    @router.post(

        "/login",

        response_model=TokenResponse,

        summary="邮箱密码登录",

    )
    async def login(payload: LoginRequest) -> TokenResponse:
        """校验口令并签发新会话；Argon2id 哈希比对，不泄露账户存在性。"""
        session = await auth.login(payload.email, payload.password)
        user = await auth.require_user(session.token)
        return TokenResponse(
            token=session.token,
            expires_at=session.expires_at.isoformat(),
            user=_user_public(user),
        )

    @router.post(

        "/password/reset",

        response_model=StatusResponse,

        summary="重置密码",

    )
    async def reset_password(payload: ResetRequest) -> StatusResponse:
        """验证码通过后重置口令，并吊销该用户全部旧会话。"""
        await auth.reset_password(payload.email, payload.code, payload.new_password)
        return StatusResponse(status="reset")

    @router.get(

        "/me",

        response_model=UserPublic,

        summary="当前会话用户",

    )
    async def me(user: Annotated[User, Depends(bearer_user(auth))]) -> UserPublic:
        """返回当前 Bearer 会话对应的账户信息，用于前端路由守卫与会话恢复。"""
        return _user_public(user)

    @router.post(

        "/logout",

        response_model=StatusResponse,

        summary="登出当前会话",

    )
    async def logout(
        authorization: Annotated[str | None, Header()] = None,
    ) -> StatusResponse:
        """吊销当前 Bearer 会话；其他会话不受影响。"""
        if authorization is None or not authorization.startswith("Bearer "):
            raise InvalidCredentialsError("未登录或会话已过期")
        await auth.logout(authorization[len("Bearer ") :].strip())
        return StatusResponse(status="logged-out")

    return router
