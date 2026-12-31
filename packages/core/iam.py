"""账号、角色、子菜单授权。可见范围只读 iam_role_menu。

口令明文只在环境变量里出现一次，用来创建尚不存在的内置账号。库内只存 scrypt 哈希。
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import threading
from urllib.parse import unquote, urlparse

from core.guard import issue_token
from core.iam_catalog import (
    BUILTIN_ROLES,
    BUILTIN_USERS,
    CATALOG,
    SEED_ID,
    ADMIN_TOOL_SEED_ID,
    LAB_PAGE_SEED_ID,
    SPLIT_SEED_ID,
    admin_tool_grant_pairs,
    grants_to_apply,
    lab_grant_pairs,
    missing_menu_specs,
    reject_admin_iam_removal,
    shown_in_nav,
    split_grant_pairs,
)

log = logging.getLogger("iam")

_USER_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]{0,31}$")
_ROLE_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
_LOCK = threading.Lock()
_READY = False

# 路径前缀 → 持有其中任一 menu_code 即可。未列出的接口仍是持有令牌即可。
_GATES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("/api/v1/ingestion", ("ingest",)),
    ("/api/v1/demo/data", ("prepare",)),
    ("/api/v1/demo/model", ("prepare",)),
    ("/api/v1/ops/logs", ("run-logs",)),
    ("/api/v1/ops/clock", ("ingest", "run-logs")),
    ("/api/v1/unstruct/items", ("news",)),
    ("/api/v1/iam/roles", ("iam-roles",)),
    ("/api/v1/iam/users", ("iam-users",)),
    ("/api/v1/iam/grants", ("iam",)),
    ("/api/v1/iam/assignments", ("iam",)),
    ("/api/v1/iam/catalog", ("iam", "iam-roles", "iam-users")),
    ("/api/v1/iam", ("iam", "iam-roles", "iam-users")),
)


class IamError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


class IamUnavailable(RuntimeError):
    pass


def hash_password(password: str, salt: bytes | None = None) -> tuple[str, str]:
    if salt is None:
        salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return salt.hex(), digest.hex()


def verify_password(password: str, salt_hex: str, hash_hex: str) -> bool:
    try:
        salt = bytes.fromhex(salt_hex)
        _, digest = hash_password(password, salt)
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest, hash_hex)


def required_menus(path: str) -> tuple[str, ...] | None:
    path = path.rstrip("/") or "/"
    for prefix, codes in _GATES:
        if path == prefix or path.startswith(prefix + "/"):
            return codes
    return None


def connect(*, autocommit: bool = True):
    try:
        import pymysql
        import pymysql.cursors
    except Exception as exc:  # noqa: BLE001
        log.error("权限库驱动不可用: %s", exc)
        raise IamUnavailable("权限数据不可用") from exc
    url = os.environ.get("MYSQL_URL", "").strip()
    if not url:
        raise IamUnavailable("权限数据不可用")
    parsed = urlparse(url)
    try:
        return pymysql.connect(
            host=parsed.hostname or "mysql",
            port=parsed.port or 3306,
            user=unquote(parsed.username or "regime"),
            password=unquote(parsed.password or ""),
            database=(parsed.path or "/regime").lstrip("/") or "regime",
            charset="utf8mb4",
            cursorclass=pymysql.cursors.DictCursor,
            autocommit=autocommit,
            connect_timeout=5,
        )
    except Exception as exc:  # noqa: BLE001
        log.error("权限库连接失败: %s", exc)
        raise IamUnavailable("权限数据不可用") from exc


def _ensure_bootstrap() -> None:
    global _READY
    if _READY:
        return
    with _LOCK:
        if _READY:
            return
        conn = connect(autocommit=False)
        try:
            with conn.cursor() as cur:
                _ensure_roles(cur)
                _sync_catalog(cur)
                _apply_grants_once(cur)
                _apply_page_split_once(cur)
                _apply_lab_pages_once(cur)
                _apply_admin_tools_once(cur)
                _ensure_builtin_users(cur)
            conn.commit()
        except IamError:
            conn.rollback()
            raise
        except IamUnavailable:
            conn.rollback()
            raise
        except Exception as exc:  # noqa: BLE001
            conn.rollback()
            log.exception("权限种子失败")
            raise IamUnavailable("权限数据不可用") from exc
        finally:
            conn.close()
        _READY = True


def _ensure_roles(cur) -> None:
    for code, name, protected in BUILTIN_ROLES:
        cur.execute(
            "INSERT IGNORE INTO iam_role (role_code, display_name, enabled, protected) "
            "VALUES (%s, %s, 1, %s)",
            (code, name, protected),
        )


def _sync_catalog(cur) -> None:
    cur.execute("SELECT menu_code FROM iam_menu")
    existing = {row["menu_code"] for row in cur.fetchall()}
    for spec in missing_menu_specs(existing):
        cur.execute(
            "INSERT INTO iam_menu "
            "(menu_code, group_code, group_name, label, short_label, sort_no, placement, enabled, implemented) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, 1, 1)",
            (spec.menu_code, spec.group_code, spec.group_name, spec.label, spec.short_label, spec.sort_no, spec.placement),
        )
    codes = [spec.menu_code for spec in CATALOG]
    placeholders = ", ".join(["%s"] * len(codes))
    cur.execute(
        f"UPDATE iam_menu SET implemented = 1 WHERE menu_code IN ({placeholders})",
        codes,
    )
    cur.execute(
        f"UPDATE iam_menu SET implemented = 0 WHERE menu_code NOT IN ({placeholders})",
        codes,
    )


def _apply_grants_once(cur) -> None:
    cur.execute("SELECT seed_id FROM iam_seed WHERE seed_id = %s", (SEED_ID,))
    pairs = grants_to_apply(cur.fetchone() is not None)
    for role_code, menu_code in pairs:
        cur.execute(
            "INSERT IGNORE INTO iam_role_menu (role_code, menu_code) VALUES (%s, %s)",
            (role_code, menu_code),
        )
    if pairs:
        cur.execute("INSERT IGNORE INTO iam_seed (seed_id) VALUES (%s)", (SEED_ID,))


def _apply_page_split_once(cur) -> None:
    cur.execute("SELECT seed_id FROM iam_seed WHERE seed_id = %s", (SPLIT_SEED_ID,))
    already = cur.fetchone() is not None
    cur.execute("SELECT role_code FROM iam_role_menu WHERE menu_code = 'iam'")
    holders = {row["role_code"] for row in cur.fetchall()}
    for role_code, menu_code in split_grant_pairs(already, holders):
        cur.execute(
            "INSERT IGNORE INTO iam_role_menu (role_code, menu_code) VALUES (%s, %s)",
            (role_code, menu_code),
        )
    if already:
        return
    cur.execute(
        "UPDATE iam_menu SET sort_no = CASE menu_code "
        "WHEN 'iam-roles' THEN 50 WHEN 'iam-users' THEN 60 WHEN 'iam' THEN 70 ELSE sort_no END "
        "WHERE menu_code IN ('iam-roles', 'iam-users', 'iam')"
    )
    cur.execute("INSERT IGNORE INTO iam_seed (seed_id) VALUES (%s)", (SPLIT_SEED_ID,))


def _apply_lab_pages_once(cur) -> None:
    cur.execute("SELECT seed_id FROM iam_seed WHERE seed_id = %s", (LAB_PAGE_SEED_ID,))
    already = cur.fetchone() is not None
    cur.execute("SELECT role_code FROM iam_role_menu WHERE menu_code = 'research-equity'")
    holders = {row["role_code"] for row in cur.fetchall()}
    for role_code, menu_code in lab_grant_pairs(already, holders):
        cur.execute(
            "INSERT IGNORE INTO iam_role_menu (role_code, menu_code) VALUES (%s, %s)",
            (role_code, menu_code),
        )
    if already:
        return
    cur.execute("INSERT IGNORE INTO iam_seed (seed_id) VALUES (%s)", (LAB_PAGE_SEED_ID,))


def _apply_admin_tools_once(cur) -> None:
    cur.execute("SELECT seed_id FROM iam_seed WHERE seed_id = %s", (ADMIN_TOOL_SEED_ID,))
    already = cur.fetchone() is not None
    for role_code, menu_code in admin_tool_grant_pairs(already):
        cur.execute(
            "INSERT IGNORE INTO iam_role_menu (role_code, menu_code) VALUES (%s, %s)",
            (role_code, menu_code),
        )
    if already:
        return
    cur.execute("INSERT IGNORE INTO iam_seed (seed_id) VALUES (%s)", (ADMIN_TOOL_SEED_ID,))


def _ensure_builtin_users(cur) -> None:
    for username, env_name, display_name, role_code in BUILTIN_USERS:
        cur.execute("SELECT username FROM iam_user WHERE username = %s", (username,))
        if cur.fetchone():
            continue
        password = os.getenv(env_name, "").strip()
        if not password:
            continue
        salt, digest = hash_password(password)
        cur.execute(
            "INSERT INTO iam_user (username, display_name, password_hash, password_salt, enabled) "
            "VALUES (%s, %s, %s, %s, 1)",
            (username, display_name, digest, salt),
        )
        cur.execute(
            "INSERT INTO iam_user_role (username, role_code) VALUES (%s, %s)",
            (username, role_code),
        )


def _sort_menus(rows: list[dict]) -> list[dict]:
    order = {"desk": 1, "lab": 2, "admin": 3}
    return sorted(
        rows,
        key=lambda row: (order.get(row["group_code"], 99), int(row["sort_no"]), row["menu_code"]),
    )


def _public_menu(row: dict, *, with_flags: bool) -> dict:
    item = {
        "menu_code": row["menu_code"],
        "group_code": row["group_code"],
        "group_name": row["group_name"],
        "label": row["label"],
        "short_label": row["short_label"],
        "sort_no": int(row["sort_no"]),
        "placement": row["placement"],
    }
    if with_flags:
        item["enabled"] = bool(row["enabled"])
        item["implemented"] = bool(row["implemented"])
    return item


def session_view(username: str) -> dict:
    """当前账号已启用角色的菜单并集。停用或不存在则 401。"""
    _ensure_bootstrap()
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT enabled FROM iam_user WHERE username = %s",
                (username,),
            )
            user = cur.fetchone()
            if not user:
                raise IamError(401, "账号已停用或不存在")
            if not user["enabled"]:
                raise IamError(401, "账号已停用或不存在")
            cur.execute(
                "SELECT r.role_code, r.display_name "
                "FROM iam_user_role ur "
                "JOIN iam_role r ON r.role_code = ur.role_code AND r.enabled = 1 "
                "WHERE ur.username = %s ORDER BY r.role_code",
                (username,),
            )
            roles = list(cur.fetchall())
            cur.execute(
                "SELECT DISTINCT m.menu_code, m.group_code, m.group_name, m.label, "
                "m.short_label, m.sort_no, m.placement, m.enabled, m.implemented "
                "FROM iam_user u "
                "JOIN iam_user_role ur ON ur.username = u.username "
                "JOIN iam_role r ON r.role_code = ur.role_code AND r.enabled = 1 "
                "JOIN iam_role_menu rm ON rm.role_code = r.role_code "
                "JOIN iam_menu m ON m.menu_code = rm.menu_code "
                "WHERE u.username = %s AND u.enabled = 1",
                (username,),
            )
            menus = [
                _public_menu(row, with_flags=False)
                for row in _sort_menus(list(cur.fetchall()))
                if shown_in_nav(row)
            ]
    finally:
        conn.close()
    return {
        "role_label": "、".join(row["display_name"] for row in roles),
        "roles": [row["role_code"] for row in roles],
        "menus": menus,
    }


def authenticate(username: str, password: str) -> dict | None:
    _ensure_bootstrap()
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT username, password_hash, password_salt, enabled FROM iam_user WHERE username = %s",
                (username,),
            )
            user = cur.fetchone()
    finally:
        conn.close()
    if not user or not user["enabled"]:
        return None
    if not verify_password(password, user["password_salt"], user["password_hash"]):
        return None
    view = session_view(username)
    roles = view["roles"]
    primary = roles[0] if roles else "signed-in"
    token = issue_token(username, primary, roles=roles)
    return {
        "access_token": token,
        "token_type": "bearer",
        "role": roles[0] if roles else "",
        "roles": roles,
        "role_label": view["role_label"],
        "menus": view["menus"],
        "expires_in": 8 * 3600,
    }


def authorize(username: str, menu_codes: tuple[str, ...]) -> str:
    """返回 ok、missing、disabled、denied。"""
    if not menu_codes:
        return "ok"
    _ensure_bootstrap()
    placeholders = ", ".join(["%s"] * len(menu_codes))
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT enabled FROM iam_user WHERE username = %s",
                (username,),
            )
            user = cur.fetchone()
            if not user:
                return "missing"
            if not user["enabled"]:
                return "disabled"
            cur.execute(
                "SELECT 1 "
                "FROM iam_user_role ur "
                "JOIN iam_role r ON r.role_code = ur.role_code AND r.enabled = 1 "
                "JOIN iam_role_menu rm ON rm.role_code = r.role_code "
                "JOIN iam_menu m ON m.menu_code = rm.menu_code AND m.enabled = 1 AND m.implemented = 1 "
                f"WHERE ur.username = %s AND m.menu_code IN ({placeholders}) LIMIT 1",
                (username, *menu_codes),
            )
            return "ok" if cur.fetchone() else "denied"
    finally:
        conn.close()


def catalog() -> dict:
    _ensure_bootstrap()
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT role_code, display_name, enabled, protected FROM iam_role ORDER BY protected DESC, role_code"
            )
            roles = [
                {
                    "role_code": row["role_code"],
                    "display_name": row["display_name"],
                    "enabled": bool(row["enabled"]),
                    "protected": bool(row["protected"]),
                }
                for row in cur.fetchall()
            ]
            cur.execute(
                "SELECT menu_code, group_code, group_name, label, short_label, sort_no, placement, enabled, implemented "
                "FROM iam_menu"
            )
            menus = [_public_menu(row, with_flags=True) for row in _sort_menus(list(cur.fetchall()))]
            cur.execute(
                "SELECT username, display_name, enabled FROM iam_user ORDER BY username"
            )
            users = list(cur.fetchall())
            cur.execute("SELECT username, role_code FROM iam_user_role")
            by_user: dict[str, list[str]] = {}
            for row in cur.fetchall():
                by_user.setdefault(row["username"], []).append(row["role_code"])
            cur.execute("SELECT role_code, menu_code FROM iam_role_menu")
            grants: dict[str, list[str]] = {row["role_code"]: [] for row in roles}
            for row in cur.fetchall():
                grants.setdefault(row["role_code"], []).append(row["menu_code"])
    finally:
        conn.close()
    return {
        "roles": roles,
        "menus": menus,
        "users": [
            {
                "username": row["username"],
                "display_name": row["display_name"],
                "enabled": bool(row["enabled"]),
                "roles": sorted(by_user.get(row["username"], [])),
            }
            for row in users
        ],
        "grants": {code: sorted(set(items)) for code, items in grants.items()},
    }


def _validate_display(name: str) -> str:
    text = (name or "").strip()
    if not text or len(text) > 64 or any(ord(ch) < 32 for ch in text):
        raise IamError(400, "显示名需要 1 到 64 个字符")
    return text


def _validate_password(password: str) -> str:
    if not isinstance(password, str) or len(password) < 8 or len(password) > 128:
        raise IamError(400, "口令需要 8 到 128 个字符")
    if any(ch in password for ch in "\r\n\x00"):
        raise IamError(400, "口令含有不可用字符")
    return password


def _known_menus(cur) -> set[str]:
    cur.execute("SELECT menu_code FROM iam_menu")
    return {row["menu_code"] for row in cur.fetchall()}


def _known_roles(cur) -> set[str]:
    cur.execute("SELECT role_code FROM iam_role")
    return {row["role_code"] for row in cur.fetchall()}


def _holder_count(cur) -> int:
    cur.execute(
        "SELECT COUNT(DISTINCT u.username) AS n "
        "FROM iam_user u "
        "JOIN iam_user_role ur ON ur.username = u.username "
        "JOIN iam_role r ON r.role_code = ur.role_code AND r.enabled = 1 "
        "JOIN iam_role_menu rm ON rm.role_code = r.role_code AND rm.menu_code = 'iam' "
        "JOIN iam_menu m ON m.menu_code = 'iam' AND m.enabled = 1 AND m.implemented = 1 "
        "WHERE u.enabled = 1"
    )
    return int(cur.fetchone()["n"])


def _audit(actor: str, actor_role: str, resource: str, n_fields: int) -> None:
    from core.audit import write_audit

    write_audit(
        actor=actor[:64],
        role=(actor_role or "signed-in")[:64],
        action="policy_change",
        resource=resource[:255],
        result="allowed",
        data_classes=["INTERNAL"],
        n_fields=n_fields,
    )


def _mutate(actor: str, actor_role: str, resource: str, n_fields: int, edit) -> None:
    _ensure_bootstrap()
    conn = connect(autocommit=False)
    try:
        with conn.cursor() as cur:
            edit(cur)
            if _holder_count(cur) < 1:
                conn.rollback()
                raise IamError(400, "至少保留一名可以打开权限管理的启用账号")
        _audit(actor, actor_role, resource, n_fields)
        conn.commit()
    except IamError:
        conn.rollback()
        raise
    except Exception as exc:  # noqa: BLE001
        from core.audit import AuditUnavailable

        if isinstance(exc, AuditUnavailable):
            conn.rollback()
            raise
        conn.rollback()
        log.exception("权限变更失败")
        raise IamUnavailable("权限数据不可用") from exc
    finally:
        conn.close()


def create_role(actor: str, actor_role: str, role_code: str, display_name: str) -> None:
    code = (role_code or "").strip()
    if not _ROLE_RE.fullmatch(code):
        raise IamError(400, "角色代码请用小写字母开头，只含小写字母、数字和下划线")
    name = _validate_display(display_name)

    def edit(cur) -> None:
        if code in _known_roles(cur):
            raise IamError(400, "角色代码已存在")
        cur.execute(
            "INSERT INTO iam_role (role_code, display_name, enabled, protected) VALUES (%s, %s, 1, 0)",
            (code, name),
        )

    _mutate(actor, actor_role, f"iam:role:{code}", 1, edit)


def update_role(actor: str, actor_role: str, role_code: str, display_name: str | None, enabled: bool | None) -> None:
    def edit(cur) -> None:
        cur.execute(
            "SELECT role_code, protected FROM iam_role WHERE role_code = %s",
            (role_code,),
        )
        row = cur.fetchone()
        if not row:
            raise IamError(404, "角色不存在")
        if enabled is False and row["protected"]:
            raise IamError(400, "系统管理员角色不可停用")
        sets = []
        params: list = []
        if display_name is not None:
            sets.append("display_name = %s")
            params.append(_validate_display(display_name))
        if enabled is not None:
            sets.append("enabled = %s")
            params.append(1 if enabled else 0)
        if not sets:
            return
        params.append(role_code)
        cur.execute(f"UPDATE iam_role SET {', '.join(sets)} WHERE role_code = %s", params)

    _mutate(actor, actor_role, f"iam:role:{role_code}", 1, edit)


def replace_grants(actor: str, actor_role: str, role_code: str, menu_codes: list[str]) -> None:
    codes = list(dict.fromkeys(menu_codes))
    blocked = reject_admin_iam_removal(role_code, set(codes))
    if blocked:
        raise IamError(400, blocked)

    def edit(cur) -> None:
        cur.execute("SELECT role_code FROM iam_role WHERE role_code = %s", (role_code,))
        if not cur.fetchone():
            raise IamError(404, "角色不存在")
        known = _known_menus(cur)
        unknown = [code for code in codes if code not in known]
        if unknown:
            raise IamError(400, "含有未登记的子菜单")
        cur.execute("DELETE FROM iam_role_menu WHERE role_code = %s", (role_code,))
        for code in codes:
            cur.execute(
                "INSERT INTO iam_role_menu (role_code, menu_code) VALUES (%s, %s)",
                (role_code, code),
            )

    _mutate(actor, actor_role, f"iam:grant:{role_code}", len(codes), edit)


def create_user(actor: str, actor_role: str, username: str, display_name: str, password: str) -> None:
    name = (username or "").strip()
    if not _USER_RE.fullmatch(name):
        raise IamError(400, "账号请用字母开头，只含字母、数字、点、下划线和短横线")
    display = _validate_display(display_name)
    secret = _validate_password(password)

    def edit(cur) -> None:
        cur.execute("SELECT username FROM iam_user WHERE username = %s", (name,))
        if cur.fetchone():
            raise IamError(400, "账号已存在")
        salt, digest = hash_password(secret)
        cur.execute(
            "INSERT INTO iam_user (username, display_name, password_hash, password_salt, enabled) "
            "VALUES (%s, %s, %s, %s, 1)",
            (name, display, digest, salt),
        )

    _mutate(actor, actor_role, f"iam:user:{name}", 1, edit)


def update_user(
    actor: str,
    actor_role: str,
    username: str,
    display_name: str | None,
    enabled: bool | None,
    password: str | None,
) -> None:
    def edit(cur) -> None:
        cur.execute("SELECT username FROM iam_user WHERE username = %s", (username,))
        if not cur.fetchone():
            raise IamError(404, "账号不存在")
        sets = []
        params: list = []
        if display_name is not None:
            sets.append("display_name = %s")
            params.append(_validate_display(display_name))
        if enabled is not None:
            sets.append("enabled = %s")
            params.append(1 if enabled else 0)
        if password:
            secret = _validate_password(password)
            salt, digest = hash_password(secret)
            sets.append("password_hash = %s")
            params.append(digest)
            sets.append("password_salt = %s")
            params.append(salt)
        if not sets:
            return
        params.append(username)
        cur.execute(f"UPDATE iam_user SET {', '.join(sets)} WHERE username = %s", params)

    _mutate(actor, actor_role, f"iam:user:{username}", 1, edit)


def assign_roles(actor: str, actor_role: str, username: str, roles: list[str]) -> None:
    codes = list(dict.fromkeys(roles))

    def edit(cur) -> None:
        cur.execute("SELECT username FROM iam_user WHERE username = %s", (username,))
        if not cur.fetchone():
            raise IamError(404, "账号不存在")
        known = _known_roles(cur)
        if any(code not in known for code in codes):
            raise IamError(400, "含有不存在的角色")
        cur.execute("DELETE FROM iam_user_role WHERE username = %s", (username,))
        for code in codes:
            cur.execute(
                "INSERT INTO iam_user_role (username, role_code) VALUES (%s, %s)",
                (username, code),
            )

    _mutate(actor, actor_role, f"iam:assign:{username}", len(codes), edit)


def _reject(send, status: int, detail: str):
    body = json.dumps({"detail": detail}, ensure_ascii=False).encode()

    async def _send():
        await send({
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json; charset=utf-8"),
                (b"content-length", str(len(body)).encode()),
            ],
        })
        await send({"type": "http.response.body", "body": body})

    return _send()


class MenuGateMiddleware:
    """放在认证中间件内侧：先有令牌，再按子菜单码决定 403。"""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        codes = required_menus(scope.get("path") or "/")
        if not codes:
            await self.app(scope, receive, send)
            return
        username = str((scope.get("auth") or {}).get("sub") or "")
        if not username:
            await _reject(send, 401, "缺少认证令牌")
            return
        try:
            verdict = authorize(username, codes)
        except IamUnavailable:
            await _reject(send, 503, "权限数据不可用")
            return
        if verdict == "ok":
            await self.app(scope, receive, send)
            return
        if verdict in {"missing", "disabled"}:
            await _reject(send, 401, "账号已停用或不存在")
            return
        await _reject(send, 403, "没有该功能的权限")


def install_menu_gate(app) -> None:
    app.add_middleware(MenuGateMiddleware)
