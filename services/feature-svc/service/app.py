"""feature-svc —— 特征查询、特征发现、状态判定。任务二/三服务层。"""
from __future__ import annotations

import json
import logging
import os
import re
import sys
import time
from datetime import date, datetime
from urllib.parse import unquote, urlparse

sys.path.insert(0, "/app")

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field
import pandas as pd  # noqa: E402

from core.ch_client import build_client  # noqa: E402
from core.cors import install_cors  # noqa: E402
from core.guard import install_guard  # noqa: E402
from core.iam import install_menu_gate  # noqa: E402
from core.local_cache import LocalCache  # noqa: E402
from core.point_in_time import (  # noqa: E402
    AsOfJoinSpec,
    LookAheadBiasError,
    asof_join,
    assert_no_leakage,
)
from core.udm import Regime, RegimeVerdict  # noqa: E402
from service.direction_agreement import direction_counts  # noqa: E402

app = FastAPI(title="feature-svc", version="0.1.0")
install_menu_gate(app)
install_guard(app)
install_cors(app)

_CATALOG_CACHE = LocalCache(maxsize=8, ttl_seconds=30)
_HMM_CACHE = LocalCache(maxsize=4, ttl_seconds=30)

CH = build_client("dws")   # 惰性连接 + 重试，避免启动竞态导致崩溃循环

# 特征注册表（生产存 MySQL feature_registry，此处为内存种子）
FEATURE_REGISTRY = [
    {"feature_name": "vol_20d", "display_name": "20日年化波动率",
     "category": "分布", "staleness_sensitive": False, "status": "active",
     "description": "日收益率 20 日滚动标准差 × √252"},
    {"feature_name": "mom_20d", "display_name": "20日动量",
     "category": "动量", "staleness_sensitive": False, "status": "active",
     "description": "收盘价 20 期变化率"},
    {"feature_name": "pmi_manufacturing", "display_name": "官方制造业PMI",
     "category": "宏观", "staleness_sensitive": True, "status": "active",
     "description": "★ as-of join 对齐，发布时滞约 15 天"},
    {"feature_name": "pmi_staleness_days", "display_name": "PMI陈旧度",
     "category": "宏观", "staleness_sensitive": True, "status": "active",
     "description": "★ 该特征距今多少天，模型显式感知"},
]


@app.get("/health")
def health() -> dict:
    """存活探针。★ 快速返回，不触碰数据库（惰性连接首连含退避重试，
    在此处同步调用会导致健康检查超时）。依赖检查见 /ready。"""
    return {"status": "ok", "service": "feature-svc",
            "registered_features": len(FEATURE_REGISTRY),
            "registry": "discover 接口读 MySQL feature_registry，失败时退回上述内置 4 条"}


@app.get("/ready")
def ready() -> dict:
    """就绪探针：检查 ClickHouse 连通性。"""
    try:
        CH.query("SELECT 1")
        return {"status": "ready"}
    except Exception as e:  # noqa: BLE001
        return {"status": "not_ready", "error": str(e)[:200]}


# 分类别名的规范形式用英文码——中文放查询串必须 URL 编码，
# 客户端极易踩 UnicodeEncodeError。中文仅作为兼容别名保留。
CATEGORY_ALIASES = {
    "distribution": "分布", "momentum": "动量", "correlation": "相关性",
    "risk": "风险", "macro": "宏观",
}


def _load_registry(include_deprecated: bool) -> tuple[list[dict], str]:
    """特征目录以 MySQL feature_registry 为准。库不可用时退回内置 4 条。"""
    try:
        import pymysql
        import pymysql.cursors
        url = os.environ["MYSQL_URL"]
        u = urlparse(url)
        conn = pymysql.connect(
            host=u.hostname or "mysql",
            port=u.port or 3306,
            user=unquote(u.username or "regime"),
            password=unquote(u.password or ""),
            database=(u.path or "/regime").lstrip("/") or "regime",
            charset="utf8mb4",
            connect_timeout=3,
        )
        try:
            sql = (
                "SELECT feature_name, feature_version, display_name, description, "
                "category, status, staleness_sensitive FROM feature_registry"
            )
            if not include_deprecated:
                sql += " WHERE status <> 'deprecated'"
            with conn.cursor(pymysql.cursors.DictCursor) as cur:
                cur.execute(sql)
                rows = list(cur.fetchall())
        finally:
            conn.close()
        if not rows:
            return list(FEATURE_REGISTRY), "memory"
        for row in rows:
            row["staleness_sensitive"] = bool(row.get("staleness_sensitive"))
        return rows, "mysql"
    except Exception as exc:  # noqa: BLE001
        print(f"[feature-svc] 读 feature_registry 失败，退回内置目录: {exc}")
        return list(FEATURE_REGISTRY), "memory"


def _redis():
    import redis
    return redis.Redis.from_url(
        os.getenv("REDIS_URL", "redis://redis:6379/0"),
        socket_connect_timeout=1,
        socket_timeout=1,
        decode_responses=True,
    )


@app.get("/api/v1/features")
def discover(q: str | None = None, category: str | None = None,
             include_deprecated: bool = False) -> dict:
    """特征发现。目录来自 MySQL，查询失败时 source 为 memory。"""
    cache_key = f"catalog:{int(include_deprecated)}"
    cached = _CATALOG_CACHE.get(cache_key)
    cache_hit = cached is not None
    if cached is None:
        loaded, source = _load_registry(include_deprecated)
        _CATALOG_CACHE.set(cache_key, (loaded, source))
    else:
        loaded, source = cached
    out = list(loaded)
    if q:
        out = [f for f in out if q in (f.get("feature_name") or "") or q in (f.get("display_name") or "")]
    if category:
        cat = CATEGORY_ALIASES.get(category, category)
        out = [f for f in out if f["category"] == cat]
    if not include_deprecated:
        out = [f for f in out if f["status"] != "deprecated"]
    return {
        "source": source,
        "cache": "local" if cache_hit else "origin",
        "count": len(out),
        "features": out,
    }


