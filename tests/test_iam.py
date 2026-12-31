"""子菜单授权。不连接真实 MySQL。"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages"))

from core.guard import issue_token, read_token  # noqa: E402
from core.iam import hash_password, required_menus, verify_password  # noqa: E402
from core.iam_catalog import (  # noqa: E402
    CATALOG,
    INITIAL_GRANTS,
    admin_tool_grant_pairs,
    grants_to_apply,
    initial_grant_pairs,
    missing_menu_specs,
    reject_admin_iam_removal,
    shown_in_nav,
    split_grant_pairs,
)


@pytest.fixture(autouse=True)
def _secret(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "unit-test-secret")


def test_password_hash_roundtrip():
    salt, digest = hash_password("analyst-secret")
    assert verify_password("analyst-secret", salt, digest)
    assert verify_password("other-secret", salt, digest) is False


def test_token_carries_role_list_and_keeps_old_tokens():
    token = issue_token("ada", "admin", roles=["admin", "analyst"])
    claims = read_token(token)
    assert claims["sub"] == "ada"
    assert claims["role"] == "admin"
    assert claims["roles"] == ["admin", "analyst"]
    legacy = issue_token("analyst", "analyst")
    assert read_token(legacy)["roles"] == ["analyst"]


def test_menu_gate_matches_pages_and_leaves_shared_reads_open():
    assert required_menus("/api/v1/ingestion/jobs") == ("ingest",)
    assert required_menus("/api/v1/demo/data/start") == ("prepare",)
    assert required_menus("/api/v1/demo/model") == ("prepare",)
    assert required_menus("/api/v1/ops/logs/abc/events") == ("run-logs",)
    assert required_menus("/api/v1/ops/clock") == ("ingest", "run-logs")
    assert required_menus("/api/v1/unstruct/items") == ("news",)
    assert required_menus("/api/v1/unstruct/items/report/1") == ("news",)
    assert required_menus("/api/v1/iam/catalog") == ("iam", "iam-roles", "iam-users")
    assert required_menus("/api/v1/iam/roles") == ("iam-roles",)
    assert required_menus("/api/v1/iam/roles/analyst") == ("iam-roles",)
    assert required_menus("/api/v1/iam/users") == ("iam-users",)
    assert required_menus("/api/v1/iam/users/ada") == ("iam-users",)
    assert required_menus("/api/v1/iam/grants/analyst") == ("iam",)
    assert required_menus("/api/v1/iam/assignments/ada") == ("iam",)
    assert required_menus("/api/v1/unstruct/evidence") is None
    assert required_menus("/api/v1/auth/menus") is None
    assert required_menus("/health") is None


def test_hidden_menu_stays_out_of_nav():
    rows = [
        {"menu_code": "dashboard", "enabled": 1, "implemented": 1, "placement": "side"},
        {"menu_code": "ingest", "enabled": 0, "implemented": 1, "placement": "side"},
        {"menu_code": "old", "enabled": 1, "implemented": 0, "placement": "side"},
    ]
    assert [row["menu_code"] for row in rows if shown_in_nav(row)] == ["dashboard"]


def test_admin_iam_grant_cannot_be_cleared():
    assert reject_admin_iam_removal("admin", {"dashboard"}) == "系统管理员的角色管理不可取消"
    assert reject_admin_iam_removal("admin", {"iam", "iam-roles", "dashboard"}) == "系统管理员的账号管理不可取消"
    assert reject_admin_iam_removal("admin", {"iam", "iam-users", "dashboard"}) == "系统管理员的角色管理不可取消"
    assert reject_admin_iam_removal("admin", {"iam", "iam-roles", "iam-users"}) is None
    assert reject_admin_iam_removal("analyst", {"dashboard"}) is None


def test_repeat_seed_writes_no_grants_and_new_code_is_not_seeded():
    assert grants_to_apply(True) == []
    pairs = set(initial_grant_pairs())
    assert ("admin", "iam") in pairs
    assert ("admin", "iam-roles") in pairs
    assert ("admin", "iam-users") in pairs
    assert ("analyst", "iam") not in pairs
    assert ("analyst", "iam-roles") not in pairs
    assert ("intern", "iam-users") not in pairs
    assert split_grant_pairs(True, {"admin"}) == []
    assert split_grant_pairs(False, {"admin"}) == [("admin", "iam-roles"), ("admin", "iam-users")]
    assert admin_tool_grant_pairs(True) == []
    assert admin_tool_grant_pairs(False) == [("admin", "llm-config"), ("admin", "demo-video")]
    assert ("admin", "llm-config") not in pairs
    assert ("analyst", "demo-video") not in pairs
    assert not any(code.startswith("research-") for _role, code in pairs if _role == "intern")
    assert missing_menu_specs({spec.menu_code for spec in CATALOG}) == []
    assert "future-menu" not in {code for _role, code in grants_to_apply(False)}


def test_sql_catalog_matches_code_and_does_not_regrant():
    sql = (Path(__file__).resolve().parents[1] / "deploy/mysql/init/16_iam.sql").read_text(encoding="utf-8")
    assert "INSERT INTO iam_role_menu" not in sql
    for spec in CATALOG:
        assert f"'{spec.menu_code}'" in sql
    assert set(INITIAL_GRANTS) == {"admin", "analyst", "intern"}
