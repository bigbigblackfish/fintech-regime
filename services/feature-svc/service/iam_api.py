"""权限管理接口。登录与菜单也放在这里，避免再按角色名分支。"""
from __future__ import annotations

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

from core.audit import AuditUnavailable
from core.iam import (
    IamError,
    IamUnavailable,
    assign_roles,
    authenticate,
    catalog,
    create_role,
    create_user,
    replace_grants,
    session_view,
    update_role,
    update_user,
)


class LoginIn(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=128)


class RoleIn(BaseModel):
    role_code: str = Field(..., min_length=1, max_length=32)
    display_name: str = Field(..., min_length=1, max_length=64)


class RolePatch(BaseModel):
    display_name: str | None = Field(default=None, max_length=64)
    enabled: bool | None = None


class UserIn(BaseModel):
    username: str = Field(..., min_length=1, max_length=32)
    display_name: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=8, max_length=128)


class UserPatch(BaseModel):
    display_name: str | None = Field(default=None, max_length=64)
    enabled: bool | None = None
    password: str | None = Field(default=None, max_length=128)


class AssignIn(BaseModel):
    roles: list[str] = Field(default_factory=list)


class GrantsIn(BaseModel):
    menu_codes: list[str] = Field(default_factory=list)


def _raise(exc: Exception) -> None:
    if isinstance(exc, IamError):
        raise HTTPException(exc.status, exc.detail) from exc
    if isinstance(exc, IamUnavailable):
        raise HTTPException(503, "权限数据不可用") from exc
    if isinstance(exc, AuditUnavailable):
        raise HTTPException(503, "审计不可用，本次变更未保存") from exc
    raise exc


def _actor(request: Request) -> tuple[str, str]:
    auth = request.scope.get("auth") or {}
    username = str(auth.get("sub") or "")
    roles = auth.get("roles") if isinstance(auth.get("roles"), list) else []
    role = ",".join(str(item) for item in roles if item) or str(auth.get("role") or "")
    if not username:
        raise HTTPException(401, "缺少认证令牌")
    return username, role


def register_iam(app: FastAPI) -> None:
    @app.post("/api/v1/auth/login")
    def login(body: LoginIn) -> dict:
        try:
            found = authenticate(body.username.strip(), body.password)
        except IamUnavailable as exc:
            _raise(exc)
        if found is None:
            raise HTTPException(401, "账号或口令不正确")
        return found

    @app.get("/api/v1/auth/menus")
    def menus(request: Request) -> dict:
        username, _role = _actor(request)
        try:
            return session_view(username)
        except (IamError, IamUnavailable) as exc:
            _raise(exc)

    @app.get("/api/v1/iam/catalog")
    def iam_catalog(request: Request) -> dict:
        _actor(request)
        try:
            return catalog()
        except IamUnavailable as exc:
            _raise(exc)

    @app.post("/api/v1/iam/roles")
    def iam_create_role(body: RoleIn, request: Request) -> dict:
        actor, role = _actor(request)
        try:
            create_role(actor, role, body.role_code, body.display_name)
            return catalog()
        except (IamError, IamUnavailable, AuditUnavailable) as exc:
            _raise(exc)

    @app.patch("/api/v1/iam/roles/{role_code}")
    def iam_update_role(role_code: str, body: RolePatch, request: Request) -> dict:
        actor, role = _actor(request)
        try:
            update_role(actor, role, role_code, body.display_name, body.enabled)
            return catalog()
        except (IamError, IamUnavailable, AuditUnavailable) as exc:
            _raise(exc)

    @app.put("/api/v1/iam/grants/{role_code}")
    def iam_grants(role_code: str, body: GrantsIn, request: Request) -> dict:
        actor, role = _actor(request)
        try:
            replace_grants(actor, role, role_code, body.menu_codes)
            return catalog()
        except (IamError, IamUnavailable, AuditUnavailable) as exc:
            _raise(exc)

    @app.post("/api/v1/iam/users")
    def iam_create_user(body: UserIn, request: Request) -> dict:
        actor, role = _actor(request)
        try:
            create_user(actor, role, body.username, body.display_name, body.password)
            return catalog()
        except (IamError, IamUnavailable, AuditUnavailable) as exc:
            _raise(exc)

    @app.patch("/api/v1/iam/users/{username}")
    def iam_update_user(username: str, body: UserPatch, request: Request) -> dict:
        actor, role = _actor(request)
        try:
            update_user(actor, role, username, body.display_name, body.enabled, body.password)
            return catalog()
        except (IamError, IamUnavailable, AuditUnavailable) as exc:
            _raise(exc)

    @app.put("/api/v1/iam/assignments/{username}")
    def iam_assign(username: str, body: AssignIn, request: Request) -> dict:
        actor, role = _actor(request)
        try:
            assign_roles(actor, role, username, body.roles)
            return catalog()
        except (IamError, IamUnavailable, AuditUnavailable) as exc:
            _raise(exc)