# ================================================================
# ★★★ 创新点一：时点正确性的运行时落地（此前是死代码）
#
#   point_in_time.py 之前从未被任何服务调用，且容器缺 numpy/pandas
#   导致连 import 都做不到。这里把它接到真实查询路径上：
#
#   1) /api/v1/point-in-time/{trade_date}
#      展示「某交易日到底能用到哪些特征、每条陈旧多久、
#      哪些因为尚未可得而被 as-of join 正确地排除掉」。
#   2) /api/v1/point-in-time/leakage-check
#      对全表跑独立泄露校验（assert_no_leakage），供 CI 与评审现场执行。
#
#   设计要点：这里刻意**不**直接把 as-of join 的结果当成可信输出，
#   而是同时返回「被排除的候选」和「陈旧度」，让时点正确性可被观察、可被质疑。
# ================================================================

# 宏观特征的可得时刻相对交易日最久；行情类几乎实时。
# 这里给一个保守上限：超出即视为数据缺失而不是硬凑一个值。
PIT_SPEC = AsOfJoinSpec(
    left_field="trade_date",
    right_field="available_at",
    max_lag_days=30,          # 超过 30 天的宏观值宁可判缺失
    publication_lag_days=15,  # 官方 PMI 月末发布，统计期到发布约 15 天
)

_MACRO_COLS = ("pmi_manufacturing", "cpi_yoy", "m2_yoy", "shibor_3m")


def _to_naive(s: pd.Series) -> pd.Series:
    """把**时间列**统一成无时区的 datetime64[ns]，非时间列原样返回。

    两处必须处理，否则 merge_asof 直接报错或算出错误的时刻：

    1. dtype：ClickHouse 的 DateTime64 带 'Asia/Shanghai' 时区，取回来是
       tz-aware；而 Date 类型的 trade_date 是 naive。pandas 要求两侧合并键
       dtype 完全一致，混着会报 "incompatible merge keys dtype"。

    2. 时钟：clickhouse-connect 返回的已经是**列时区的墙上时间**（本地 15:00
       就给 15:00），所以只能去掉时区标记，**不能再 tz_convert**。
       多转一次会凭空 +8 小时，让「收盘后可得」的语义整体偏移。

    非时间列必须原样返回：早期这里对所有列都跑 pd.to_datetime，
    结果 float 的宏观值 49.8 被当成时间戳变成 1970-01-01。

    另外要认 object dtype：ClickHouse 的 Date 列取回来是
    datetime.date 对象，装在 object 列里，光看 dtype 判断不出来，
    会漏过转换并导致 merge_asof 报 "Incompatible merge dtype"。
    所以这里再看一眼实际元素类型。
    """
    if (pd.api.types.is_datetime64_any_dtype(s)
            or isinstance(s.dtype, pd.DatetimeTZDtype)):
        if isinstance(s.dtype, pd.DatetimeTZDtype):
            return s.dt.tz_localize(None)   # 去掉标记但保留墙上时间
        return pd.to_datetime(s)
    if s.dtype == object:
        nn = s.dropna()
        if not nn.empty and isinstance(
                nn.iloc[0], (date, datetime, pd.Timestamp)):
            return pd.to_datetime(s)
    return s


def _load_pit_frames(symbol: str, trade_date: date) -> tuple[pd.DataFrame, pd.DataFrame]:
    """取 as-of join 两侧的 DataFrame。

    左表：交易日事件时点（可由当日收盘价事后观察，不构成前视）
    右表：特征及其**真实可得时刻** available_at
    """
    left = pd.DataFrame(CH.query(
        "SELECT trade_date FROM ods.market_bar "
        "WHERE symbol = %(s)s AND trade_date = %(d)s LIMIT 1",
        parameters={"s": symbol, "d": trade_date},
    ).result_rows, columns=["trade_date"])
    for c in left.columns:
        left[c] = _to_naive(left[c])

    sel = ", ".join(_MACRO_COLS)
    # 右侧的 trade_date 是**统计期结束日**，与左侧的交易日不是一回事。
    # 若同名，merge_asof 会把重名列加 _x/_y 后缀，
    # 结果 point_in_time 内部的 merged[spec.left_field] 取不到而抛 KeyError。
    # 这里直接改名消歧义，语义也更准确。
    right = pd.DataFrame(CH.query(
        f"SELECT trade_date AS period_end, {sel}, available_at "
        "FROM dws.daily_features "
        "WHERE symbol = %(s)s AND trade_date <= %(d)s "
        "ORDER BY trade_date",
        parameters={"s": symbol, "d": trade_date},
    ).result_rows, columns=["period_end", *_MACRO_COLS, "available_at"])
    for c in right.columns:
        right[c] = _to_naive(right[c])
    return left, right


