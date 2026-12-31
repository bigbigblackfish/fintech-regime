"""子菜单目录与一次性初始授权。

新功能只在 CATALOG 追加一行，不要写进 INITIAL_GRANTS。
INITIAL_GRANTS 只在种子标记不存在时写入一次。
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class MenuSpec:
    menu_code: str
    group_code: str
    group_name: str
    label: str
    short_label: str
    sort_no: int
    placement: str


def _item(code: str, group: str, group_name: str, label: str, short: str, sort_no: int, placement: str = "side") -> MenuSpec:
    return MenuSpec(code, group, group_name, label, short, sort_no, placement)


CATALOG: tuple[MenuSpec, ...] = (
    # 2026-12-31 菜单优化：改名点明职责/数据源/时间维度，排序按
    # 「发现信号→验证证据→形成观点→跟踪决策」动线（docs/30 基线）
    # 同日名称对齐：热力页「状态历史与波动」；研究组菜单与页头同名
    # 同日再调（用户定序）：名称见下行；登录默认页 = 投研 sort 最小项（市场特征）。
    # 顺序：市场特征 → 市场概况 → 跨资产读数 → 状态热力图 → 新闻研报 →
    # 数据浏览器 → 国元数据（2026-12-31 赛程：盲测栈与任务三主看板对齐）
    # invest-plus 已并入 invest 页内视图切换，菜单 8→7
    _item("dashboard", "desk", "投研", "市场特征", "特征", 10),
    _item("lite", "desk", "投研", "市场概况", "概况", 20),
    _item("invest", "desk", "投研", "跨资产读数", "读数", 30),
    _item("heatmap", "desk", "投研", "状态热力图", "热力", 40),
    _item("news", "desk", "投研", "新闻研报", "资讯", 50),
    _item("browser", "desk", "投研", "数据浏览器", "浏览", 60),
    _item("gyzq-board", "desk", "投研", "国元数据", "国元", 70),
    _item("research-macro", "lab", "研究", "宏观研究", "宏观", 10),
    _item("research-fx", "lab", "研究", "汇率研究", "汇率", 20),
    _item("research-bond", "lab", "研究", "债券研究", "债券", 30),
    _item("research-commodity", "lab", "研究", "商品研究", "商品", 40),
    _item("research-equity", "lab", "研究", "股票研究", "股票", 50),
    _item("research-models", "lab", "研究", "模型库", "模型", 60),
    _item("research-cross", "lab", "研究", "交叉研究", "交叉", 70),
    _item("prepare", "admin", "系统管理", "演示准备", "准备", 10),
    _item("ingest", "admin", "系统管理", "数据接入", "接入", 20),
    _item("run-logs", "admin", "系统管理", "运行日志", "日志", 30),
    _item("api-docs", "admin", "系统管理", "接口文档", "文档", 40, "footer"),
    _item("iam-roles", "admin", "系统管理", "角色管理", "角色", 50),
    _item("iam-users", "admin", "系统管理", "账号管理", "账号", 60),
    _item("iam", "admin", "系统管理", "权限管理", "权限", 70),
    _item("llm-config", "admin", "系统管理", "LLM 配置", "模型", 80),
    _item("demo-video", "admin", "系统管理", "演示视频", "视频", 90),
)

_DESK = (
    "dashboard", "lite", "invest", "heatmap", "news", "browser", "gyzq-board",
)
_LAB = (
    "research-macro", "research-fx", "research-bond", "research-commodity", "research-equity",
)
_OPS = ("prepare", "ingest", "run-logs", "api-docs")
_ADMIN_PAGES = ("iam-roles", "iam-users", "iam")

# 一次性初始勾选，对应当前演示能打开的页面。之后只改 iam_role_menu。
INITIAL_GRANTS: dict[str, tuple[str, ...]] = {
    "admin": _DESK + _LAB + _OPS + _ADMIN_PAGES,
    "analyst": _DESK + _LAB + _OPS,
    "intern": _DESK,
}

SEED_ID = "initial_grants_20261031"
# 已有「权限管理」的角色补上角色管理、账号管理。只写一次，避免把后来取消的勾选加回去。
SPLIT_SEED_ID = "iam_pages_20261031"
SPLIT_PAGES = ("iam-roles", "iam-users")
LAB_PAGE_SEED_ID = "lab_models_20261101"
LAB_PAGES = ("research-models", "research-cross")
ADMIN_TOOL_SEED_ID = "admin_tools_20261120"
ADMIN_TOOL_PAGES = ("llm-config", "demo-video")
ADMIN_LOCKED_MENUS = (
    ("iam-roles", "系统管理员的角色管理不可取消"),
    ("iam-users", "系统管理员的账号管理不可取消"),
    ("iam", "系统管理员的权限管理不可取消"),
)

BUILTIN_ROLES = (
    ("admin", "系统管理员", 1),
    ("analyst", "分析师", 0),
    ("intern", "实习生", 0),
)

BUILTIN_USERS = (
    ("admin", "ADMIN_PASSWORD", "系统管理员", "admin"),
    ("analyst", "ANALYST_PASSWORD", "分析师", "analyst"),
    ("intern", "INTERN_PASSWORD", "实习生", "intern"),
)


def initial_grant_pairs() -> list[tuple[str, str]]:
    return [(role, code) for role, codes in INITIAL_GRANTS.items() for code in codes]


def grants_to_apply(seed_already: bool) -> list[tuple[str, str]]:
    """种子标记已在时不再写入授权，避免把管理员取消的勾选加回去。"""
    if seed_already:
        return []
    return initial_grant_pairs()


def missing_menu_specs(existing: set[str]) -> list[MenuSpec]:
    """目录里还没有的子菜单。调用方只插入目录行，不补授权。"""
    return [spec for spec in CATALOG if spec.menu_code not in existing]


def split_grant_pairs(seed_already: bool, roles_with_grants_page: set[str]) -> list[tuple[str, str]]:
    """已经能打开权限管理的角色，一次性补上角色管理和账号管理。"""
    if seed_already:
        return []
    return [(role, code) for role in sorted(roles_with_grants_page) for code in SPLIT_PAGES]


def lab_grant_pairs(seed_already: bool, roles_with_equity: set[str]) -> list[tuple[str, str]]:
    """已经能打开股票研究的角色，一次性补上模型库和交叉。实习生没有股票研究，不会写到。"""
    if seed_already:
        return []
    return [(role, code) for role in sorted(roles_with_equity) for code in LAB_PAGES]


def admin_tool_grant_pairs(seed_already: bool) -> list[tuple[str, str]]:
    """系统管理员一次性获得 LLM 配置和演示视频。分析师和实习生不写。"""
    if seed_already:
        return []
    return [("admin", code) for code in ADMIN_TOOL_PAGES]


def shown_in_nav(row: dict) -> bool:
    return bool(row.get("enabled")) and bool(row.get("implemented")) and row.get("placement") in {"side", "footer"}


def reject_admin_iam_removal(role_code: str, menu_codes: set[str]) -> str | None:
    if role_code != "admin":
        return None
    for code, message in ADMIN_LOCKED_MENUS:
        if code not in menu_codes:
            return message
    return None
