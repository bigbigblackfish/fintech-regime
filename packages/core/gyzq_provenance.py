"""GYZQ 存量数据与基础数据的分类溯源。只读，不写任何表。

回答面板「数据分类溯源」的四个问题：
1. 存量关系：九个数据集各自的备查/清洗落点与投研展示去向；
2. 分类标识：GYZQ 的 category 与平台 asset_type 的对照差异（含 1 个缺失标的）；
3. 重叠数据：桥接 40 个标的中与基础行情库（dwd.bar_daily）同 Wind 代码的明细；
4. 展示比例：有投研展示去向的数据集占比与行数占比。

口径（与 docs/21「两套序列可并列、不能混称」一致，答辩可复述）：
- 展示去向只算投研页面（国元数据、研究页国元数据切片、新闻研报页）；
  系统管理页「分类查阅」的浏览不算展示。
- 重叠只认同一 Wind 代码。债券/外汇/商品在库内另有 LITE:*/JY:* 等不同代码
  的同类序列，不并入重叠，只在类别备注说明。
- 分级取自 regime.dataset_contract 的已登记项，未登记的留白，不推定。

查询形态：桥接代码 ≤39 的 symbol IN 小子集 + 逐对标点查，全部带 250MB/单线程
SETTINGS（AGENTS.md §4，守卫测试已登记本文件）。
"""
from __future__ import annotations

try:
    from gyzq_import import SOURCE_BASELINE, _ch_count, _load_missing_env, _mysql_count, ch_sql, mysql_conn
except ImportError:
    from core.gyzq_import import (  # noqa: F401
        SOURCE_BASELINE,
        _ch_count,
        _load_missing_env,
        _mysql_count,
        ch_sql,
        mysql_conn,
    )

PROVIDER = "GYZQ"
_CH_SET = "SETTINGS max_memory_usage = 250000000, max_threads = 1"

# 数据集 → (投研展示去向, 与基础数据的关系)。空列表 = 仅备查。
# 依据 2026-12-21 代码核对：gyzq_model 入模 11 序列（6 收盘 + 4 国债收益率 +
# 美国10年参考）供国元数据页与研究页；unstruct_view 的 gyzq_news/gyzq_tweet/
# gyzq_wechat/gyzq_research 四个频道供新闻研报页；indicator_set1（X01–X31
# 无经济含义）未入模型，见 gyzq_model_exclusion。
CONSUMERS: dict[str, tuple[list[str], str]] = {
    "asset_price": (
        ["国元数据 · 跨资产状态、期限利差、相关结构", "研究页 · 国元数据切片"],
        "价格与收益率停在 dwd.gyzq_asset_daily，不写入 ods.market_bar",
    ),
    "indicator_set1": ([], "31 个指标（X01–X31）无经济含义，未入模型，仅备查"),
    "macro_calendar": (
        ["国元数据 · 公布意外"],
        "与 ods.macro_indicator 并存：这里给前值/预测/实际的事件口径，那边是序列口径",
    ),
    "news_corpus": (
        ["新闻研报 ·财经新闻"],
        "正文约 12.4 亿字符留在备查表，不另存 MinIO，也不并入 ods_news",
    ),
    "social_tweet": (["新闻研报 ·科技推文"], ""),
    "fut_turnover": (
        ["国元数据 · 成交额流动性"],
        "商品期货日成交额合计序列，与跨资产价格序列不同口径",
    ),
    "wechat": (["新闻研报 ·国元公众号"], ""),
    "asset_code": ([], "维度对照表（40 行含 1 缺失标的），是下方桥接关系的数据来源"),
    "research_md": (
        ["新闻研报 ·资金流研报"],
        "1,000 篇原文进 MinIO，契约分级 RESTRICTED",
    ),
}

_CLEAN_TABLE = {
    "asset_price": "dwd.gyzq_asset_daily",
    "indicator_set1": "dwd.gyzq_indicator",
    "macro_calendar": "dwd.gyzq_macro_event",
    "news_corpus": "dwd.gyzq_news_meta",
    "social_tweet": "dwd.gyzq_social_tweet",
    "fut_turnover": "dwd.gyzq_fut_turnover",
}

# dataset_contract.dataset → 数据集 id（未登记的不进映射，前端留白）
_CONTRACT_KEY = {
    "gyzq_ods.asset_price": "asset_price",
    "gyzq_ods.news_corpus": "news_corpus",
    "research_doc.gyzq_flow_md": "research_md",
}

_BRIDGE_COLS = ("asset_name", "wind_code", "category", "asset_type", "field_name", "status")


def pct(part: int, total: int) -> str:
    if not total:
        return "—"
    return f"{part / total * 100:.1f}%"


def model_series_count() -> int:
    """入模序列数：6 收盘 + 4 国债收益率 + 美国10年（参考，不作为中国曲线一条腿）。"""
    try:
        from core.gyzq_model import CLOSE_HMM, CURVE_YIELDS
    except ImportError:
        from gyzq_model import CLOSE_HMM, CURVE_YIELDS
    return len(CLOSE_HMM) + len(CURVE_YIELDS) + 1


def _bridge_rows() -> list[dict]:
    conn = mysql_conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT asset_name, wind_code, category, asset_type, field_name, status "
                "FROM gyzq_asset_bridge ORDER BY category, asset_name"
            )
            return [dict(zip(_BRIDGE_COLS, row)) for row in cur.fetchall()]
    finally:
        conn.close()


def _contract_classes() -> dict[str, str]:
    conn = mysql_conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT dataset, data_class FROM dataset_contract "
                "WHERE dataset LIKE 'gyzq%%' OR dataset LIKE 'dwd.gyzq%%' "
                "OR dataset LIKE 'research_doc.gyzq%%'"
            )
            out: dict[str, str] = {}
            for dataset, klass in cur.fetchall():
                key = _CONTRACT_KEY.get(str(dataset))
                if key and klass:
                    out[key] = str(klass)
            return out
    finally:
        conn.close()