@app.get("/api/v1/point-in-time/leakage-check")
def leakage_check(symbol: str = Query("600519.SH")) -> dict:
    """对某标的的全量特征行跑独立泄露校验。

    与 asof_join 内部守卫互为双保险：即使有人绕过 as-of join
    直接查库写模型，这条仍能拦住。
    """
    df = pd.DataFrame(CH.query(
        "SELECT trade_date, available_at FROM dws.daily_features "
        "WHERE symbol = %(s)s ORDER BY trade_date",
        parameters={"s": symbol},
    ).result_rows, columns=["trade_date", "available_at"])
    if df.empty:
        return {"status": "NO_DATA", "symbol": symbol,
                "message": "该标的无特征数据，无法执行泄露校验"}
    for c in df.columns:
        df[c] = _to_naive(df[c])

    # ★ 校验边界：交易日的决策点是**收盘后**，不是当天 00:00。
    #   trade_date 是 Date 类型，直接拿来和 available_at 比较会被归一到午夜，
    #   于是「当日 15:00 收盘可得」这种完全正常的情况会被误报成前视偏差
    #   （实测 13 行全是这类误报）。真正的泄露是「跨日」——
    #   用了次日才发布的数据。所以这里把事件时点定在当日收盘之后，
    #   边界清晰且能挡住真正的未来数据。
    #
    #   这一点必须显式说明，否则「13 行泄露」这种误报会让人误以为
    #   数据管线真的坏了——宁可把语义写清楚，也不要留一个会骗人的校验。
    decision_ts = df["trade_date"] + pd.Timedelta(hours=23, minutes=59, seconds=59)
    df["decision_ts"] = decision_ts

    same_day = (df["available_at"].notna()
                & (df["available_at"].dt.normalize() == df["trade_date"]))
    try:
        assert_no_leakage(df, "decision_ts", "available_at")
    except LookAheadBiasError as e:
        raise HTTPException(status_code=500, detail={
            "level": "前视偏差",
            "message": str(e),
            "same_day_rows": int(same_day.sum()),
            "notice": "判定标准：available_at 所在日期必须不晚于交易日"
                      "（交易日的决策点在收盘后）",
        })
    return {"status": "PASS", "symbol": symbol, "rows_checked": len(df),
            "same_day_available_rows": int(same_day.sum()),
            "rule": "available_at 的日历日期必须 ≤ trade_date",
            "message": "未发现前视偏差：所有特征可得时刻均不晚于其交易日"}


@app.get("/api/v1/point-in-time/{trade_date}")
def point_in_time(trade_date: str, symbol: str = Query("600519.SH")) -> dict:
    """展示指定交易日的时点对齐结果（可观察、可质疑）。

    返回三部分：
      · used        —— as-of join 真正用到的特征及其陈旧度
      · rejected    —— 因 available_at 晚于交易日而被**正确排除**的候选
      · proof       —— 独立再跑一次泄露校验，证明 used 里没有前视
    """
    try:
        d = date.fromisoformat(trade_date)
    except ValueError:
        raise HTTPException(400, "日期格式须为 YYYY-MM-DD")

    left, right = _load_pit_frames(symbol, d)
    if left.empty:
        return {"status": "NO_MARKET_DATA", "symbol": symbol, "trade_date": trade_date,
                "message": "该交易日无行情记录，无法定义事件时点"}

    try:
        merged = asof_join(left, right, PIT_SPEC)
    except LookAheadBiasError as e:
        # ★ 合规红线：宁可让流程中断，也不产出带泄露的特征
        raise HTTPException(status_code=500, detail={
            "level": "前视偏差已阻断",
            "message": str(e),
            "notice": "系统拒绝在存在前视偏差的情况下返回特征——合规不允许带病运行",
        })

    row = merged.iloc[0]
    used = {}
    for c in _MACRO_COLS:
        val = row.get(c)
        if pd.isna(val):
            continue
        staleness = row.get("available_at_staleness_days")
        used[c] = {
            "value": float(val),
            "available_at": (None if pd.isna(row.get("available_at"))
                             else row["available_at"].isoformat()),
            # -1 表示 as-of join 没匹配到任何在窗口内的可得值
            "staleness_days": (None if pd.isna(staleness) else int(staleness)),
        }

    # 被排除的候选：统计期已过、但真实发布时刻还没到
    rejected = []
    for _, r in right.iterrows():
        if r["available_at"] > left["trade_date"].iloc[0]:
            # ★ 列名是 period_end 而不是 trade_date：_load_pit_frames 里把
            #   右表的 trade_date 改名成了 period_end，以免与左表交易日同名
            #   导致 merge_asof 加 _x/_y 后缀。改名后这里若仍按旧名取，
            #   会抛 KeyError: 'trade_date'，整个接口 500，
            #   而这恰恰是「可观察、可质疑」的核心接口。
            rejected.append({
                "statistic_period_end": r["period_end"].date().isoformat(),
                "available_at": r["available_at"].isoformat(),
                "days_after_trade_date": int(
                    (r["available_at"] - left["trade_date"].iloc[0]).days),
                "reason": "统计期已结束但真实发布时刻晚于该交易日，"
                          "若使用即为前视偏差",
            })

    # 与 leakage_check 同一判定口径：事件时点取交易日收盘后，
    # 否则 as-of join 正常命中的「当日收盘可得」会被误报成前视。
    _proof = merged.copy()
    _proof["decision_ts"] = (_proof["trade_date"]
                             + pd.Timedelta(hours=23, minutes=59, seconds=59))
    try:
        assert_no_leakage(_proof, "decision_ts", "available_at")
        proof = {"no_lookahead": True,
                 "checked_rows": int(merged["available_at"].notna().sum()),
                 "rule": "available_at 的日历日期必须 ≤ trade_date"}
    except LookAheadBiasError as e:  # 理论上不可达（backward 方向已阻断）
        proof = {"no_lookahead": False, "error": str(e)}

    return {
        "status": "OK",
        "symbol": symbol,
        "trade_date": trade_date,
        "spec": {"max_lag_days": PIT_SPEC.max_lag_days,
                 "publication_lag_days": PIT_SPEC.publication_lag_days,
                 "direction": "backward"},
        "used": used,
        "rejected_as_lookahead": rejected,
        "proof": proof,
    }


