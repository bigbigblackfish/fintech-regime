"""守卫：热路径 CH 查询形态（Code 241 高发）。

1. 禁止「FROM ods.market_bar FINAL」全表形态。
2. 大表键级聚合必须按月分片（既定策略），或落入本文件显式登记的
   小子集 / 点查白名单——本文件就是查询形态审计表（原 docs/28 §5.7 的可执行替代）。
   2026-12-08 两起 Code 241 均死于全表键计数形态，故 2026-12-09 加此守卫。
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "deploy" / "seed" / "realdata"))

from ch_capacity import FORBIDDEN_MARKET_BAR_FINAL, HOT_PATH_FILES  # noqa: E402


def _code_body(rel: str) -> str:
    """读文件并去掉整行注释，只扫可执行形态（避免文档/注释误报）。"""
    text = (ROOT / rel).read_text(encoding="utf-8")
    code_lines = []
    for line in text.splitlines():
        stripped = line.lstrip()
        if stripped.startswith("#") or stripped.startswith("--"):
            continue
        code_lines.append(line)
    return "\n".join(code_lines)


def test_hot_paths_forbid_market_bar_final():
    offenders = [
        rel for rel in HOT_PATH_FILES
        if FORBIDDEN_MARKET_BAR_FINAL in _code_body(rel)
    ]
    assert not offenders, (
        "热路径仍含「FROM ods.market_bar FINAL」，易在 1.5GB 进程顶触发 Code 241："
        + ", ".join(offenders)
    )


def test_qset_constant():
    from ch_capacity import MAX_MEMORY_USAGE, MAX_THREADS, QSET

    assert MAX_MEMORY_USAGE == 250_000_000
    assert MAX_THREADS == 1
    assert "max_memory_usage" in QSET


# ── 无界键级聚合守卫 ──────────────────────────────────────────────
# 大表 = ods.market_bar（含 _next 暂存表；_backup 影子表除外，提升只走候选键）
BIG_TABLE_RE = re.compile(r"FROM (?:ods\.market_bar(?!_backup)|dwd\.bar_daily)")
# 键级聚合：两列都出现才算（GROUP BY symbol 只有小哈希，不在此列）
KEY_AGG_RE = re.compile(r"GROUP BY \(?(?:symbol, trade_date|trade_date, symbol)\)?", re.I)
# 与键级聚合同重量的全键 uniqExact（历史事故形态，直接禁）
FORBIDDEN_KEY_UNIQEXACT = (
    "uniqExact(symbol, trade_date)",
    "uniqExact(tuple(symbol, trade_date))",
    "uniqExact(trade_date, symbol)",
)
# 已审定的等价强约束：满足任一即视为有界。新小子集先在此登记并注明依据。
ALLOWED_BOUND_PATTERNS = (
    # 按月分片——既定策略（refresh_dwd / quality_probes.distinct_keys_monthly 基准形态）
    r"toYYYYMM\(trade_date\)",
    # 日期点查 / 显式日期窗
    r"trade_date\s*(?:=|>=|<=|>|<)",
    # 键集合约束（promote 的 LEFT ANTI JOIN 右表 / IN 子查询）
    r"\(symbol, trade_date\)\s+IN",
    # 观察池白名单（如 breadth top200）
    r"symbol\s+IN\s*\(",
    # promote 备源小子集（主表里只有缺口回填行带 BACKUP_* 来源）
    r"source IN \('BACKUP_TENCENT','BACKUP_SINA'\)",
    # 跨资产小子集（dwd 实测 ~5k 行）
    r"asset_type IN \('BOND','COMMODITY','FX'\)",
    # 指数小子集（dwd 实测 ~28k 行）
    r"asset_type\s*=\s*'INDEX'",
)


def test_hot_paths_key_aggregation_is_bounded():
    offenders: list[str] = []
    for rel in HOT_PATH_FILES:
        body = _code_body(rel)
        for literal in FORBIDDEN_KEY_UNIQEXACT:
            if literal in body:
                offenders.append(f"{rel}: 禁用键级 {literal}")
        for m in KEY_AGG_RE.finditer(body):
            seg = body.rfind("SELECT", 0, m.start())
            window = body[seg if seg >= 0 else max(0, m.start() - 800):m.end()]
            if not BIG_TABLE_RE.search(window):
                continue
            if any(re.search(p, window) for p in ALLOWED_BOUND_PATTERNS):
                continue
            offenders.append(f"{rel}: 无界大表键级聚合 → …{window[-140:]!r}")
    assert not offenders, (
        "大表键级聚合一律按月分片（toYYYYMM 月界），"
        "或落入 tests/test_ch_capacity_guard.py 登记的小子集/点查白名单：\n  "
        + "\n  ".join(offenders)
    )
