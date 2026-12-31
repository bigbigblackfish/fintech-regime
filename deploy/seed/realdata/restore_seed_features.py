"""恢复 dws.daily_features 中 000300.SH 的 v1.0.0-seed 占位行。

★ 为什么需要这一步：
  修 pmi_staleness_days 静默兜底 bug 时，逐分区 DROP PARTITION 重灌
  dws.daily_features，把 202310..202609 全清空了。这些分区里除了
  108,600 行真实特征，还有 70 行 seed_data.py 生成的 **指数占位特征**
  （symbol=000300.SH）。600519.SH / 000001.SZ 的 seed 行本来就该删
  （它们已有真实特征），但 000300.SH 是指数、真实特征里没有它，
  前端要靠这批行展示指数 —— 所以必须原样恢复。

★ 真实性声明：
  这 70 行是**合成数据**，恢复后 feature_version 仍为 v1.0.0-seed，
  不冒充真实特征。真实特征只有 real-feat-v1 的 150 只股票。
  seed_data.py 用固定 DEFAULT_SEED，重跑得到逐位相同的结果，
  这里复用的是它自己的 gen_bars/compute_features/macro_asof，
  不另外编数。
"""
from __future__ import annotations

import os
import sys
from datetime import date, datetime

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))   # 仓库根
SEED_PY = os.path.join(ROOT, "deploy", "seed", "seed_data.py")

# ★ 不能直接 `import seed_data`：它在**模块顶层**就会
#     ch = build_client("ods")
#     mysql = pymysql.connect(host=os.getenv("MYSQL_HOST","mysql"), ...)
#   也就是 import 的瞬间就去连两个数据库。本脚本只需要它的纯函数
#   （gen_bars / compute_features / macro_asof），一次连接都不想建立。
#   所以用 AST 把这两条顶层赋值语句摘掉，再 exec 其余源码——
#   函数体一字不改，保证数值与原生成器逐位一致。
import ast                                                          # noqa: E402
import types                                                       # noqa: E402

_DROP_TOPS = {"ch", "mysql"}          # 与数据库连接的顶层变量


def _load_seed_module():
    """摘掉 DB 连接语句后加载 seed_data 的纯函数。"""
    # seed_data 顶部有 sys.path.insert(0, "/app") 和
    # from core.ch_client import build_client —— import 必须成功，
    # 所以把 packages/ 放进 path，让 core 包能解析出来。
    sys.path.insert(0, os.path.join(ROOT, "packages"))
    # 本项目的 .venv-test 没装这两个驱动，import 时需要占位。
    # 占位对象一旦被调用会立刻报错：既然连接语句已被摘掉，
    # 真被调用就说明逻辑出错了，不能静默吞掉。
    for mod in ("pymysql", "clickhouse_connect"):
        try:
            __import__(mod)
        except ImportError:
            stub = types.ModuleType(mod)
            stub.connect = _boom(f"{mod}.connect")
            stub.get_client = _boom(f"{mod}.get_client")
            stub.from_url = _boom(f"{mod}.from_url")
            sys.modules[mod] = stub

    src = open(SEED_PY, encoding="utf-8").read()
    tree = ast.parse(src, filename=SEED_PY)
    tree.body = [n for n in tree.body
                 if not (isinstance(n, ast.Assign)
                         and {t.id for t in n.targets if isinstance(t, ast.Name)}
                         & _DROP_TOPS)]
    ns = {"__name__": "seed_data_pure", "__file__": SEED_PY}
    exec(compile(tree, SEED_PY, "exec"), ns)
    # exec 到的是 dict，取属性要用 S["fn"]；包一层 SimpleNamespace 才好用
    return types.SimpleNamespace(**ns)


def _boom(what):
    def _f(*_a, **_k):
        raise RuntimeError(f"restore_seed_features 不该触碰数据库，但 {what} 被调用了")
    return _f


S = _load_seed_module()

OUT = os.path.join(HERE, "stage", "ch_daily_features_seed.tsv")

# 与 dws.daily_features 的 DDL 列序一致；computed_at 有默认值故不写。
COLS = ["trade_date", "symbol", "ret_1d", "ret_5d", "vol_20d", "vol_60d",
        "mom_20d", "mom_60d", "ma_dev_20", "ma_dev_60", "vol_dispersion",
        "corr_to_mkt_60d", "downside_vol_20d", "max_drawdown_60d",
        "pmi_manufacturing", "cpi_yoy", "m2_yoy", "shibor_3m",
        "pmi_staleness_days", "cpi_staleness_days", "m2_staleness_days",
        "shibor_staleness_days", "feature_version", "available_at"]


def main() -> int:
    cal = S.trading_calendar(date(2026, 10, 5), S.TRADING_DAYS)
    bars = S.gen_bars(cal)
    feat = S.compute_features(bars)
    mac = S.macro_asof(cal, S.macro_block(cal))

    rows = []
    for sym, g in feat.groupby("symbol"):
        # 只恢复指数：股票的真实特征已由 real-feat-v1 提供
        if sym not in ("000300.SH",):
            continue
        g = g.merge(mac, on="trade_date", how="left")
        for _, r in g.iterrows():
            rows.append([
                S._d(r["trade_date"]), sym, S._f(r["ret_1d"]), S._f(r["ret_5d"]),
                S._f(r["vol_20d"]), S._f(r["vol_60d"]), S._f(r["mom_20d"]),
                S._f(r["mom_60d"]), S._f(r["ma_dev_20"]), S._f(r["ma_dev_60"]),
                0.0, 0.0, S._f(r["downside_vol_20d"]), S._f(r["max_drawdown_60d"]),
                S._f(r["pmi_manufacturing"]), S._f(r["cpi_yoy"]), S._f(r["m2_yoy"]),
                S._f(r["shibor_3m"]), int(r["pmi_staleness_days"]),
                int(r["cpi_staleness_days"]), int(r["m2_staleness_days"]),
                int(r["shibor_staleness_days"]), "v1.0.0-seed",
                # ★ seed_data._dt() 返回带 +08:00 的 aware datetime，
                #   那是给 clickhouse_connect 用的。走 TSV 文件时 ClickHouse
                #   的 DateTime64(3,'Asia/Shanghai') 不接受 "+08:00" 后缀，
                #   会报 "garbage after DateTime64"。列时区已经是
                #   Asia/Shanghai，直接输出本地墙钟时间即可，语义不变。
                pd.Timestamp(r["available_at"]).strftime("%Y-%m-%d %H:%M:%S"),
            ])

    if not rows:
        print("!! 没有生成任何 seed 行——中止，不要写入空批次")
        return 1

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\t".join(COLS) + "\n")
        for r in rows:
            f.write("\t".join(str(x) for x in r) + "\n")
    print(f"wrote {len(rows)} seed rows -> {OUT}")
    print(f"  {rows[0][0]} .. {rows[-1][0]}  feature_version=v1.0.0-seed（合成数据，非真实）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())