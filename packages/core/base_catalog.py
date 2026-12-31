"""任务一基础数据清单。统计数字由调用方实测后传入，这里只做归类和状态。"""
from __future__ import annotations

import os
from datetime import date, datetime, timedelta
from typing import Any

from .mcp_fallback import chain_description, chain_labels

# 末笔早于「收盘日 − N 天」的标的视为退市/长期停更：不进更新队列、不占覆盖分母，前端归静态备查。
INACTIVE_LAG_DAYS = max(7, int(os.getenv("COVERAGE_INACTIVE_LAG_DAYS", "60")))


def inactive_floor(closed: date, *, lag_days: int | None = None) -> date:
    return closed - timedelta(days=lag_days if lag_days is not None else INACTIVE_LAG_DAYS)


def _as_date(value: Any) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value)[:10]
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def freshness(latest: date | None, asof: date, *, static: bool = False) -> str:
    if static:
        return "静态备查"
    if latest is None:
        return "无数据"
    lag = (asof - latest).days
    if lag <= 3:
        return "已更新"
    return f"落后{lag}天"


def describe_coverage(current: int, total: int, *, latest: Any, asof: date) -> str:
    """跟踪池内全部代码都到截止日才算已更新。只完成一部分时写出完成度。"""
    if total <= 0:
        return "无数据"
    if current >= total:
        return f"已更新 {current}/{total}"
    if current <= 0:
        latest_day = _as_date(latest)
        if latest_day is None:
            return f"落后 0/{total}"
        return f"落后{(asof - latest_day).days}天 0/{total}"
    return f"部分更新 {current}/{total}"


def format_coverage_line(
    title: str,
    current: int,
    total: int,
    closed: date,
    *,
    inactive: int = 0,
) -> str:
    if total <= 0 and inactive <= 0:
        return f"{title} 跟踪 0 只"
    if total <= 0:
        return f"{title} 跟踪 0 只；另有 {inactive} 只退市/停更作静态备查，不纳入更新"
    if current >= total:
        base = f"{title} 跟踪 {total} 只，已全部到 {closed.isoformat()}"
    else:
        base = (
            f"{title} 跟踪 {total} 只，已到 {closed.isoformat()} 的 {current} 只，"
            f"未完成 {total - current} 只"
        )
    if inactive > 0:
        base += f"；另有 {inactive} 只退市/停更作静态备查，不纳入更新"
    return base


def format_coverage_report(rows: dict[str, dict], closed: date) -> str:
    titles = (("EQUITY", "股票日线"), ("INDEX", "指数日线"))
    parts = []
    for key, title in titles:
        row = rows.get(key) or {}
        parts.append(format_coverage_line(
            title,
            int(row.get("current") or 0),
            int(row.get("total") or 0),
            closed,
            inactive=int(row.get("inactive") or 0),
        ))
    return "；".join(parts)


def coverage_is_complete(rows: dict[str, dict]) -> bool:
    for key in ("EQUITY", "INDEX"):
        row = rows.get(key) or {}
        total = int(row.get("total") or 0)
        current = int(row.get("current") or 0)
        if total > current:
            return False
    return True


_BAR_WHERE = (
    "((asset_type = 'EQUITY' AND NOT startsWith(source, 'PUBLIC') "
    "AND NOT startsWith(source, 'LITE')) "
    "OR (asset_type = 'INDEX' AND NOT startsWith(source, 'PUBLIC'))) "
    "AND NOT startsWith(symbol, 'LITE:')"
)


_SPAN = "dws.bar_symbol_span"
_QSET = "SETTINGS max_memory_usage = 250000000, max_threads = 1"


def bar_group_sql() -> str:
    """按资产和来源汇总。读标的级汇总，不再扫明细。"""
    return (
        "SELECT asset_type, source, sum(row_count) AS rows, count() AS symbols, "
        "min(earliest) AS earliest, max(latest) AS latest "
        f"FROM {_SPAN} GROUP BY asset_type, source {_QSET}"
    )