# ★ 路由顺序很要紧：Starlette 按**注册顺序**匹配，静态段必须排在同层级的
#   动态段之前。否则 GET /api/v1/regime/history 会被 {trade_date} 抢先匹配，
#   把 "history" 当日期解析 → 400，这个接口永远不会被执行（死代码）。
@app.get("/api/v1/regime/history")
def regime_history(frm: str, to: str, limit: int = 200) -> list[dict]:
    """历史状态序列，前端画状态热力图用。"""
    try:
        f, t = date.fromisoformat(frm), date.fromisoformat(to)
    except ValueError:
        raise HTTPException(400, "日期格式须为 YYYY-MM-DD")
    if f > t:
        raise HTTPException(400, "起始日期不能晚于结束日期")
    rows = CH.query(
        "SELECT trade_date, regime, confidence, changepoint_confirmed "
        "FROM ads.regime_verdict WHERE trade_date BETWEEN %(f)s AND %(t)s "
        f"ORDER BY trade_date LIMIT {min(max(int(limit), 1), 10000)}",
        parameters={"f": f, "t": t},
    ).result_rows
    return [dict(zip(("trade_date", "regime", "confidence",
                      "changepoint_confirmed"), r)) for r in rows]


# ads.regime_verdict.regime 的两套写法与 core/udm.py 的 Regime 枚举：
#   core/udm.py 定义的是中文枚举值（牛市/熊市/震荡/压力），
#   而 deploy/seed/seed_data.py 往库里写的是英文码（BULL/BEAR/RANGE/STRESS）。
#   直接 Regime(rg) 会对库里的 "BULL" 抛 ValueError，接口直接 500。
#   在 API 边界做归一化：两种写法都接受，未知值不猜、不兜底成某个状态，
#   而是明确报错——凭空补一个状态标签比报错更危险。
_REGIME_ALIASES = {
    "BULL": "牛市", "BEAR": "熊市", "RANGE": "震荡", "STRESS": "压力",
    "牛市": "牛市", "熊市": "熊市", "震荡": "震荡", "压力": "压力",
}


def _to_regime(raw) -> Regime:
    if isinstance(raw, Regime):
        return raw
    key = str(raw).strip()
    try:
        return Regime(key)                     # 已是枚举值
    except ValueError:
        pass
    alias = _REGIME_ALIASES.get(key) or _REGIME_ALIASES.get(key.upper())
    if alias:
        return Regime(alias)
    raise HTTPException(500, detail={
        "level": "状态标签无法识别",
        "message": f"ads.regime_verdict.regime = {raw!r}，既不是 Regime 枚举值，"
                   f"也不在已知别名表 {sorted(set(_REGIME_ALIASES))} 中。",
        "notice": "系统不会把未知标签猜成某个市场状态——请先核对数据契约。",
    })


def _parse_attributions(raw) -> list[dict]:
    """ads.regime_verdict.attributions 在库里是 **JSON 文本**，不是结构体。

    旧写法 `attributions=[attrs] if attrs else []` 把整段 JSON 字符串
    当成一个元素塞进列表，pydantic 校验 attributions.0 时报
    "Input should be a valid dictionary"，接口 500。
    这里做真正的解析；解析不出来就报错，不吞。
    """
    if raw is None or raw == "":
        return []
    if isinstance(raw, list):
        return [x for x in raw if isinstance(x, dict)]
    try:
        parsed = json.loads(raw) if isinstance(raw, (str, bytes)) else raw
    except (TypeError, ValueError) as e:
        raise HTTPException(500, detail={
            "level": "证据链字段解析失败",
            "message": f"attributions 不是合法 JSON：{e}",
            "notice": "归因链是状态判定的可解释性依据，解析不了就不能出结论。",
        })
    if isinstance(parsed, dict):
        return [parsed]
    if isinstance(parsed, list):
        return [x for x in parsed if isinstance(x, dict)]
    raise HTTPException(500, detail={
        "level": "证据链字段类型异常",
        "message": f"attributions 解析后是 {type(parsed).__name__}，期望 dict 或 list[dict]",
    })


@app.get("/api/v1/regime/{trade_date}")
def regime_verdict(trade_date: str) -> dict:
    """状态判定 + 完整证据链（创新点二）。"""
    try:
        d = date.fromisoformat(trade_date)
    except ValueError:
        raise HTTPException(400, "日期格式须为 YYYY-MM-DD")

    rows = CH.query(
        "SELECT trade_date, regime, confidence, margin_to_next, stability_days, "
        "changepoint_confirmed, attributions, model_version, data_asof, "
        "compute_latency_ms FROM ads.regime_verdict WHERE trade_date = %(d)s LIMIT 1",
        parameters={"d": d},
    ).result_rows

    if not rows:
        # 尚无判定记录时返回明确的空状态，而不是伪造一个结论
        return {
            "status": "NO_VERDICT", "trade_date": trade_date,
            "message": "该交易日暂无状态判定记录",
            "notice": "系统不会在无数据时给出状态标签——承认不知道优于给出错误答案",
        }

    (td, rg, conf, margin, stab, cp, attrs, mv, asof, lat) = rows[0]
    v = RegimeVerdict(
        trade_date=td, regime=_to_regime(rg), confidence=conf,
        margin_to_next=margin, stability_days=stab,
        changepoint_confirmed=bool(cp), attributions=_parse_attributions(attrs),
        model_version=mv, data_asof=asof, compute_latency_ms=lat,
    )
    return {"status": "OK", "verdict": v.model_dump(),
            "evidence_chain": v.evidence_chain}