def _base_rows_for(codes: list[str]) -> dict[str, dict]:
    """桥接代码在基础行情库（dwd.bar_daily）的覆盖。小子集（≤39）。"""
    if not codes:
        return {}
    quoted = ",".join("'" + str(c).replace("'", "''") + "'" for c in codes)
    out: dict[str, dict] = {}
    text = ch_sql(
        "SELECT symbol, count(), toString(min(trade_date)), toString(max(trade_date)) "
        f"FROM dwd.bar_daily WHERE symbol IN ({quoted}) "
        f"GROUP BY symbol {_CH_SET} FORMAT TabSeparatedRaw"
    )
    for line in text.splitlines():
        if not line.strip():
            continue
        symbol, rows, dmin, dmax = line.split("\t")
        out[symbol] = {"rows": int(rows), "date_min": dmin, "date_max": dmax}
    return out


def _overlap_days(asset_name: str, wind_code: str) -> int | None:
    """同一 (GYZQ 标的, Wind 代码) 两侧日期集的交集天数。两侧都是点查。"""
    name = str(asset_name).replace("'", "''")
    code = str(wind_code).replace("'", "''")
    text = ch_sql(
        f"SELECT count() FROM dwd.gyzq_asset_daily WHERE asset_name = '{name}' "
        "AND trade_date IN (SELECT trade_date FROM dwd.bar_daily "
        f"WHERE symbol = '{code}') {_CH_SET} FORMAT TabSeparatedRaw"
    ).strip()
    try:
        return int(text)
    except ValueError:
        return None


def category_map(bridge_rows: list[dict]) -> list[dict]:
    """GYZQ 类别 → 平台 asset_type 的对照与标的数。缺失标的单列。"""
    agg: dict[tuple[str, str], dict] = {}
    for row in bridge_rows:
        key = (str(row["category"]), str(row["asset_type"]))
        entry = agg.setdefault(key, {
            "category": key[0], "asset_type": key[1], "assets": 0, "missing": 0,
        })
        if not row["wind_code"] or row["status"] == "缺失":
            entry["missing"] += 1
        else:
            entry["assets"] += 1
    return sorted(agg.values(), key=lambda item: (-item["assets"], item["category"]))


def _dataset_rows(contract: dict[str, str]) -> list[dict]:
    rows: list[dict] = []
    for item in SOURCE_BASELINE:
        consumers, relation = CONSUMERS[item["id"]]
        if item["engine"] == "clickhouse":
            loaded = _ch_count(item["target"])
        elif item["engine"] == "mysql":
            loaded = _mysql_count(item["target"].split(".", 1)[1])
        else:
            loaded = _mysql_count("gyzq_research_doc")
        rows.append({
            "id": item["id"],
            "title": item["title"],
            "target": item["target"],
            "rows": loaded,
            "data_class": contract.get(item["id"]),
            "clean_table": _CLEAN_TABLE.get(item["id"]),
            "consumers": list(consumers),
            "displayed": bool(consumers),
            "relation": relation,
        })
    return rows


def provenance() -> dict:
    """聚合溯源数据。任何一源读不到都以空集继续，不补造数字。"""
    _load_missing_env()
    try:
        bridge = _bridge_rows()
    except Exception:  # noqa: BLE001 — 面板兜底：桥接读不到就留空，不推断
        bridge = []
    try:
        contract = _contract_classes()
    except Exception:  # noqa: BLE001
        contract = {}
    codes = [
        str(row["wind_code"]) for row in bridge
        if row["wind_code"] and row["status"] != "缺失"
    ]
    try:
        base = _base_rows_for(codes)
    except Exception:  # noqa: BLE001
        base = {}
    matched = []
    for row in bridge:
        if not row["wind_code"] or row["status"] == "缺失":
            continue
        info = base.get(str(row["wind_code"]))
        if not info:
            continue
        item = {
            "asset_name": row["asset_name"],
            "wind_code": row["wind_code"],
            "category": row["category"],
            "base_rows": info["rows"],
            "base_date_min": info["date_min"],
            "base_date_max": info["date_max"],
        }
        try:
            item["overlap_days"] = _overlap_days(str(row["asset_name"]), str(row["wind_code"]))
        except Exception:  # noqa: BLE001 — 单点失败留白
            item["overlap_days"] = None
        matched.append(item)

    datasets = _dataset_rows(contract)
    total_rows = sum(int(d["rows"] or 0) for d in datasets)
    displayed_rows = sum(int(d["rows"] or 0) for d in datasets if d["displayed"])
    priced = sum(1 for r in bridge if r["wind_code"] and r["status"] != "缺失")
    missing_names = [
        str(r["asset_name"]) for r in bridge if not r["wind_code"] or r["status"] == "缺失"
    ]
    dataset_displayed = sum(1 for d in datasets if d["displayed"])
    return {
        "provider_code": PROVIDER,
        "datasets": datasets,
        "categories": category_map(bridge),
        "bridge": {
            "total": len(bridge),
            "priced": priced,
            "missing_names": missing_names,
            "matched": matched,
        },
        "stats": {
            "dataset_total": len(datasets),
            "dataset_displayed": dataset_displayed,
            "dataset_pct": pct(dataset_displayed, len(datasets)),
            "row_total": total_rows,
            "row_displayed": displayed_rows,
            "row_pct": pct(displayed_rows, total_rows),
            "bridge_overlap": len(matched),
            "bridge_priced": priced,
            "bridge_overlap_pct": pct(len(matched), priced),
            "model_series": model_series_count(),
        },
    }