def coverage_count_sql(
    closed: date,
    *,
    tsv: bool = False,
    lag_days: int | None = None,
) -> str:
    """分母仅为活跃跟踪池（末笔 ≥ 收盘日−lag）；inactive_symbols 供静态备查展示。"""
    day = closed.isoformat()
    floor = inactive_floor(closed, lag_days=lag_days).isoformat()
    sql = (
        "SELECT asset_type, "
        f"countIf(mx >= toDate('{floor}')) AS symbols, "
        f"countIf(mx >= toDate('{day}')) AS current_symbols, "
        f"countIf(mx < toDate('{floor}')) AS inactive_symbols, "
        f"toString(maxIf(mx, mx >= toDate('{floor}'))) AS latest FROM ("
        "SELECT asset_type, symbol, max(latest) AS mx "
        f"FROM {_SPAN} "
        f"WHERE {_BAR_WHERE} GROUP BY asset_type, symbol) "
        "GROUP BY asset_type "
        f"{_QSET}"
    )
    if tsv:
        sql += " FORMAT TabSeparated"
    return sql


def coverage_ends_sql(*, closed: date | None = None, lag_days: int | None = None) -> str:
    """仅统计活跃跟踪池内的末日期分布（退市/停更不进说明条）。"""
    floor_filter = ""
    if closed is not None:
        floor = inactive_floor(closed, lag_days=lag_days).isoformat()
        floor_filter = f" HAVING max(latest) >= toDate('{floor}')"
    return (
        "SELECT asset_type, toString(mx) AS end_day, count() AS n FROM ("
        "SELECT asset_type, symbol, max(latest) AS mx "
        f"FROM {_SPAN} "
        f"WHERE {_BAR_WHERE} GROUP BY asset_type, symbol{floor_filter}) "
        "GROUP BY asset_type, mx ORDER BY asset_type, n DESC "
        f"{_QSET}"
    )


def warehouse_lag_start_sql(closed: date, *, lag_days: int | None = None) -> str:
    """活跃池里尚未到收盘日的最早末笔。读汇总表，避免按标的扫明细。"""
    floor = inactive_floor(closed, lag_days=lag_days).isoformat()
    end = closed.isoformat()
    return (
        "SELECT toString(min(mx)) FROM ("
        "SELECT max(latest) AS mx "
        f"FROM {_SPAN} "
        f"WHERE {_BAR_WHERE} "
        "GROUP BY symbol "
        f"HAVING mx < toDate('{end}') AND mx >= toDate('{floor}')) "
        "FORMAT TabSeparated "
        f"{_QSET}"
    )


def organizer_stat_sqls() -> list[tuple[str, str]]:
    """每张主办方备查表单独一条查询，避免一条 UNION 失败拖垮整页。"""
    specs = (
        ("价格与收益率", "asset_price", "gyzq_ods.asset_price",
         "uniqExact(asset_name)", "trade_date", "trade_date"),
        ("指标集", "indicator_set1", "gyzq_ods.indicator_set1",
         "uniqExact(indicator_code)", "stat_date", "stat_date"),
        ("宏观日历", "macro_event_calendar", "gyzq_ods.macro_event_calendar",
         "uniqExact(country_code)", "toDate(occur_at)", "toDate(occur_at)"),
        ("财经新闻正文", "news_corpus", "gyzq_ods.news_corpus",
         "uniqExact(source_media)", "pub_date", "pub_date"),
        ("海外社媒", "social_tweet", "gyzq_ods.social_tweet",
         "uniqExact(user_name)", "toDate(created_at)", "toDate(created_at)"),
        ("商品期货日成交额", "fut_daily_turnover", "gyzq_ods.fut_daily_turnover",
         "1", "trade_date", "trade_date"),
    )
    out: list[tuple[str, str]] = []
    for title, key, table, symbols_expr, earliest_expr, latest_expr in specs:
        sql = (
            f"SELECT '{key}' AS key, count() AS rows, {symbols_expr} AS symbols, "
            f"toString(min({earliest_expr})) AS earliest, "
            f"toString(max({latest_expr})) AS latest "
            f"FROM {table} {_QSET}"
        )
        out.append((title, sql))
    return out


def attach_catalog_warnings(body: dict, warnings: list[str]) -> dict:
    cleaned = [w for w in warnings if w]
    body["warnings"] = cleaned
    body["status"] = "PARTIAL" if cleaned else "OK"
    return body