# =====================================================================
# 模型层 API —— 三个统计模型的真实结果，供 WEB 展现
#
# 诚信约束（务必保留）：
#   · `ads.regime_verdict` 是**规则基线** regime-rule-v1；
#     `ads.regime_hmm` 才是**统计模型**结果。两者分表存放、分接口暴露，
#     绝不合并，也不在响应里互相冒充。
#   · 每个模型版本都返回 model_version，前端必须显示它。
#   · 样本外指标（oos_is_ratio 等）原样透传，不做美化。
# =====================================================================

_HMM_DEFAULT = "hmm-gauss-diag-v2"   # EMA-3，状态持续性合理的那套


def _parse_window(frm: str, to: str) -> tuple:
    try:
        f, t = date.fromisoformat(frm), date.fromisoformat(to)
    except ValueError:
        raise HTTPException(400, "日期格式须为 YYYY-MM-DD")
    if f > t:
        raise HTTPException(400, "起始日期不能晚于结束日期")
    return f, t


@app.get("/api/v1/model/regimes")
def model_regimes(frm: str, to: str,
                  model_version: str = _HMM_DEFAULT,
                  limit: int = 2000) -> dict:
    """HMM 逐日状态序列（前端画状态带用）。"""
    f, t = _parse_window(frm, to)
    rows = CH.query(
        "SELECT trade_date, hmm_state, regime_label, posterior, wf_state, wf_posterior, "
        "bench_ret FROM ads.regime_hmm FINAL "
        "WHERE model_version = %(mv)s AND trade_date BETWEEN %(f)s AND %(t)s "
        f"ORDER BY trade_date LIMIT {min(max(int(limit), 1), 5000)}",
        parameters={"mv": model_version, "f": f, "t": t},
    ).result_rows
    if not rows:
        return {"status": "NO_DATA", "model_version": model_version,
                "message": f"{frm}~{to} 区间内无该模型版本的结果",
                "notice": "不返回占位状态。"}
    cols = ("trade_date", "hmm_state", "regime_label", "posterior",
            "wf_state", "wf_posterior", "bench_ret")
    series = [dict(zip(cols, r)) for r in rows]
    return {
        "status": "OK", "model_version": model_version, "kind": "statistical_model",
        "count": len(series), "series": series,
        "notice": "wf_state 为 walk-forward 样本外状态（真实预测）；hmm_state 为全样本解码（事后拟合）。",
    }


@app.get("/api/v1/model/regime/latest")
def model_regime_latest(model_version: str = _HMM_DEFAULT) -> dict:
    """最新交易日的 HMM 状态。短时结果放进程内缓存，键带模型版本。"""
    cache_key = f"hmm-latest:{model_version}"
    cached = _HMM_CACHE.get(cache_key)
    if cached is not None:
        body = dict(cached)
        body["cache"] = "local"
        return body
    rows = CH.query(
        "SELECT trade_date, hmm_state, regime_label, posterior, wf_state, wf_posterior "
        "FROM ads.regime_hmm FINAL WHERE model_version = %(mv)s "
        "ORDER BY trade_date DESC LIMIT 1",
        parameters={"mv": model_version},
    ).result_rows
    if not rows:
        body = {"status": "NO_DATA", "model_version": model_version,
                "message": "该模型版本暂无结果", "notice": "不返回占位状态。"}
        _HMM_CACHE.set(cache_key, body)
        return {**body, "cache": "origin"}
    d, st, lab, post, wf, wfpost = rows[0]
    body = {"status": "OK", "model_version": model_version, "kind": "statistical_model",
            "trade_date": d, "hmm_state": st, "regime_label": lab,
            "posterior": post, "wf_state": wf, "wf_posterior": wfpost}
    _HMM_CACHE.set(cache_key, body)
    return {**body, "cache": "origin"}


@app.get("/api/v1/model/compare")
def model_compare(frm: str, to: str) -> dict:
    """规则基线 vs HMM —— 逐日并列，两者绝不混称。"""
    f, t = _parse_window(frm, to)
    rows = CH.query(
        "WITH base AS (SELECT trade_date, regime AS baseline_regime, model_version AS baseline_mv "
        "  FROM ads.regime_verdict FINAL WHERE trade_date BETWEEN %(f)s AND %(t)s), "
        "h AS (SELECT trade_date, regime_label AS hmm_label, hmm_state "
        "  FROM ads.regime_hmm FINAL WHERE model_version = %(mv)s "
        "  AND trade_date BETWEEN %(f)s AND %(t)s) "
        "SELECT b.trade_date, b.baseline_regime, b.baseline_mv, h.hmm_label, h.hmm_state "
        "FROM base b LEFT JOIN h USING (trade_date) ORDER BY b.trade_date",
        parameters={"f": f, "t": t, "mv": _HMM_DEFAULT},
    ).result_rows
    # 基线是英文码（BULL/BEAR/...），HMM 是中文标签（牛市-低波动/...），
    # 必须先归一化再比较，否则 agreement 恒为 0（曾真实发生）。
    # 分子只数牛/熊日里的同向。把震荡同向也算进分子时，比率会大于 1
    # （2026-08-03～2026-11-03 曾是 25/14 = 1.7857）。
    both = [(str(_to_regime(r[1]).value), r[3]) for r in rows if r[1] and r[3]]
    agree, n_bull_bear = direction_counts(both)
    days = {r[0] for r in rows}
    return {
        "status": "OK", "frm": frm, "to": to,
        "baseline": {"model_version": rows[0][2] if rows else None,
                     "kind": "rule_based_baseline",
                     "notice": "阈值规则，不含概率推断与状态转移结构"},
        "hmm": {"model_version": _HMM_DEFAULT, "kind": "statistical_model"},
        "n_common_days": len(both),
        "n_bull_bear_days": n_bull_bear,
        "n_days_in_window": len(days),
        "direction_agreement_rate": round(agree / n_bull_bear, 4) if n_bull_bear else None,
        "series": [{"trade_date": r[0], "baseline_regime": r[1],
                    "baseline_model_version": r[2], "hmm_label": r[3], "hmm_state": r[4]}
                   for r in rows],
        "notice": ("一致率 = 「基线为牛/熊 且 HMM 同方向」的天数 ÷ 基线为牛/熊的天数。"
                   "这是方向粗配对，不是分类准确率：两者标签体系不同"
                   "（基线 4 类，HMM 6 类且带波动维度），HMM 的「牛市-高波动」与"
                   "「牛市-低波动」在基线里都只对应 BULL。"),
    }


