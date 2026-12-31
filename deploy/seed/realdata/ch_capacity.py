"""ClickHouse 低内存约定（与 AGENTS.md §4、《Docker维护文档》容量基准对齐）。

进程硬顶 1500MB（容器 2048MB）；单查询建议 ≤250MB、单线程。
禁止对大表 ``ods.market_bar`` 做全表 / 大窗 ``FINAL`` 或把整表键拉进 JOIN 右表。
去重读优先 ``dwd.bar_daily``；键级聚合（GROUP BY/uniqExact on (symbol, trade_date)）
必须按月分片（``toYYYYMM`` 月界），小子集白名单在守卫测试里登记。
"""
from __future__ import annotations

# 单查询建议上限（字节）。不能替代进程硬顶，只能限制单语句。
MAX_MEMORY_USAGE = 250_000_000
MAX_THREADS = 1
QSET = f"SETTINGS max_memory_usage = {MAX_MEMORY_USAGE}, max_threads = {MAX_THREADS}"

# 热路径脚本：不应再出现「ods.market_bar … FINAL」全表形态，
# 大表键级聚合必须按月分片或落入守卫测试登记的小子集白名单。
HOT_PATH_FILES = (
    "deploy/seed/realdata/pipeline_task1.py",
    "deploy/seed/realdata/refresh_dwd.py",
    "deploy/seed/realdata/quality_probes.py",
    "deploy/seed/realdata/load_crossasset_bars.py",
    "deploy/seed/realdata/extract_model_data.py",
    "deploy/seed/backup/promote_backup.py",
    "deploy/seed/backup/rebuild_market_breadth.py",
    "deploy/seed/backup/import_sqlite_market_bar.py",
    "services/data-svc/service/app.py",
    "services/data-svc/service/demo_data.py",
    "packages/core/browser_catalog.py",
    "packages/core/base_catalog.py",
    "packages/core/bar_span.py",
    "packages/core/gyzq_provenance.py",
)

# 允许出现字面量 FINAL 的例外（注释、文档字符串、小表、带主键点查）。
# 守卫测试只禁 「FROM ods.market_bar FINAL」整段。
FORBIDDEN_MARKET_BAR_FINAL = "FROM ods.market_bar FINAL"