def warehouse_active_having(end: date, *, lag_days: int | None = None) -> str:
    """warehouse 只补活跃池：未到 end，且末笔仍在 inactive_floor 之后。"""
    floor = inactive_floor(end, lag_days=lag_days).isoformat()
    return (
        f"HAVING max(trade_date) < toDate('{end.isoformat()}') "
        f"AND max(trade_date) >= toDate('{floor}')"
    )


def format_end_note(pairs: list[tuple[str, int]], limit: int = 3) -> str:
    return "；".join(f"{int(n)} 只到 {str(day)[:10]}" for day, n in pairs[:limit])


def _item(
    *,
    category: str,
    name: str,
    definition: str,
    primary_source: str,
    fallback_kind: str,
    storage: str,
    rows: int,
    symbols: int | None,
    earliest: Any,
    latest: Any,
    asof: date,
    static: bool = False,
    note: str = "",
    action: dict[str, str] | None = None,
    status: str | None = None,
    fallback_desc: str | None = None,
) -> dict[str, Any]:
    latest_day = _as_date(latest)
    if status is None:
        status = freshness(latest_day, asof, static=static)
    labels = [] if static else chain_labels(fallback_kind)
    if fallback_desc is None:
        if static:
            fallback_desc = "静态备查：不外部取数，无降级链。"
        elif fallback_kind:
            fallback_desc = chain_description(fallback_kind) or (
                f"按 {fallback_kind} 链降级；空结果或报错换下一源。"
            )
        else:
            fallback_desc = "沿主要来源写入；无应用内 MCP 多源降级链。"
    return {
        "category": category,
        "name": name,
        "definition": definition,
        "primary_source": primary_source,
        "fallback": labels,
        "fallback_desc": fallback_desc,
        "storage": storage,
        "rows": int(rows or 0),
        "symbols": None if symbols is None else int(symbols),
        "earliest": None if earliest is None else str(earliest)[:10],
        "latest": None if latest_day is None else latest_day.isoformat(),
        "status": status,
        "note": note,
        "action": None if static else action,
    }


def _sum_group(rows: list[dict], predicate) -> dict[str, Any]:
    picked = [r for r in rows if predicate(r)]
    if not picked:
        return {"rows": 0, "symbols": 0, "earliest": None, "latest": None, "primary": "—", "parts": []}
    primary = max(picked, key=lambda r: int(r["rows"]))
    earliest = min((_as_date(r["earliest"]) for r in picked if _as_date(r["earliest"])), default=None)
    latest = max((_as_date(r["latest"]) for r in picked if _as_date(r["latest"])), default=None)
    return {
        "rows": sum(int(r["rows"]) for r in picked),
        "symbols": sum(int(r.get("symbols") or 0) for r in picked),
        "earliest": earliest,
        "latest": latest,
        "primary": str(primary.get("source") or "—"),
        "parts": [
            f"{r.get('source')} {int(r['rows'])}行/{int(r.get('symbols') or 0)}标的"
            for r in sorted(picked, key=lambda r: -int(r["rows"]))
        ],
    }