@app.get("/api/v1/model/changepoints")
def model_changepoints(series: str = "vol_20d") -> dict:
    """PELT 变点分段。"""
    if series not in ("vol_20d", "mkt_ret_1d"):
        raise HTTPException(400, "series 仅支持 vol_20d 或 mkt_ret_1d")
    rows = CH.query(
        "SELECT model_version, segment_id, start_date, end_date, n_days, seg_mean, "
        "seg_ann_vol, is_changepoint_start, penalty "
        "FROM ads.changepoint_segment FINAL WHERE series = %(s)s "
        "ORDER BY model_version, segment_id",
        parameters={"s": series},
    ).result_rows
    cols = ("model_version", "segment_id", "start_date", "end_date", "n_days",
            "seg_mean", "seg_ann_vol", "is_changepoint_start", "penalty")
    return {"status": "OK", "series": series,
            "segments": [dict(zip(cols, r)) for r in rows],
            "notice": "变点数由 penalty 控制，无 BIC 唯一解；penalty 敏感性见 /api/v1/model/metrics。"}


@app.get("/api/v1/model/factor-scores")
def model_factor_scores(trade_date: str, limit: int = 200) -> dict:
    """指定交易日全部个股的横截面综合分。"""
    try:
        d = date.fromisoformat(trade_date)
    except ValueError:
        raise HTTPException(400, "日期格式须为 YYYY-MM-DD")
    rows = CH.query(
        "SELECT symbol, score, n_valid_factors, z_mom_20d, z_mom_60d, z_low_vol, "
        "z_reversal_5d, z_ma_dev_20, z_drawdown, z_low_corr "
        "FROM dws.stock_factor_score FINAL "
        "WHERE trade_date = %(d)s ORDER BY score DESC LIMIT %(n)s",
        parameters={"d": d, "n": min(max(int(limit), 1), 150)},
    ).result_rows
    if not rows:
        return {"status": "NO_DATA", "trade_date": trade_date,
                "message": "该交易日无因子打分", "notice": "不返回占位分数。"}
    cols = ("symbol", "score", "n_valid_factors", "z_mom_20d", "z_mom_60d", "z_low_vol",
            "z_reversal_5d", "z_ma_dev_20", "z_drawdown", "z_low_corr")
    return {"status": "OK", "model_version": "xs-factor-v1", "trade_date": trade_date,
            "method": "equal_weight", "count": len(rows),
            "scores": [dict(zip(cols, r)) for r in rows]}


@app.get("/api/v1/model/metrics")
def model_metrics(group: str | None = None) -> dict:
    """模型实算指标。原样透传，不做美化。"""
    sql = ("SELECT model_version, metric_group, metric_name, metric_value, metric_num "
           "FROM ads.model_metric FINAL ")
    params = {}
    if group:
        sql += "WHERE metric_group = %(g)s "
        params["g"] = group
    sql += "ORDER BY model_version, metric_group, metric_name"
    rows = CH.query(sql, parameters=params).result_rows
    cols = ("model_version", "metric_group", "metric_name", "metric_value", "metric_num")
    out: dict = {}
    for mv, grp, name, val, num in rows:
        out.setdefault(mv, {}).setdefault(grp, {})[name] = (
            {"value": val, "num": num} if num is None else num)
    return {
        "status": "OK", "models": out,
        "honesty_note": (
            "oos_is_ratio > 1.15 表示样本外对数似然显著劣于样本内。"
            "本项目 HMM 实测 OOS/IS 在 1.60~2.10 之间。"
            "使用对象是投资分析人员与研究人员，状态和方向可以给出，须同时给出该比值、后验概率和标签依据。"),
    }


_SYMBOL = re.compile(r"^[0-9A-Za-z.:]{1,40}$")


@app.get("/api/v1/features/hot")
def hot_features(symbol: str) -> dict:
    """最新一条日频特征。命中 Redis 时直接返回，未命中则查 ClickHouse 再写入缓存。"""
    if not _SYMBOL.match(symbol):
        raise HTTPException(400, "symbol 不合法")
    version = "real-feat-v1"
    key = f"feat:hot:{symbol}:{version}"
    started = time.perf_counter()
    try:
        cached = _redis().get(key)
    except Exception as exc:  # noqa: BLE001
        cached = None
        print(f"[feature-svc] Redis 读取失败，改查 ClickHouse: {exc}")
    if cached:
        body = json.loads(cached)
        body["cache"] = "redis"
        body["latency_ms"] = round((time.perf_counter() - started) * 1000, 3)
        return body
    rows = CH.query(
        "SELECT trade_date, ret_1d, vol_20d, mom_20d, mom_60d, ma_dev_20, "
        "corr_to_mkt_60d, downside_vol_20d, pmi_staleness_days, feature_version "
        "FROM dws.daily_features FINAL "
        "WHERE symbol = %(s)s AND feature_version = %(ver)s "
        "ORDER BY trade_date DESC LIMIT 1",
        parameters={"s": symbol, "ver": version},
    ).result_rows
    if not rows:
        return {"status": "NO_DATA", "symbol": symbol, "cache": "miss",
                "message": "该标的没有 real-feat-v1 特征行"}
    cols = ("trade_date", "ret_1d", "vol_20d", "mom_20d", "mom_60d", "ma_dev_20",
            "corr_to_mkt_60d", "downside_vol_20d", "pmi_staleness_days", "feature_version")
    body = {"status": "OK", "symbol": symbol, "feature": dict(zip(cols, rows[0]))}
    body["feature"]["trade_date"] = str(body["feature"]["trade_date"])
    try:
        _redis().set(key, json.dumps(body, default=str), ex=60)
    except Exception as exc:  # noqa: BLE001
        print(f"[feature-svc] Redis 写入失败: {exc}")
    body["cache"] = "clickhouse"
    body["latency_ms"] = round((time.perf_counter() - started) * 1000, 3)
    return body


@app.get("/api/v1/model/pca")
def model_pca(frm: str | None = None, to: str | None = None,
              model_version: str = "pca-market-v1", limit: int = 500) -> dict:
    """训练窗拟合的 PCA 得分。表还没有数据时返回 NO_DATA。"""
    sql = (
        "SELECT trade_date, pc1, pc2, n_components, explained_variance, "
        "n_features_selected, selected_features, is_train "
        "FROM ads.pca_daily FINAL WHERE model_version = %(mv)s "
    )
    params: dict = {"mv": model_version}
    if frm and to:
        f, t = _parse_window(frm, to)
        sql += "AND trade_date BETWEEN %(f)s AND %(t)s "
        params["f"] = f
        params["t"] = t
    sql += f"ORDER BY trade_date DESC LIMIT {min(max(int(limit), 1), 5000)}"
    try:
        rows = CH.query(sql, parameters=params).result_rows
    except Exception as exc:  # noqa: BLE001
        return {"status": "NO_DATA", "message": str(exc)[:200]}
    if not rows:
        return {"status": "NO_DATA", "model_version": model_version,
                "message": "尚未写入 PCA 结果"}
    cols = ("trade_date", "pc1", "pc2", "n_components", "explained_variance",
            "n_features_selected", "selected_features", "is_train")
    return {"status": "OK", "model_version": model_version, "kind": "pca",
            "count": len(rows), "series": [dict(zip(cols, r)) for r in rows]}


@app.get("/api/v1/model/anomalies")
def model_anomalies(model_version: str = "robust-mad-v1", limit: int = 50) -> dict:
    sql = (
        "SELECT trade_date, series, score, is_anomaly, method "
        "FROM ads.anomaly_daily FINAL WHERE model_version = %(mv)s AND is_anomaly = 1 "
        f"ORDER BY trade_date DESC LIMIT {min(max(int(limit), 1), 500)}"
    )
    try:
        rows = CH.query(sql, parameters={"mv": model_version}).result_rows
    except Exception as exc:  # noqa: BLE001
        return {"status": "NO_DATA", "message": str(exc)[:200]}
    cols = ("trade_date", "series", "score", "is_anomaly", "method")
    return {"status": "OK" if rows else "NO_DATA", "model_version": model_version,
            "count": len(rows), "anomalies": [dict(zip(cols, r)) for r in rows]}


@app.get("/api/v1/model/allocation")
def model_allocation(model_version: str = _HMM_DEFAULT) -> dict:
    """用最新 HMM 标签映射权益与防御权重。规则本身在 allocation.py。"""
    from core.allocation import allocation_accepts, allocation_hint
    from core.regime_label import hmm_label_to_regime
    if not allocation_accepts(model_version):
        raise HTTPException(400, "联合模型不进入配置权重。")
    latest = model_regime_latest(model_version)
    if latest.get("status") != "OK":
        return latest
    regime = hmm_label_to_regime(str(latest.get("regime_label")))
    hint = allocation_hint(regime)
    label = latest.get("regime_label")
    posterior = latest.get("posterior")
    hint["trade_date"] = str(latest.get("trade_date"))
    hint["hmm_label"] = label
    hint["model_version"] = model_version
    hint["posterior"] = posterior
    hint["basis"] = (
        f"HMM 标签为 {label}，后验概率 {posterior}，映射为 {regime}。"
        f"规则 regime-rule-v1 据此判为{hint['direction']}，"
        f"权益权重 {hint['equity_weight']:.2f}，防御权重 {hint['defensive_weight']:.2f}。"
    )
    return {"status": "OK", **hint}


class ModelPatch(BaseModel):
    enabled: bool | None = None
    publish_to: list[str] | None = None


def _model_query(sql: str, parameters: dict | None = None):
    return CH.query(sql, parameters=parameters or {}).result_rows


@app.get("/api/v1/models/catalog")
def models_catalog(asset_class: str | None = None) -> dict:
    """模型目录。未启用的模型也返回，研究页自己过滤。"""
    from service.model_runtime import load_catalog
    from core.models.registry import BY_ID

    if asset_class is not None and asset_class not in {row["asset_class"] for row in BY_ID.values()}:
        raise HTTPException(400, "没有这一类资产")
    rows, source = load_catalog(asset_class)
    from service.model_drive import attach_drives
    try:
        attach_drives(rows, _model_query)
    except Exception as exc:  # noqa: BLE001
        logging.getLogger("feature-svc").warning("模型驱动状态不可用: %s", exc)
        for row in rows:
            row.setdefault("drive", {
                "data_status": "缺数据",
                "computed_text": "驱动状态暂时读不到。",
                "data_text": "",
                "lag_note": "",
                "schedule": "",
                "inputs": [],
            })
    return {"status": "OK", "source": source, "count": len(rows), "models": rows}