def build_catalog(
    bar_groups: list[dict],
    organizer: list[dict],
    mysql_sets: list[dict],
    *,
    asof: date,
    loaded_servers: list[str],
    coverage: dict[str, dict] | None = None,
) -> dict[str, Any]:
    """bar_groups: asset_type, source, rows, symbols, earliest, latest。"""
    items: list[dict[str, Any]] = []

    def add_bar(
        category, name, definition, fallback_kind, predicate,
        note="", action=None, coverage_key=None, fallback_desc=None,
    ):
        group = _sum_group(bar_groups, predicate)
        item = _item(
            category=category,
            name=name,
            definition=definition,
            primary_source=group["primary"],
            fallback_kind=fallback_kind,
            storage="ods.market_bar，去重读 dwd.bar_daily",
            rows=group["rows"],
            symbols=group["symbols"],
            earliest=group["earliest"],
            latest=group["latest"],
            asof=asof,
            note=note or "；".join(group["parts"]),
            action=action,
            fallback_desc=fallback_desc,
        )
        cov = (coverage or {}).get(coverage_key) if coverage_key else None
        if cov:
            total = int(cov.get("total") or 0)
            current = int(cov.get("current") or 0)
            item["status"] = describe_coverage(
                current, total, latest=cov.get("latest") or group["latest"], asof=asof,
            )
            item["symbols"] = total
            if cov.get("note"):
                item["note"] = cov["note"] + ("。" + item["note"] if item["note"] else "")
        items.append(item)

    add_bar(
        "A股行情", "个股日线",
        "日频开高低收、成交量。只跟踪末笔仍在最近窗口内的代码；"
        f"末笔早于收盘日−{INACTIVE_LAG_DAYS} 天的退市/长期停更不占完成度分母、不进更新队列。",
        "equity_daily",
        lambda r: r.get("asset_type") == "EQUITY" and not str(r.get("source") or "").startswith(("PUBLIC", "LITE")),
        action={"pipeline": "MCP_UNIVERSE", "schedule_id": "sch_market_bar", "label": "股票与指数日K"},
        coverage_key="EQUITY",
    )
    add_bar(
        "A股行情", "指数日线",
        "库内已有指数代码的日线。中证编制用 .CSI，交易所挂牌用 .SH/.SZ；"
        "更新只补活跃跟踪池到最近收盘日。",
        "index_daily",
        lambda r: r.get("asset_type") == "INDEX" and not str(r.get("source") or "").startswith("PUBLIC"),
        action={"pipeline": "MCP_UNIVERSE", "schedule_id": "sch_market_bar", "label": "股票与指数日K"},
        coverage_key="INDEX",
    )

    inactive_eq = int((coverage or {}).get("EQUITY", {}).get("inactive") or 0)
    inactive_ix = int((coverage or {}).get("INDEX", {}).get("inactive") or 0)
    if inactive_eq or inactive_ix:
        note_parts = []
        if inactive_eq:
            note_parts.append(f"个股 {inactive_eq} 只")
        if inactive_ix:
            note_parts.append(f"指数 {inactive_ix} 只")
        items.append(_item(
            category="静态备查",
            name="退市/停更行情",
            definition=(
                f"末笔早于收盘日−{INACTIVE_LAG_DAYS} 天的标的。保留历史 K 线备查，"
                "不再外部更新，也不计入上方个股/指数日线的完成度分母。"
            ),
            primary_source="LOCAL",
            fallback_kind="",
            storage="dwd.bar_daily（只读存量）",
            rows=0,
            symbols=inactive_eq + inactive_ix,
            earliest=None,
            latest=None,
            asof=asof,
            static=True,
            note="、".join(note_parts) + "。阈值 COVERAGE_INACTIVE_LAG_DAYS 可调窗口。",
        ))
    # 分类名与侧栏页面「市场概况」同名；按钮与说明里写全「市场概况公开序列」
    add_bar(
        "市场概况", "看板行情",
        "公开源的少量代表序列，代码带 LITE: 前缀，不替代正式指数代码。",
        "",
        lambda r: str(r.get("source") or "").startswith("PUBLIC") or str(r.get("symbol_prefix") or "") == "LITE",
        action={"pipeline": "LITE_BOARD", "schedule_id": "sch_lite_board_pm", "label": "市场概况公开序列"},
        fallback_desc=(
            "市场概况公开序列：HTTP 公开源写入 LITE:*，不走 MCP 多源降级链；"
            "日程 sch_lite_board_am/pm，未收盘不写当日沪深300。"
        ),
    )
    _xa_desc = (
        "跨资产：主链 MCP_CROSSASSET（聚源等）；主源无日频不写空行。"
        "备链可快照入影子表；口径近似的代理行不自动提升主表。"
    )
    add_bar(
        "跨资产", "债券",
        "收益率或利率水平，不是价格。JY: 代码来自聚源宏观指标。主源无日频返回时不写入空行。",
        "",
        lambda r: r.get("asset_type") == "BOND" and str(r.get("source") or "").startswith("JY"),
        action={"pipeline": "MCP_CROSSASSET", "schedule_id": "sch_crossasset", "label": "债券、商品与汇率"},
        fallback_desc=_xa_desc,
    )
    add_bar(
        "跨资产", "商品",
        "商品现货或期货结算水平。JY: 代码来自聚源宏观指标。主源无日频返回时不写入空行。",
        "",
        lambda r: r.get("asset_type") == "COMMODITY" and str(r.get("source") or "").startswith("JY"),
        action={"pipeline": "MCP_CROSSASSET", "schedule_id": "sch_crossasset", "label": "债券、商品与汇率"},
        fallback_desc=_xa_desc,
    )
    add_bar(
        "跨资产", "外汇",
        "汇率水平。JY: 代码来自聚源宏观指标。主源无日频返回时不写入空行。",
        "",
        lambda r: r.get("asset_type") == "FX" and str(r.get("source") or "").startswith("JY"),
        action={"pipeline": "MCP_CROSSASSET", "schedule_id": "sch_crossasset", "label": "债券、商品与汇率"},
        fallback_desc=_xa_desc,
    )

    organizer_defs = {
        "asset_price": ("价格与收益率", "close 为价格，yield 为收益率，两类分列。", "gyzq_ods.asset_price"),
        "indicator_set1": ("指标集 X01–X31", "指标编号、序列序号、日期上的原值。空单元格保持空。", "gyzq_ods.indicator_set1"),
        "macro_event_calendar": ("宏观日历", "事件发生时刻、前值、预测、实际。", "gyzq_ods.macro_event_calendar"),
        "news_corpus": ("财经新闻正文", "正文只留在备查表，不进 MySQL。", "gyzq_ods.news_corpus"),
        "social_tweet": ("海外社媒", "推文原文与互动计数。", "gyzq_ods.social_tweet"),
        "fut_daily_turnover": ("商品期货日成交额", "成交额，单位万亿。", "gyzq_ods.fut_daily_turnover"),
    }
    for row in organizer:
        key = str(row.get("key") or "")
        title, definition, storage = organizer_defs.get(key, (key, "国元原表。", f"gyzq_ods.{key}"))
        items.append(_item(
            category="国元备查",
            name=title,
            definition=definition,
            primary_source="GYZQ",
            fallback_kind="",
            storage=storage,
            rows=int(row.get("rows") or 0),
            symbols=row.get("symbols"),
            earliest=row.get("earliest"),
            latest=row.get("latest"),
            asof=asof,
            static=True,
            note="来源文件与源行号保留。不随外部行情改写。",
        ))

    mysql_defs = {
        # key → title, category, definition, storage, fallback_kind
        "ods_news": ("新闻资讯", "资讯", "标题、摘要、发布时间。正文引用在 content_ref。", "regime.ods_news", "news"),
        "ods_document": (
            "公告与研报文件", "资讯", "原文在 MinIO，本表是文件元数据。", "regime.ods_document", "",
        ),
        "ods_fund_flow_daily": (
            "个股资金流", "资金",
            "主力净流入等日频金额。只补表内已有代码，不扩到全市场。",
            "regime.ods_fund_flow_daily", "",
        ),
        "ods_index_valuation_daily": (
            "沪深300估值", "估值", "市场概况页用的市盈率、市净率，标的 SH000300。",
            "regime.ods_index_valuation_daily", "",
        ),
        "gyzq_research_doc": (
            "国元研报", "国元备查",
            "1,000 篇 markdown 的对象键、字节数和 SHA256。正文在 MinIO。",
            "regime.gyzq_research_doc", "",
        ),
    }
    mysql_fallback_desc = {
        "ods_document": (
            "公告/研报元数据：主链 MCP_UNSTRUCT；正文只进 MinIO。"
            "备链东财研报经合规闸后提升，缺口令或合规不可用则该篇放弃（fail-closed）。"
        ),
        "ods_fund_flow_daily": (
            "个股资金流：Gangtise fund_flow 增量，只补已跟踪代码。"
            "手工按钮与每日 18:30 的计划走同一作业。没有第二数据源。"
        ),
        "ods_index_valuation_daily": (
            "沪深300估值：随市场概况公开序列 LITE_BOARD 更新，不走个股 MCP 降级链。"
        ),
    }
    mysql_actions = {
        "ods_news": {"pipeline": "MCP_UNSTRUCT", "schedule_id": "sch_unstruct", "label": "新闻、公告与研报"},
        "ods_document": {"pipeline": "MCP_UNSTRUCT", "schedule_id": "sch_unstruct", "label": "新闻、公告与研报"},
        "ods_index_valuation_daily": {"pipeline": "LITE_BOARD", "schedule_id": "sch_lite_board_pm", "label": "市场概况公开序列"},
        "ods_fund_flow_daily": {"pipeline": "MCP_FUND_FLOW", "schedule_id": "sch_fund_flow", "label": "个股资金流"},
    }
    # 宏观：按频率拆行，月/季用披露周期判定（见 macro_disclosure），禁止整表当日频。
    from .macro_disclosure import (
        assess_macro_band,
        band_catalog_name,
        band_definition,
        normalize_freq,
    )

    macro_series = [
        r for r in mysql_sets
        if str(r.get("key") or "") == "ods_macro_series"
    ]
    if macro_series:
        by_freq: dict[str, list] = {}
        for row in macro_series:
            by_freq.setdefault(normalize_freq(row.get("frequency")), []).append(row)
        macro_action = {
            "pipeline": "MCP_MACRO",
            "schedule_id": "sch_macro",
            "label": "宏观 MCP 采集",
        }
        for freq in ("D", "M", "Q", "W"):
            series = by_freq.get(freq) or []
            if not series:
                continue
            band = assess_macro_band(asof, freq, series)
            # 日频：勿展示未接线的 JY→Wind→MX 为可用降级；月/季可看目录链+备链说明。
            if freq == "D":
                fb_kind, fb_desc = "macro_daily", None
            else:
                fb_kind, fb_desc = "macro_monthly", None
            items.append(_item(
                category="宏观",
                name=band_catalog_name(freq),
                definition=band_definition(freq),
                primary_source=str(band.get("primary_source") or "—"),
                fallback_kind=fb_kind,
                storage="regime.ods_macro_indicator",
                rows=int(band.get("rows") or 0),
                symbols=int(band.get("series_count") or 0),
                earliest=band.get("earliest"),
                latest=band.get("latest"),
                asof=asof,
                note=str(band.get("note") or ""),
                action=macro_action,
                status=str(band.get("status") or "无数据"),
                fallback_desc=fb_desc,
            ))
    else:
        # 兼容旧聚合行（仅 COUNT/MIN/MAX period_end）
        legacy = next(
            (r for r in mysql_sets if str(r.get("key") or "") == "ods_macro_indicator"),
            None,
        )
        if legacy:
            items.append(_item(
                category="宏观",
                name="宏观指标",
                definition=(
                    "统计期、发布日、指标值。月/季勿按日频 3 天判定；"
                    "请升级 data-svc 以按频率与披露周期分列。"
                ),
                primary_source=str(legacy.get("primary_source") or "—"),
                fallback_kind="macro",
                storage="regime.ods_macro_indicator",
                rows=int(legacy.get("rows") or 0),
                symbols=None,
                earliest=legacy.get("earliest"),
                latest=legacy.get("latest"),
                asof=asof,
                note=str(legacy.get("note") or "旧聚合口径，可能误报落后"),
                action={
                    "pipeline": "MCP_MACRO",
                    "schedule_id": "sch_macro",
                    "label": "宏观 MCP 采集",
                },
            ))

    for row in mysql_sets:
        key = str(row.get("key") or "")
        if key not in mysql_defs:
            continue
        title, category, definition, storage, kind = mysql_defs[key]
        static = key == "gyzq_research_doc"
        items.append(_item(
            category=category,
            name=title,
            definition=definition,
            primary_source=str(row.get("primary_source") or ("GYZQ" if static else "—")),
            fallback_kind=kind,
            storage=storage,
            rows=int(row.get("rows") or 0),
            symbols=row.get("symbols"),
            earliest=row.get("earliest"),
            latest=row.get("latest"),
            asof=asof,
            static=static,
            note=str(row.get("note") or ""),
            action=mysql_actions.get(key),
            fallback_desc=mysql_fallback_desc.get(key),
        ))

    return {
        "asof": asof.isoformat(),
        "loaded_servers": loaded_servers,
        "items": items,
    }