@app.get("/api/v1/models/{model_id}")
def models_one(model_id: str, as_of: str | None = None) -> dict:
    """单个模型的说明、约束、有效性和当日结果。"""
    from service.model_runtime import evaluate
    from core.models.registry import BY_ID

    if model_id not in BY_ID:
        raise HTTPException(404, "没有这个模型")
    today = None
    if as_of:
        try:
            today = date.fromisoformat(as_of)
        except ValueError:
            raise HTTPException(400, "日期格式须为 YYYY-MM-DD")
    return evaluate(model_id, _model_query, today)


@app.patch("/api/v1/models/{model_id}")
def models_patch(model_id: str, body: ModelPatch) -> dict:
    """只改启用和发布版面。算法说明和约束要升版本，不在这里改。"""
    from core.models.registry import BY_ID
    from core.run_log import emit
    from service.model_runtime import apply_patch

    if model_id not in BY_ID:
        raise HTTPException(404, "没有这个模型")
    result = apply_patch(model_id, body.enabled, body.publish_to)
    if not result.get("ok"):
        raise HTTPException(result["status"], result["detail"])
    emit(
        "feature",
        "INFO",
        "model_enable",
        f"{model_id} 启用={result['row'].get('enabled')} 版面={result['row'].get('publish_to')}",
        trace_id="model-catalog-toggle",
        source="feature-svc",
        write_minio=False,
    )
    return {"status": "OK", "model": result["row"]}


def _latest_trading_day(today):
    """dim_calendar 中不晚于 today 的最大交易日。读不到日历时返回 None。"""
    try:
        import pymysql
        url = os.environ["MYSQL_URL"]
        parsed = urlparse(url)
        conn = pymysql.connect(
            host=parsed.hostname or "mysql",
            port=parsed.port or 3306,
            user=unquote(parsed.username or "regime"),
            password=unquote(parsed.password or ""),
            database=(parsed.path or "/regime").lstrip("/") or "regime",
            charset="utf8mb4",
            connect_timeout=3,
        )
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT MAX(cal_date) FROM dim_calendar "
                    "WHERE is_trading_day=1 AND cal_date<=%s",
                    (today.isoformat(),),
                )
                row = cur.fetchone()
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        logging.getLogger("feature-svc").warning("交易日历不可用，页眉按周末回退: %s", exc)
        return None
    if not row or row[0] is None:
        return None
    value = row[0]
    if hasattr(value, "isoformat") and not isinstance(value, str):
        return value
    return date.fromisoformat(str(value)[:10])


@app.get("/api/v1/model/asset-states")
def model_asset_states() -> dict:
    """宏观、汇率、债券、商品、股票五层状态。每层带模型类别、算法和决定标签的数字。"""
    from core.trade_date import display_trade_date, shanghai_today
    from service.asset_states import assemble_asset_states

    def _query(sql: str, parameters: dict | None = None):
        return CH.query(sql, parameters=parameters or {}).result_rows

    body = assemble_asset_states(_query)
    today = shanghai_today()
    body["trade_date"] = display_trade_date(today, _latest_trading_day(today)).isoformat()
    return body


@app.get("/api/v1/model/invest-board")
def model_invest_board() -> dict:
    """投资看板。只返回库内能算的配置指标，缺序列的项放在 missing。"""
    from service.invest_board import assemble_invest_board

    def _query(sql: str, parameters: dict | None = None):
        return CH.query(sql, parameters=parameters or {}).result_rows

    return assemble_invest_board(_query)


@app.get("/api/v1/model/lite-board")
def model_lite_board() -> dict:
    """一屏看板。读已入库序列组装六张卡片，不触发采集。"""
    from service.lite_board_view import build_lite_board

    def _query(sql: str, parameters: dict | None = None):
        return CH.query(sql, parameters=parameters or {}).result_rows

    return build_lite_board(_query)


@app.get("/api/v1/demo/model")
def demo_model_status() -> dict:
    """演示用：查看基于当前库的模型计算进度。不触发模型调度。"""
    from service.demo_model import snapshot

    return snapshot()


@app.post("/api/v1/demo/model/start")
def demo_model_run() -> dict:
    """演示用：用已入库行情计算特征、变点、规则基线和隐状态。"""
    from service.demo_model import start

    body = start()
    if body is None:
        raise HTTPException(409, "模型计算正在进行")
    try:
        from core.run_log import emit, shanghai_log_date
        import uuid

        emit(
            "feature",
            "INFO",
            "demo_start",
            "演示模型计算已启动",
            trace_id=f"feature-demo-{shanghai_log_date().isoformat().replace('-', '')}-{uuid.uuid4().hex[:8]}",
            actor="feature-svc",
            status="RUNNING",
            write_minio=False,
        )
    except Exception:  # noqa: BLE001
        pass
    return body


@app.get("/api/v1/gyzq/conclusions")
def gyzq_conclusions() -> dict:
    """主办方五组结论。只读已落表的结果，不重新拟合。

    ClickHouse 内存吃紧时（学生机常比开发机小）会让查询抛
    "Memory limit (total) exceeded"。这类情况降级成 DEGRADED 返回，
    前端照常渲染并给出提示；不吞其他异常，真问题仍然暴露。
    """
    from core.gyzq_model import load_conclusions

    try:
        return load_conclusions()
    except RuntimeError as exc:
        text = str(exc)
        if "MEMORY_LIMIT_EXCEEDED" not in text and "Memory limit" not in text:
            raise
        return {
            "status": "DEGRADED",
            "message": "国元数据读取触及 ClickHouse 内存上限，本次降级展示；"
                       "释放内存或重启数据服务后自动恢复。",
        }


from service.graphql_view import mount_graphql  # noqa: E402
from service.iam_api import register_iam  # noqa: E402

mount_graphql(app)
register_iam(app)
