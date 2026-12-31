"""data-svc —— 数据查询、血缘下钻、质量指标。任务三服务层。"""
from __future__ import annotations

import logging
import os
import re
import sys
from typing import Any
from urllib.parse import quote, unquote, urlparse

sys.path.insert(0, "/app")

from core.ch_client import build_client  # noqa: E402
from core.cors import install_cors  # noqa: E402
from core.guard import install_guard  # noqa: E402
from core.iam import install_menu_gate  # noqa: E402
from core import ingestion as ing  # noqa: E402
from core import mcp_catalog as mcp_cat  # noqa: E402
from core import mcp_registry as mcp_reg  # noqa: E402
from core import mcp_scheduler as mcp_sch  # noqa: E402
from core import crossasset_targets as xa_tgt  # noqa: E402
from core.bar_span import span_summary_sql  # noqa: E402
from core.base_catalog import (  # noqa: E402
    attach_catalog_warnings,
    bar_group_sql,
    build_catalog,
    coverage_count_sql,
    coverage_ends_sql,
    format_end_note,
    organizer_stat_sqls,
)
from core.browser_catalog import (  # noqa: E402
    BrowserBadRequest,
    bars_from_rows,
    browser_catalog,
    dim_lookup_sql,
    flow_search_sql,
    instrument_search_sql,
    measures_from_flow,
    parse_asset_types,
    plan_bars,
    plan_series,
    points_from_value_rows,
    unit_for_kind,
)
from core.ingestion_gap import session_close  # noqa: E402
from core.mcp_config import load_mcp_servers_merged  # noqa: E402
from core.audit import AuditUnavailable, write_audit  # noqa: E402
from core import unstruct_view as unstruct  # noqa: E402
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel, Field
import pymysql
import pymysql.cursors                                       # noqa: E402

app = FastAPI(title="data-svc", version="0.1.0")
log = logging.getLogger("data-svc")
install_menu_gate(app)
install_guard(app)
install_cors(app)

CH = build_client("ods")   # 惰性连接 + 重试，避免启动竞态导致崩溃循环

# ★ 标识符白名单 + 格式校验，杜绝表名/列名注入。
#   赛题淘汰红线之一：「明显安全漏洞（SQL 注入）」
IDENT_RE = re.compile(r"^[a-z_][a-z0-9_]{0,63}$")
ALLOWED_TABLES = {"ods.market_bar", "dws.daily_features",
                  "ods.data_quality_metric", "ads.regime_verdict"}

# ★ dataset 过滤值与可查询表是**两件事**，不能共用一个白名单。
#   ALLOWED_TABLES 防的是「拼接表名」这一 SQL 注入面；
#   而 /api/v1/quality 里的 dataset 是 WHERE 里的**值**，走参数化
#   （%(d)s），本身没有注入风险。硬套表白名单的结果是：
#   ods.macro_indicator 被判「非法表名」而 400，
#   于是「发布日 100% 由规律推算」这条唯一一条 BREACH
#   在前端质量页**永远看不见**——恰好把最该暴露的局限藏起来了。
#   这里单独列出质量探针实际覆盖的数据集标签。
QUALITY_DATASETS = {
    "ods.market_bar", "ods.macro_indicator", "ods.market_breadth",
    "dws.daily_features",
    # 模型层新表：纳入后，质量接口才能看到 HMM 过拟合等真实 BREACH。
    # 不加的话 verify_all 的「BREACH 0 条」是白名单过滤后的假象。
    "ads.regime_hmm", "ads.changepoint_segment", "dws.stock_factor_score",
}


def safe_query(table: str, where: dict[str, Any], limit: int) -> tuple[str, dict]:
    """白名单 + 标识符校验 + 值参数化。"""
    if table not in ALLOWED_TABLES:
        raise HTTPException(400, f"非法表名: {table}")
    for k in where:
        if not IDENT_RE.match(k):
            raise HTTPException(400, f"非法字段名: {k}")
    if not 1 <= limit <= 10_000:
        raise HTTPException(400, "limit 越界（1-10000）")
    cond = " AND ".join(f"{k} = %(p_{k})s" for k in where)
    params = {f"p_{k}": v for k, v in where.items()}
    return f"SELECT * FROM {table} WHERE {cond} LIMIT {int(limit)}", params


@app.get("/health")
def health() -> dict:
    """存活探针。★ 必须快速返回，绝不能被数据库连接拖住。

    惰性客户端的首次连接会做 10 次退避重试（可能耗时数分钟），
    若在 /health 里同步调用，健康检查必然超时失败，
    容器会被判定 unhealthy —— 这是典型的「健康检查反噬服务」。
    因此这里只报告进程存活，数据库连通性由 /ready 负责。
    """
    return {"status": "ok", "service": "data-svc"}


@app.get("/ready")
def ready() -> dict:
    """就绪探针：检查依赖连通性，允许慢。"""
    try:
        v = CH.query("SELECT version()").result_rows[0][0]
        return {"status": "ready", "clickhouse": v}
    except Exception as e:  # noqa: BLE001
        # 明确报告未就绪，而不是伪装成健康
        return {"status": "not_ready", "error": str(e)[:200]}


@app.get("/api/v1/bars")
def bars(symbol: str = Query(..., description="标的代码"),
         start: str | None = None, end: str | None = None,
         limit: int = 500) -> list[dict]:
    """行情查询。演示标识符白名单防护。"""
    params: dict[str, Any] = {"sym": symbol}
    sql = "SELECT symbol, trade_date, close, available_at, data_class FROM dwd.bar_daily WHERE symbol = %(sym)s"
    if start:
        sql += " AND trade_date >= %(start)s"
        params["start"] = start
    if end:
        sql += " AND trade_date <= %(end)s"
        params["end"] = end
    sql += f" ORDER BY trade_date DESC LIMIT {min(max(int(limit), 1), 10000)}"
    return [dict(zip(("symbol", "trade_date", "close", "available_at", "data_class"), r))
            for r in CH.query(sql, parameters=params).result_rows]


def _ch_param_dicts(sql: str, params: dict) -> list[dict]:
    try:
        result = CH.query(sql, parameters=params)
    except Exception as exc:  # noqa: BLE001
        log.warning("browser clickhouse query failed: %s", exc)
        raise HTTPException(503, "行情库存不可读") from exc
    names = result.column_names
    out = []
    for row in result.result_rows:
        out.append({key: value for key, value in zip(names, row)})
    return out


def _mysql_dicts(sql: str, params: dict) -> list[dict]:
    conn = _ing_conn()
    try:
        with conn.cursor(pymysql.cursors.DictCursor) as cur:
            cur.execute(sql, params)
            return list(cur.fetchall())
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        log.warning("browser mysql query failed: %s", exc)
        raise HTTPException(503, "元数据库不可读") from exc
    finally:
        conn.close()


def _browser_bad(exc: BrowserBadRequest) -> HTTPException:
    return HTTPException(400, str(exc))


@app.get("/api/v1/browser/catalog")
def browser_catalog_route() -> dict:
    """结构化数据分类、预设序列和默认图种。"""
    return browser_catalog()


@app.get("/api/v1/browser/symbols")
def browser_symbols(
    q: str = "",
    scope: str = "instrument",
    asset_type: str = "",
) -> dict:
    """标的搜索。资金流只返回已有净额的代码。"""
    if scope not in {"instrument", "flow"}:
        raise HTTPException(400, "范围不正确")
    try:
        if scope == "flow":
            sql, params = flow_search_sql(q)
        else:
            sql, params = instrument_search_sql(q, parse_asset_types(asset_type))
    except BrowserBadRequest as exc:
        raise _browser_bad(exc) from exc
    items = []
    for row in _mysql_dicts(sql, params):
        items.append({
            "symbol": str(row.get("symbol") or ""),
            "name": str(row.get("name") or ""),
            "asset_type": str(row.get("asset_type") or ""),
        })
    return {"items": items}


@app.get("/api/v1/browser/series")
def browser_series(
    series_id: list[str] = Query(default=[], alias="id"),
    start: str | None = None,
    end: str | None = None,
) -> dict:
    """预设序列。一次最多四条，每条最多 2000 点。"""
    try:
        plans = plan_series(series_id, start, end)
    except BrowserBadRequest as exc:
        raise _browser_bad(exc) from exc
    series = []
    for plan in plans:
        if plan["engine"] == "mysql":
            rows = _mysql_dicts(plan["sql"], plan["params"])
        else:
            rows = _ch_param_dicts(plan["sql"], plan["params"])
        item = {
            "id": plan["id"],
            "name": plan["name"],
            "unit": plan["unit"],
            "source": plan["source"],
            "axis": plan["axis"],
            "axis_label": plan["axis_label"],
            "chart": plan["chart"],
            "note": plan["note"],
        }
        if plan["shape"] == "measures":
            item["measures"] = measures_from_flow(rows)
        elif plan["shape"] == "close":
            item["points"] = points_from_value_rows(rows, "close")
        else:
            item["points"] = points_from_value_rows(rows, "value")
        series.append(item)
    return {"series": series}


@app.get("/api/v1/browser/bars")
def browser_bars(
    symbol: list[str] = Query(default=[]),
    start: str | None = None,
    end: str | None = None,
) -> dict:
    """单标的或多至四条的去重日线。正式代码须在维度表中。"""
    try:
        plans = plan_bars(symbol, start, end)
    except BrowserBadRequest as exc:
        raise _browser_bad(exc) from exc
    need = [plan["symbol"] for plan in plans if plan["needs_dim"]]
    found: dict[str, dict] = {}
    if need:
        sql, params = dim_lookup_sql(need)
        for row in _mysql_dicts(sql, params):
            found[str(row["symbol"])] = row
        missing = [item for item in need if item not in found]
        if missing:
            raise HTTPException(404, "库内没有该代码")
    series = []
    for plan in plans:
        rows = _ch_param_dicts(plan["sql"], plan["params"])
        points, value_kind, asset_type = bars_from_rows(rows)
        dim = found.get(plan["symbol"]) or {}
        series.append({
            "symbol": plan["symbol"],
            "name": str(dim.get("name") or plan["name"] or plan["symbol"]),
            "asset_type": str(dim.get("asset_type") or asset_type),
            "value_kind": value_kind,
            "unit": unit_for_kind(value_kind),
            "source": "dwd.bar_daily",
            "axis": "trade_date",
            "axis_label": "交易日",
            "points": points,
        })
    return {"series": series}


@app.get("/api/v1/breadth")
def market_breadth(
    start: str | None = None,
    end: str | None = None,
    limit: int = 120,
) -> list[dict]:
    """市场宽度（每日涨跌家数等）。全市场 A 股入库后 n_equities 才具全市场口径。"""
    params: dict[str, Any] = {}
    sql = (
        "SELECT trade_date, n_equities, n_advancers, n_decliners, n_unchanged, "
        "n_limit_up, n_limit_down, pct_above_ma20, pct_above_ma60, "
        "median_ret_1d, mean_ret_1d, cross_sec_vol, amount_total, available_at "
        "FROM ods.market_breadth FINAL WHERE 1=1"
    )
    if start:
        sql += " AND trade_date >= %(start)s"
        params["start"] = start
    if end:
        sql += " AND trade_date <= %(end)s"
        params["end"] = end
    sql += f" ORDER BY trade_date DESC LIMIT {min(max(int(limit), 1), 5000)}"
    cols = (
        "trade_date", "n_equities", "n_advancers", "n_decliners", "n_unchanged",
        "n_limit_up", "n_limit_down", "pct_above_ma20", "pct_above_ma60",
        "median_ret_1d", "mean_ret_1d", "cross_sec_vol", "amount_total", "available_at",
    )
    return [dict(zip(cols, r)) for r in CH.query(sql, parameters=params).result_rows]


@app.get("/api/v1/features")
def features(symbol: str, limit: int = 200) -> list[dict]:
    """日频特征查询（含宏观陈旧度列）。"""
    sql = ("SELECT trade_date, symbol, vol_20d, mom_20d, pmi_manufacturing, "
           "pmi_staleness_days, feature_version FROM dws.daily_features "
           "WHERE symbol = %(sym)s ORDER BY trade_date DESC LIMIT "
           f"{min(max(int(limit), 1), 10000)}")
    cols = ("trade_date", "symbol", "vol_20d", "mom_20d", "pmi_manufacturing",
            "pmi_staleness_days", "feature_version")
    return [dict(zip(cols, r))
            for r in CH.query(sql, parameters={"sym": symbol}).result_rows]


@app.get("/api/v1/lineage/{dataset}/{field}")
def lineage(dataset: str, field: str) -> dict:
    """字段级血缘下钻（任务一加分项）。

    ★ 数据源是 MySQL 的 field_lineage 表（真实登记的血缘），
      不再返回硬编码的占位链。旧实现对**任何**字段都返回
      `ods.market_bar.close` 作为上游，问 pmi_manufacturing 也这么答，
      等于给前端一条错误的血缘——比没有血缘更糟。
      现在沿 upstream 递归回溯，逐层展开；查不到就明说查不到。
    """
    if not IDENT_RE.match(dataset.split(".")[-1]) or not IDENT_RE.match(field):
        raise HTTPException(400, "非法标识符")

    rows = _lineage_upstream(dataset, field)
    if not rows:
        return {
            "dataset": dataset, "field": field, "chain": [],
            "note": f"MySQL field_lineage 中没有 {dataset}.{field} 的登记血缘——"
                    f"未登记不等于血缘干净，请先补登记。",
        }

    chain = [{"layer": "SERVICE", "node": "data-svc",
              "transform": "HTTP 响应序列化"}]
    seen: set[tuple[str, str]] = set()
    for r in rows:
        key = (r["upstream_dataset"], r["upstream_field"])
        if key in seen:
            continue
        seen.add(key)
        chain.append({
            "layer": r["layer"],
            "node": f"{r['upstream_dataset']}.{r['upstream_field']}",
            "transform": r["transform"],
            "downstream": f"{r['downstream_dataset']}.{r['downstream_field']}",
            "code_ref": r["code_ref"],
        })
    return {"dataset": dataset, "field": field, "chain": chain,
            "note": "血缘来自 MySQL field_lineage，逐层递归自上游登记展开"}


def _lineage_upstream(dataset: str, field: str) -> list[dict]:
    """沿 field_lineage 的 upstream 递归回溯，广度优先，带环检测与深度上限。"""
    rows: list[dict] = []
    frontier = [(dataset, field)]
    visited: set[tuple[str, str]] = {(dataset, field)}
    for _ in range(6):                      # 深度上限，防脏数据成环
        nxt: list[tuple[str, str]] = []
        for ds, fl in frontier:
            for r in _mysql_query(
                    "SELECT upstream_dataset, upstream_field, downstream_dataset, "
                    "downstream_field, transform, layer, code_ref "
                    "FROM field_lineage WHERE downstream_dataset=%(ds)s "
                    "AND downstream_field=%(fl)s",
                    {"ds": ds, "fl": fl}):
                rows.append(r)
                key = (r["upstream_dataset"], r["upstream_field"])
                if key not in visited:
                    visited.add(key)
                    nxt.append(key)
        if not nxt:
            break
        frontier = nxt
    return rows


def _mysql_query(sql: str, params: dict[str, Any]) -> list[dict]:
    """只读查询 MySQL 元数据表。连接失败时降级为空列表并留痕，
    绝不让血缘下钻因为元数据库不可用而整个 500。

    连接串取 MYSQL_URL（compose 注入的 DSN），不是散装的
    MYSQL_HOST/MYSQL_PASSWORD —— 服务的 environment 里只有前者，
    去读后者会 KeyError。
    """
    try:
        url = os.environ["MYSQL_URL"]        # mysql://user:pwd@host:3306/db
        u = urlparse(url)
        conn = pymysql.connect(
            host=u.hostname or "mysql",
            port=u.port or 3306,
            user=unquote(u.username or "regime"),
            password=unquote(u.password or ""),
            database=(u.path or "/regime").lstrip("/") or "regime",
            charset="utf8mb4",
            connect_timeout=5,
        )
        try:
            with conn.cursor(pymysql.cursors.DictCursor) as cur:
                cur.execute(sql, params)
                return list(cur.fetchall())
        finally:
            conn.close()
    except Exception as e:                   # noqa: BLE001
        print(f"[data-svc] field_lineage 查询失败，降级为空血缘: {e}")
        return []


_QUALITY_DIM_ORDER = ("完整性", "一致性", "时效性", "准确性")


def _latest_quality_rows() -> list[dict]:
    """每个指标只取最近一次探针，避免历史批次叠在同一份报告里。"""
    sql = (
        "SELECT dataset, dimension, metric_name, metric_value, threshold, "
        "is_breached, detail, checked_at FROM ("
        "SELECT dataset, dimension, metric_name, metric_value, threshold, "
        "is_breached, detail, toString(checked_at) AS checked_at, "
        "row_number() OVER ("
        "PARTITION BY dataset, dimension, metric_name ORDER BY checked_at DESC"
        ") AS rn FROM ods.data_quality_metric"
        ") WHERE rn = 1 ORDER BY dataset, dimension, metric_name"
    )
    cols = ("dataset", "dimension", "metric_name", "metric_value",
            "threshold", "is_breached", "detail", "checked_at")
    rows = []
    for raw in CH.query(sql).result_rows:
        item = dict(zip(cols, raw))
        item["is_breached"] = int(item["is_breached"] or 0)
        item["metric_value"] = float(item["metric_value"])
        item["threshold"] = float(item["threshold"])
        rows.append(item)
    return rows


def _mcp_health_section() -> dict:
    """MCP 链路健康（docs/35）：fail-open，读不到/无样本时 available=False，不造数。"""
    try:
        from core.mcp_health import aggregate_health

        conn = _ing_conn()
        try:
            servers = aggregate_health(conn)
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 — 观测段缺失不拖垮整份报告
        return {"available": False, "servers": []}
    return {"available": bool(servers), "servers": servers}


def build_quality_report() -> dict:
    """赛题任务一交付物：由库内探针动态组装的质量监控报告。"""
    rows = _latest_quality_rows()
    checked = sorted({r["checked_at"] for r in rows})
    by_dim: dict[str, dict] = {}
    for name in _QUALITY_DIM_ORDER:
        by_dim[name] = {"dimension": name, "total": 0, "breached": 0}
    datasets: dict[str, list] = {}
    for r in rows:
        dim = r["dimension"]
        if dim not in by_dim:
            by_dim[dim] = {"dimension": dim, "total": 0, "breached": 0}
        by_dim[dim]["total"] += 1
        by_dim[dim]["breached"] += r["is_breached"]
        datasets.setdefault(r["dataset"], []).append(r)
    breached = [r for r in rows if r["is_breached"]]
    present = {d for d, s in by_dim.items() if s["total"] > 0}
    return {
        "title": "数据质量监控报告",
        "status": "OK" if rows else "EMPTY",
        "generated_from": "ods.data_quality_metric 最近一次探针",
        "probe_checked_at": checked[-1] if checked else None,
        "summary": {
            "metrics": len(rows),
            "breached": len(breached),
            "datasets": len(datasets),
        },
        "dimensions": [by_dim[k] for k in list(_QUALITY_DIM_ORDER) + [k for k in by_dim if k not in _QUALITY_DIM_ORDER]],
        "required_dimensions": [
            {"name": name, "covered": name in present}
            for name in ("完整性", "一致性", "时效性")
        ],
        "datasets": [
            {"dataset": name, "items": items}
            for name, items in datasets.items()
        ],
        "breaches": breached,
        "mcp_health": _mcp_health_section(),
        "scope_notes": [
            "本报告只统计已经落盘并被探针扫过的表。",
            "微信群消息无权限。公众号文章在 ods_news 的 social 通道，质量探针尚未单列该通道。",
            "公告与财报 PDF 在 MinIO 桶 regime-raw。研报全文 PDF 无下载权限，桶内研报对象是检索摘要。新闻 channel 为 research 的文本不计入 ods_document。",
            "新闻情感来自词典规则，不在本报告中计为模型准确率。",
            "越界项保留在报告中。宏观发布日由规律推算、HMM 样本外似然比属于已知越界，不是本次生成时补写的结论。",
            "股票池约定为沪深300成分与科创50成分的并集，指数行情覆盖指数主数据中的代码。生成 raw/universe_manifest.json 之后，探针会给出相对这份名单的缺标的数。",
        ],
    }


def _report_markdown(report: dict) -> str:
    s = report["summary"]
    lines = [
        "# 数据质量监控报告",
        "",
        "金融市场状态识别与智能投研平台 · 任务一",
        "",
        f"探针时点：{report.get('probe_checked_at') or '无'}",
        f"指标 {s['metrics']} 项，越界 {s['breached']} 项，数据集 {s['datasets']} 个。",
        "",
        "## 赛题要求的三个维度",
        "",
    ]
    for d in report["required_dimensions"]:
        lines.append(f"- {d['name']}：{'已覆盖' if d['covered'] else '未覆盖'}")
    lines += ["", "## 分维度计数", ""]
    for d in report["dimensions"]:
        if d["total"] == 0:
            continue
        lines.append(f"- {d['dimension']}：{d['total']} 项，越界 {d['breached']} 项")
    lines += ["", "## MCP 链路健康", ""]
    mcp = report.get("mcp_health") or {}
    if not mcp.get("available"):
        lines.append("尚未探测。")
    else:
        for s in mcp.get("servers", []):
            rate = f"{s['success_rate'] * 100:.0f}%"
            p90 = f"{s['p90_ms']} ms" if s.get("p90_ms") is not None else "—"
            err = f"（最近异常：{s['last_error_brief']}）" if s.get("last_error_brief") else ""
            lines.append(
                f"- {s['server_key']}：等级 {s['grade']}，成功率 {rate}，"
                f"p90 延迟 {p90}，最近状态 {s['last_status']}{err}"
            )
    lines.append("")
    lines += ["## 越界项", ""]
    if not report["breaches"]:
        lines.append("无。")
    for r in report["breaches"]:
        lines.append(
            f"- {r['dataset']} / {r['dimension']} / {r['metric_name']}："
            f"值 {r['metric_value']}，阈值 {r['threshold']}。{r['detail']}"
        )
    lines += ["", "## 全部指标", ""]
    for block in report["datasets"]:
        lines.append(f"### {block['dataset']}")
        lines.append("")
        for r in block["items"]:
            flag = "越界" if r["is_breached"] else "通过"
            lines.append(
                f"- [{flag}] {r['dimension']} / {r['metric_name']}："
                f"值 {r['metric_value']}，阈值 {r['threshold']}。{r['detail']}"
            )
        lines.append("")
    lines.append("## 范围说明")
    lines.append("")
    for note in report["scope_notes"]:
        lines.append(f"- {note}")
    lines.append("")
    return "\n".join(lines)


@app.get("/api/v1/quality/report")
def quality_report() -> dict:
    """按库内最新探针动态生成质量监控报告。"""
    return build_quality_report()


@app.get("/api/v1/quality/report.md")
def quality_report_md() -> PlainTextResponse:
    body = _report_markdown(build_quality_report())
    return PlainTextResponse(
        body,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=quality-report.md"},
    )


@app.get("/api/v1/quality/mcp-health")
def quality_mcp_health() -> dict:
    """MCP 链路健康（docs/35）：按 server 聚合 + 最近明细。"""
    from core.mcp_health import aggregate_health, recent_probes

    conn = _ing_conn()
    try:
        return {
            "status": "OK",
            "servers": aggregate_health(conn),
            "recent": recent_probes(conn),
        }
    finally:
        conn.close()


@app.get("/api/v1/quality")
def quality(dataset: str = "ods.market_bar", limit: int = 100) -> list[dict]:
    """数据质量探针结果。"""
    if dataset not in QUALITY_DATASETS:
        raise HTTPException(400, f"未知的数据集标签: {dataset}")
    sql = ("SELECT checked_at, dataset, dimension, metric_name, metric_value, "
           "is_breached FROM ods.data_quality_metric WHERE dataset = %(d)s "
           f"ORDER BY checked_at DESC LIMIT {min(max(int(limit), 1), 10000)}")
    cols = ("checked_at", "dataset", "dimension", "metric_name",
            "metric_value", "is_breached")
    return [dict(zip(cols, r))
            for r in CH.query(sql, parameters={"d": dataset}).result_rows]


def _ing_conn():
    try:
        return ing.connect_mysql(os.environ["MYSQL_URL"])
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, f"元数据库不可用: {e}") from e


class IngestionTriggerBody(BaseModel):
    pipeline: str = Field(
        default="INCREMENTAL",
        description="INCREMENTAL|FULL|MCP_CROSSASSET|MCP_CROSSASSET_BACKFILL|MCP_UNSTRUCT|MCP_UNIVERSE|MCP_SW_INDEX|MCP_MACRO|MCP_FUND_FLOW|ETL_LOAD|QUALITY|WATERMARK_SYNC|BACKUP_DAILY|LITE_BOARD|DAILY_REPORT",
    )
    schedule_id: str | None = None
    operator: str = "api"


class IngestionCancelBody(BaseModel):
    schedule_id: str | None = None
    job_id: str | None = None
    operator: str = "web-ui"
    message: str = ""


class SourceChainMoveBody(BaseModel):
    adapter_id: str
    direction: str
    operator: str = "web-ui"


class SourceChainEnabledBody(BaseModel):
    adapter_id: str
    enabled: bool
    operator: str = "web-ui"


class SourceProbeBody(BaseModel):
    symbol: str = "600519.SH"
    start: str = ""
    end: str = ""
    operator: str = "web-ui"


def _chain_public(steps: list[dict]) -> dict:
    items = []
    for step in steps:
        items.append({
            "adapter_id": step["adapter_id"],
            "source_code": step["source_code"],
            "server_key": step["server_key"],
            "tool_name": step["tool_name"],
            "impl_name": step["impl_name"],
            "sort_no": int(step["sort_no"]),
            "enabled": int(step["enabled"]),
            "role": step["role"],
            "updated_by": step.get("updated_by") or "",
            "updated_at": step.get("updated_at"),
            "last_probe": step.get("last_probe"),
        })
    return {"data_item": "equity_daily", "items": items}


@app.get("/api/v1/ingestion/source-chain")
def ingestion_source_chain() -> dict:
    """股票日线取数链。只读登记，不取行情。"""
    from core.source_chain import load_steps

    conn = _ing_conn()
    try:
        return _chain_public(load_steps(conn, "equity_daily"))
    finally:
        conn.close()


@app.post("/api/v1/ingestion/source-chain/move")
def ingestion_source_chain_move(body: SourceChainMoveBody) -> dict:
    from core.source_chain import ChainError, update_chain

    if body.direction not in {"up", "down"}:
        raise HTTPException(400, "方向只能是上移或下移")
    try:
        steps = update_chain(body.adapter_id, direction=body.direction, operator=body.operator)
    except ChainError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _chain_public(steps)


@app.post("/api/v1/ingestion/source-chain/enabled")
def ingestion_source_chain_enabled(body: SourceChainEnabledBody) -> dict:
    from core.source_chain import ChainError, update_chain

    try:
        steps = update_chain(body.adapter_id, enabled=body.enabled, operator=body.operator)
    except ChainError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _chain_public(steps)


@app.post("/api/v1/ingestion/source-chain/probe")
def ingestion_source_chain_probe(body: SourceProbeBody) -> dict:
    """单标的对照。不写行情表，不改链的顺序。"""
    from datetime import date as date_cls

    from core.mcp_config import load_mcp_servers_merged
    from core.mcp_http_client import call_tool_http
    from core.source_chain import ChainError, default_probe_window, probe_sources

    today = date_cls.today()
    window_start, window_end = default_probe_window(today)
    try:
        start = date_cls.fromisoformat(body.start) if body.start else window_start
        end = date_cls.fromisoformat(body.end) if body.end else window_end
    except ValueError as exc:
        raise HTTPException(400, "日期格式应为 YYYY-MM-DD") from exc
    servers = load_mcp_servers_merged()

    def call(server: str, tool: str, arguments: dict):
        return call_tool_http(server, tool, arguments, servers)

    try:
        result = probe_sources(body.symbol, start, end, call, operator=body.operator)
    except ChainError as exc:
        raise HTTPException(400, str(exc)) from exc
    result["chain"] = _chain_public(result["chain"])["items"]
    return result


@app.get("/api/v1/ingestion/watermarks")
def ingestion_watermarks() -> dict:
    """任务一 · 各数据集水位（可观测）。"""
    conn = _ing_conn()
    try:
        rows = ing.list_watermarks(conn)
        for r in rows:
            for k in ("last_period_end", "last_run_at"):
                if r.get(k) is not None:
                    r[k] = str(r[k])
        return {"status": "OK", "items": rows}
    finally:
        conn.close()


def _brief_exc(exc: BaseException) -> str:
    text = " ".join(str(exc).split())
    if "Code: 241" in text or "MEMORY_LIMIT_EXCEEDED" in text:
        return "ClickHouse 内存上限（Code 241），本块已跳过"
    return text[:180]


def _drop_ch_caches() -> None:
    for stmt in ("SYSTEM DROP MARK CACHE", "SYSTEM DROP UNCOMPRESSED CACHE"):
        try:
            CH.command(stmt)
        except Exception as exc:  # noqa: BLE001
            log.warning("释放 ClickHouse 缓存失败: %s", _brief_exc(exc))


def _ch_dicts_read(sql: str) -> list[dict]:
    """小查询。进程顶被占满时先放缓存再试一次，不再把 Code 241 抛成整页 503。"""
    try:
        return _ch_dicts(sql)
    except Exception as exc:
        if "Code: 241" not in str(exc) and "MEMORY_LIMIT_EXCEEDED" not in str(exc):
            raise
        log.warning("查询触发 Code 241，释放缓存后重试一次")
        _drop_ch_caches()
        return _ch_dicts(sql)


@app.get("/api/v1/ingestion/timeseries-summary")
def ingestion_timeseries_summary() -> dict:
    """运行概览：读标的级汇总，禁止再扫 dwd.bar_daily 全表。"""
    try:
        rows = _ch_dicts_read(span_summary_sql())
        row = rows[0] if rows else {}
        for k in ("latest_trade_date", "earliest_trade_date"):
            if row.get(k) is not None:
                row[k] = str(row[k])
        if int(row.get("row_count") or 0) == 0:
            row["latest_trade_date"] = None
            row["earliest_trade_date"] = None
        return {"status": "OK", **row}
    except Exception as e:  # noqa: BLE001
        return {"status": "not_ready", "error": _brief_exc(e)}


def _ch_dicts(sql: str) -> list[dict]:
    result = CH.query(sql)
    names = result.column_names
    out = []
    for row in result.result_rows:
        item = {}
        for key, value in zip(names, row):
            item[key] = value
        out.append(item)
    return out


def _load_mysql_catalog(conn) -> tuple[list[dict], list[str]]:
    """每张表单独失败。一张表缺失不丢掉已经读到的其他清单。"""
    mysql_sets: list[dict] = []
    warnings: list[str] = []
    try:
        with conn.cursor() as cur:
            # 宏观按指标+频率拆行，供披露周期判定（勿整表 MAX(period_end) 当日频）
            cur.execute(
                "SELECT frequency, indicator_code, "
                "MAX(indicator_name) AS indicator_name, "
                "MAX(stat_source) AS stat_source, "
                "COUNT(*) AS row_count, "
                "MIN(period_end) AS earliest, "
                "MAX(period_end) AS period_end, "
                "MAX(release_date) AS release_date "
                "FROM ods_macro_indicator "
                "GROUP BY frequency, indicator_code"
            )
            for freq, code, name, source, row_count, earliest, period_end, release_date in cur.fetchall():
                mysql_sets.append({
                    "key": "ods_macro_series",
                    "frequency": freq,
                    "indicator_code": code,
                    "indicator_name": name,
                    "stat_source": source,
                    "rows": int(row_count or 0),
                    "earliest": earliest,
                    "period_end": period_end,
                    "release_date": release_date,
                })
    except Exception as exc:  # noqa: BLE001
        log.warning("宏观清单不可读: %s", exc)
        warnings.append(f"宏观指标不可读: {_brief_exc(exc)}")

    for key, table, source_col, date_col in (
        ("ods_news", "ods_news", "source_name", "publish_time"),
        ("ods_document", "ods_document", "source_name", "ingested_at"),
        ("ods_fund_flow_daily", "ods_fund_flow_daily", "source", "trade_date"),
        ("ods_index_valuation_daily", "ods_index_valuation_daily", "source", "trade_date"),
        ("gyzq_research_doc", "gyzq_research_doc", "provider_code", "ingested_at"),
    ):
        try:
            with conn.cursor() as cur:
                cur.execute(
                    f"SELECT COUNT(*), MIN({date_col}), MAX({date_col}) FROM {table}"
                )
                count, earliest, latest = cur.fetchone()
                cur.execute(
                    f"SELECT {source_col} FROM {table} "
                    f"GROUP BY {source_col} ORDER BY COUNT(*) DESC LIMIT 1"
                )
                top = cur.fetchone()
            mysql_sets.append({
                "key": key,
                "rows": int(count or 0),
                "earliest": earliest,
                "latest": latest,
                "primary_source": top[0] if top else "—",
            })
        except Exception as exc:  # noqa: BLE001
            log.warning("清单表 %s 不可读: %s", table, exc)
            warnings.append(f"{table} 不可读: {_brief_exc(exc)}")
    return mysql_sets, warnings


def _read_catalog_block(label: str, sql: str, warnings: list[str]) -> list[dict]:
    try:
        return _ch_dicts_read(sql)
    except Exception as exc:  # noqa: BLE001
        log.warning("%s 不可读: %s", label, exc)
        warnings.append(f"{label}不可读: {_brief_exc(exc)}")
        return []


@app.get("/api/v1/ingestion/base-catalog")
def ingestion_base_catalog() -> dict:
    """任务一基础数据。每一块单独失败，其余清单仍返回。"""
    from datetime import datetime, timedelta, timezone

    local_now = datetime.now(timezone(timedelta(hours=8)))
    asof = local_now.date()
    closed = session_close(asof, local_now.hour * 60 + local_now.minute, "cn")
    warnings: list[str] = []
    bar_groups = _read_catalog_block("行情汇总", bar_group_sql(), warnings)
    cov_rows = _read_catalog_block("个股/指数覆盖度", coverage_count_sql(closed), warnings)
    end_rows = _read_catalog_block("末日期分布", coverage_ends_sql(closed=closed), warnings)
    organizer: list[dict] = []
    for title, sql in organizer_stat_sqls():
        organizer.extend(_read_catalog_block(f"国元备查·{title}", sql, warnings))

    mysql_sets: list[dict] = []
    try:
        conn = ing.connect_mysql(os.environ["MYSQL_URL"])
    except Exception as exc:  # noqa: BLE001
        log.warning("元数据库不可用: %s", exc)
        warnings.append(f"元数据库不可用: {_brief_exc(exc)}")
    else:
        try:
            mysql_sets, mysql_warnings = _load_mysql_catalog(conn)
            warnings.extend(mysql_warnings)
        finally:
            conn.close()

    try:
        servers = sorted(load_mcp_servers_merged().keys())
    except Exception as exc:  # noqa: BLE001 — 清单数字不因配置读取失败而整页不可用
        servers = []
        log.warning("MCP 配置未并入清单: %s", exc)
        warnings.append(f"数据源配置不可读: {_brief_exc(exc)}")
    coverage: dict[str, dict] = {}
    try:
        for row in cov_rows:
            asset = str(row["asset_type"])
            ends = [
                (str(item["end_day"])[:10], int(item["n"]))
                for item in end_rows if str(item["asset_type"]) == asset
            ]
            inactive = int(row.get("inactive_symbols") or 0)
            note = format_end_note(ends)
            if inactive:
                extra = f"另有 {inactive} 只退市/停更作静态备查，不纳入更新"
                note = f"{note}；{extra}" if note else extra
            coverage[asset] = {
                "current": int(row["current_symbols"]),
                "total": int(row["symbols"]),
                "inactive": inactive,
                "latest": str(row["latest"] or "")[:10] or None,
                "note": note,
            }
    except Exception as exc:  # noqa: BLE001
        log.warning("覆盖度组装失败: %s", exc)
        warnings.append(f"覆盖度组装失败: {_brief_exc(exc)}")
        coverage = {}
    body = build_catalog(
        bar_groups, organizer, mysql_sets, asof=asof, loaded_servers=servers,
        coverage=coverage,
    )
    return attach_catalog_warnings(body, warnings)


class SchedulePatchBody(BaseModel):
    run_at: str | None = None
    enabled: bool | None = None
    note: str | None = None
    operator: str = "web-ui"
    acknowledge_conflicts: bool = False


class SchedulePreviewBody(BaseModel):
    schedule_id: str
    run_at: str | None = None
    enabled: bool | None = None


@app.get("/api/v1/ingestion/schedules")
def ingestion_schedules() -> dict:
    """调度计划列表，附带时长预估与冲突检测。"""
    conn = _ing_conn()
    try:
        plan = ing.plan_schedules(conn)
        return {"status": "OK", **plan}
    finally:
        conn.close()


@app.post("/api/v1/ingestion/schedules/preview")
def ingestion_schedules_preview(body: SchedulePreviewBody) -> dict:
    """预览修改后的冲突（不写库）。"""
    from core.schedule_planning import (
        apply_patch,
        detect_conflicts,
        duration_from_history,
        estimate_for_schedules,
        validate_run_at,
    )

    if body.run_at is not None:
        try:
            validate_run_at(body.run_at)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
    conn = _ing_conn()
    try:
        raw = ing.list_schedules(conn)
        try:
            stats = ing.list_schedule_duration_stats(conn)
        except Exception:  # noqa: BLE001
            stats = []
        patched = apply_patch(
            raw,
            body.schedule_id,
            run_at=body.run_at,
            enabled=body.enabled,
        )
        items = estimate_for_schedules(patched, duration_from_history(stats))
        conflicts = detect_conflicts(items)
        hard = sum(1 for c in conflicts if c.get("severity") == "hard")
        return {
            "status": "OK",
            "items": items,
            "conflicts": conflicts,
            "conflict_summary": {
                "hard": hard,
                "soft": len(conflicts) - hard,
                "total": len(conflicts),
            },
        }
    finally:
        conn.close()


@app.patch("/api/v1/ingestion/schedules/{schedule_id}")
def ingestion_schedule_patch(schedule_id: str, body: SchedulePatchBody) -> dict:
    """修改调度时刻 / 启停；硬冲突默认拒绝，acknowledge_conflicts=true 可强制保存。"""
    from core.schedule_planning import (
        apply_patch,
        detect_conflicts,
        duration_from_history,
        estimate_for_schedules,
        validate_run_at,
    )

    if body.run_at is not None:
        try:
            validate_run_at(body.run_at)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
    if body.run_at is None and body.enabled is None and body.note is None:
        raise HTTPException(400, "至少提供 run_at、enabled 或 note 之一")

    conn = _ing_conn()
    try:
        raw = ing.list_schedules(conn)
        if not any(r.get("schedule_id") == schedule_id for r in raw):
            raise HTTPException(404, f"未知 schedule_id: {schedule_id}")
        try:
            stats = ing.list_schedule_duration_stats(conn)
        except Exception:  # noqa: BLE001
            stats = []
        patched = apply_patch(
            raw,
            schedule_id,
            run_at=body.run_at,
            enabled=body.enabled,
            note=body.note,
        )
        items = estimate_for_schedules(patched, duration_from_history(stats))
        conflicts = detect_conflicts(items)
        hard = [c for c in conflicts if c.get("severity") == "hard"]
        if hard and not body.acknowledge_conflicts:
            raise HTTPException(
                409,
                {
                    "message": "存在时间窗冲突，确认后可强制保存",
                    "conflicts": hard,
                    "conflict_summary": {
                        "hard": len(hard),
                        "soft": len(conflicts) - len(hard),
                        "total": len(conflicts),
                    },
                },
            )
        try:
            row = ing.update_schedule(
                conn,
                schedule_id,
                run_at=body.run_at,
                enabled=body.enabled,
                note=body.note,
                operator=body.operator[:64],
            )
        except LookupError as e:
            raise HTTPException(404, str(e)) from e
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        plan = ing.plan_schedules(conn)
        return {
            "status": "OK",
            "item": row,
            "items": plan["items"],
            "conflicts": plan["conflicts"],
            "conflict_summary": plan["conflict_summary"],
            "forced": bool(hard and body.acknowledge_conflicts),
        }
    finally:
        conn.close()


@app.get("/api/v1/ingestion/batches")
def ingestion_batches(limit: int = 30) -> dict:
    conn = _ing_conn()
    try:
        rows = ing.list_batches(conn, limit=limit)
        for r in rows:
            for k in ("started_at", "finished_at"):
                if r.get(k) is not None:
                    r[k] = str(r[k])
        return {"status": "OK", "items": rows}
    finally:
        conn.close()


@app.get("/api/v1/ingestion/jobs")
def ingestion_jobs(limit: int = 30) -> dict:
    conn = _ing_conn()
    try:
        rows = ing.list_jobs(conn, limit=limit)
        for r in rows:
            for k in ("created_at", "started_at", "finished_at"):
                if r.get(k) is not None:
                    r[k] = str(r[k])
        return {"status": "OK", "items": rows}
    finally:
        conn.close()


@app.get("/api/v1/mcp/servers")
def mcp_servers() -> dict:
    """已注册的 MCP HTTP 服务（configs/mcp_servers.json，凭据已脱敏）。"""
    try:
        items = mcp_reg.list_servers()
    except (FileNotFoundError, RuntimeError, ValueError, OSError) as e:
        return {"status": "NO_CONFIG", "items": [], "message": str(e)}
    return {"status": "OK", "items": items}


@app.get("/api/v1/mcp/schedule-bindings")
def mcp_schedule_bindings() -> dict:
    """调度计划与 playbook 场景的应用内映射。"""
    return {"status": "OK", "items": mcp_sch.schedule_bindings()}


@app.get("/api/v1/mcp/tools")
def mcp_tools(
    tool_group: str | None = None,
    asset_class: str | None = None,
    mcp_server: str | None = None,
    used_only: bool = False,
    limit: int = 100,
) -> dict:
    """MCP 工具目录（MySQL mcp_tool_catalog）。"""
    conn = _ing_conn()
    try:
        items = mcp_cat.list_tools(
            conn,
            tool_group=tool_group,
            asset_class=asset_class,
            mcp_server=mcp_server,
            used_only=used_only,
            limit=limit,
        )
        return {"status": "OK", "count": len(items), "items": items}
    finally:
        conn.close()


@app.get("/api/v1/mcp/tools/{tool_id:path}")
def mcp_tool_detail(tool_id: str) -> dict:
    if not tool_id.startswith("mcp__"):
        raise HTTPException(400, "tool_id 必须以 mcp__ 开头")
    conn = _ing_conn()
    try:
        row = mcp_cat.get_tool(conn, tool_id)
        if not row:
            raise HTTPException(404, f"目录中无此工具: {tool_id}")
        return {"status": "OK", "tool": row}
    finally:
        conn.close()


@app.get("/api/v1/mcp/playbook")
def mcp_playbook(scenario: str | None = None) -> dict:
    conn = _ing_conn()
    try:
        items = mcp_cat.list_playbook(conn, scenario)
        return {"status": "OK", "items": items}
    finally:
        conn.close()


@app.get("/api/v1/ingestion/crossasset-targets")
def ingestion_crossasset_targets() -> dict:
    """任务一 · 跨资产 MCP 固定采集目标（configs/crossasset_targets.json）。"""
    try:
        cfg = xa_tgt.load_crossasset_config()
    except FileNotFoundError as e:
        raise HTTPException(503, str(e)) from e
    return {
        "status": "OK",
        "scenario_code": cfg.get("scenario_code"),
        "mcp_tool_id": cfg.get("mcp_tool_id"),
        "default_history_start": cfg.get("default_history_start"),
        "selection_policy": cfg.get("selection_policy") or {},
        "indicators": cfg.get("indicators") or [],
        "excluded": cfg.get("excluded") or [],
        "schedule_id": "sch_crossasset",
        "pipeline": mcp_sch.SCHEDULE_PIPELINE.get("sch_crossasset", "MCP_CROSSASSET"),
        "pipeline_backfill": "MCP_CROSSASSET_BACKFILL",
    }


class CrossassetTargetsBody(BaseModel):
    indicators: list[dict] = Field(default_factory=list)
    excluded: list[dict] | None = None
    selection_policy: dict | None = None


@app.put("/api/v1/ingestion/crossasset-targets")
def ingestion_crossasset_targets_save(body: CrossassetTargetsBody) -> dict:
    """维护跨资产代表清单（含筛选理由）。写入 configs/crossasset_targets.json。"""
    try:
        current = xa_tgt.load_crossasset_config()
    except FileNotFoundError:
        current = {}
    payload = dict(current)
    payload["indicators"] = body.indicators
    if body.excluded is not None:
        payload["excluded"] = body.excluded
    if body.selection_policy is not None:
        payload["selection_policy"] = body.selection_policy
    try:
        path = xa_tgt.save_crossasset_config(payload)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except OSError as e:
        raise HTTPException(503, f"无法写入配置（请挂载 configs 可写卷）: {e}") from e
    return {"status": "OK", "path": str(path), "indicator_count": len(body.indicators)}


@app.get("/api/v1/ingestion/crossasset-snapshot")
def ingestion_crossasset_snapshot(limit: int = 18) -> dict:
    """已入库的债券、商品、汇率日频：每条序列的最新值，以及最近若干行。"""
    limit = min(max(int(limit), 1), 100)
    meta: dict[str, dict] = {}
    try:
        for ind in xa_tgt.load_indicators():
            meta[str(ind["code"])] = ind
    except FileNotFoundError:
        meta = {}
    summary_rows = CH.query(
        "SELECT asset_type, symbol, count() AS n, toString(max(trade_date)), "
        "argMax(close, trade_date), any(source) "
        "FROM dwd.bar_daily "
        "WHERE is_real = 1 AND asset_type IN ('BOND','COMMODITY','FX') "
        "GROUP BY asset_type, symbol ORDER BY asset_type, symbol"
    ).result_rows
    series = []
    for asset_type, symbol, n, latest, close, source in summary_rows:
        code = str(symbol).split(":", 1)[-1]
        info = meta.get(code, {})
        series.append({
            "asset_type": asset_type,
            "symbol": symbol,
            "indicator_code": code,
            "name": info.get("name") or code,
            "unit": info.get("unit") or "",
            "selection_reason": info.get("selection_reason") or "",
            "row_count": int(n),
            "latest_date": latest,
            "latest_close": close,
            "source": source,
            "in_config": code in meta,
        })
    recent_rows = CH.query(
        "SELECT asset_type, symbol, toString(trade_date), close "
        "FROM dwd.bar_daily "
        "WHERE is_real = 1 AND asset_type IN ('BOND','COMMODITY','FX') "
        f"ORDER BY trade_date DESC, symbol LIMIT {limit}"
    ).result_rows
    recent = []
    for asset_type, symbol, trade_date, close in recent_rows:
        code = str(symbol).split(":", 1)[-1]
        info = meta.get(code, {})
        recent.append({
            "asset_type": asset_type,
            "symbol": symbol,
            "name": info.get("name") or code,
            "trade_date": trade_date,
            "close": close,
        })
    return {
        "status": "OK" if series else "EMPTY",
        "series": series,
        "recent": recent,
        "schedule_id": "sch_crossasset",
        "pipeline": "MCP_CROSSASSET",
    }


@app.get("/api/v1/ingestion/unstruct-snapshot")
def ingestion_unstruct_snapshot(limit: int = 8) -> dict:
    """公众号社媒，以及已写入对象存储的研报、公告、财报。"""
    limit = min(max(int(limit), 1), 50)
    conn = _ing_conn()
    try:
        import pymysql.cursors

        with conn.cursor(pymysql.cursors.DictCursor) as cur:
            cur.execute(
                "SELECT COUNT(*) AS n, "
                "DATE_FORMAT(MIN(publish_time),'%Y-%m-%d %H:%i') AS first_at, "
                "DATE_FORMAT(MAX(publish_time),'%Y-%m-%d %H:%i') AS last_at "
                "FROM ods_news WHERE channel='social'"
            )
            social = cur.fetchone() or {}
            cur.execute(
                "SELECT doc_id, title, source_name, LEFT(summary, 280) AS excerpt, "
                "DATE_FORMAT(publish_time,'%%Y-%%m-%%d %%H:%%i') AS publish_time "
                "FROM ods_news WHERE channel='social' "
                "ORDER BY publish_time DESC LIMIT %s",
                (limit,),
            )
            social_rows = list(cur.fetchall())
            cur.execute(
                "SELECT doc_type, COUNT(*) AS n, COALESCE(SUM(byte_size),0) AS bytes "
                "FROM ods_document GROUP BY doc_type"
            )
            by_type = list(cur.fetchall())
            documents = []
            per_type = min(limit, 4)
            for doc_type in ("REPORT", "ANNOUNCEMENT", "FILING"):
                cur.execute(
                    "SELECT doc_id, doc_type, title, LEFT(excerpt, 280) AS excerpt, symbol, bucket, object_key, "
                    "byte_size, data_class, content_type, source_tool, "
                    "DATE_FORMAT(event_time,'%%Y-%%m-%%d %%H:%%i') AS event_time "
                    "FROM ods_document WHERE doc_type=%s "
                    "ORDER BY (source_tool='FinancialResearchReport') DESC, event_time DESC LIMIT %s",
                    (doc_type, per_type),
                )
                documents.extend(cur.fetchall())
            cur.execute(
                "SELECT target, status, note, row_count FROM ingestion_watermark "
                "WHERE dataset IN ('ods_news','ods_document') "
                "AND target IN ('SOCIAL','FILING','ANNOUNCEMENT','REPORT')"
            )
            marks = list(cur.fetchall())
    finally:
        conn.close()
    for row in by_type:
        row["n"] = int(row["n"])
        row["bytes"] = int(row["bytes"])
    for row in documents:
        row["byte_size"] = int(row["byte_size"])
    social["n"] = int(social.get("n") or 0)
    return {
        "status": "OK" if social["n"] or documents else "EMPTY",
        "social": social,
        "social_rows": social_rows,
        "by_type": by_type,
        "documents": documents,
        "watermarks": marks,
        "schedule_id": "sch_unstruct",
        "pipeline": "MCP_UNSTRUCT",
    }


def _unstruct_role(request: Request) -> str:
    claims = request.scope.get("auth") or {}
    if not claims.get("sub"):
        raise HTTPException(401, "令牌缺少角色")
    return str(claims.get("role") or "")


def _unstruct_mysql(sql: str, params: tuple) -> list[dict]:
    conn = _ing_conn()
    try:
        with conn.cursor(pymysql.cursors.DictCursor) as cur:
            cur.execute(sql, params)
            return list(cur.fetchall())
    finally:
        conn.close()


def _unstruct_ch(sql: str) -> list[tuple]:
    return list(CH.query(sql).result_rows)


def _unstruct_object(bucket: str, key: str) -> bytes:
    from core import gyzq_import as gyzq
    from minio.error import S3Error

    client = gyzq.minio_client()
    try:
        resp = client.get_object(bucket, key)
    except S3Error as e:
        if getattr(e, "code", "") in {"NoSuchKey", "NoSuchBucket"}:
            raise unstruct.UnstructNotFound("原文不在存储里") from e
        raise
    try:
        data = resp.read(32 * 1024 * 1024 + 1)
    finally:
        resp.close()
        resp.release_conn()
    if len(data) > 32 * 1024 * 1024:
        raise unstruct.UnstructBadRequest("文件过大")
    return data


def _unstruct_call(fn):
    try:
        return fn()
    except unstruct.UnstructBadRequest as e:
        raise HTTPException(400, str(e)) from e
    except unstruct.UnstructNotFound as e:
        raise HTTPException(404, str(e)) from e
    except unstruct.UnstructDenied as e:
        raise HTTPException(403, str(e)) from e
    except AuditUnavailable:
        raise HTTPException(503, "审计不可用，原文未打开") from None
    except HTTPException:
        raise
    except Exception:
        log.exception("unstruct read failed")
        raise HTTPException(503, "读取失败") from None


@app.get("/api/v1/unstruct/items")
def unstruct_items(
    request: Request,
    kind: str | None = None,
    section: str | None = None,
    source: str = "all",
    limit: int = 20,
    offset: int = 0,
) -> dict:
    """按栏目或类型列出摘录。已登录角色看到的正文范围相同。"""
    role = _unstruct_role(request)
    if section:
        return _unstruct_call(lambda: unstruct.list_section(
            section, source, limit, offset, mysql=_unstruct_mysql, ch=_unstruct_ch,
        ))
    if not kind:
        raise HTTPException(400, "需要栏目或类型")
    return _unstruct_call(lambda: unstruct.list_items(
        kind, limit, offset, role=role, mysql=_unstruct_mysql, ch=_unstruct_ch,
    ))


@app.get("/api/v1/unstruct/evidence")
def unstruct_evidence(as_of: str | None = None) -> dict:
    """状态看板当日资讯。公开摘要带情绪；研报只给标题和时间。"""
    return _unstruct_call(lambda: unstruct.evidence(as_of, mysql=_unstruct_mysql))


@app.get("/api/v1/unstruct/items/{source}/{item_id}")
def unstruct_item(source: str, item_id: str, request: Request) -> dict:
    """单篇正文。文本对所有已登录角色开放。"""
    role = _unstruct_role(request)
    return _unstruct_call(lambda: unstruct.read_item(
        source, item_id, role=role, mysql=_unstruct_mysql, ch=_unstruct_ch,
        read_object=_unstruct_object, write_audit=write_audit,
    ))


@app.get("/api/v1/unstruct/items/{source}/{item_id}/file")
def unstruct_file(source: str, item_id: str, request: Request) -> Response:
    """PDF 或 Markdown 字节流。不把对象存储地址交给浏览器。"""
    role = _unstruct_role(request)
    data, media, name = _unstruct_call(lambda: unstruct.read_file(
        source, item_id, role=role, mysql=_unstruct_mysql, ch=_unstruct_ch,
        read_object=_unstruct_object, write_audit=write_audit,
    ))
    disposition = "inline; filename=\"document\"; filename*=UTF-8''" + quote(name)
    return Response(content=data, media_type=media, headers={"Content-Disposition": disposition})


@app.post("/api/v1/ingestion/trigger")
def ingestion_trigger(body: IngestionTriggerBody) -> dict:
    """手工调度：写入 ingestion_job 队列，由 ingestion_runner 消费。"""
    conn = _ing_conn()
    try:
        job_id = ing.enqueue_job(
            conn,
            pipeline=body.pipeline,
            operator=body.operator[:64],
            trigger_src="api",
            schedule_id=body.schedule_id,
        )
        return {
            "status": "QUEUED",
            "job_id": job_id,
            "hint": "请确保 ingestion_runner 在运行（cron 或 ingestion-worker 容器）",
        }
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    finally:
        conn.close()


@app.post("/api/v1/ingestion/cancel")
def ingestion_cancel(body: IngestionCancelBody) -> dict:
    """中断排队或执行中的作业。用于 worker 重启后页面卡在执行中、无法再点更新。"""
    conn = _ing_conn()
    try:
        cancelled = ing.cancel_open_jobs(
            conn,
            schedule_id=body.schedule_id,
            job_id=body.job_id,
            operator=body.operator[:64],
            message=body.message[:500] if body.message else "",
        )
        return {
            "status": "CANCELLED" if cancelled else "NONE",
            "cancelled": cancelled,
            "count": len(cancelled),
        }
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    finally:
        conn.close()


@app.get("/api/v1/ingestion/update-logs")
def ingestion_update_logs(date: str = Query(..., min_length=10, max_length=10), limit: int = 100) -> dict:
    """B1：按上海自然日列出接入更新日志汇总。"""
    from datetime import date as date_cls
    from core import run_log

    try:
        day = date_cls.fromisoformat(date)
    except ValueError as e:
        raise HTTPException(400, "date 须为 YYYY-MM-DD") from e
    try:
        items = run_log.list_day(day, domain="ingestion", limit=limit)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, f"日志不可读: {e}") from e
    return {"date": day.isoformat(), "domain": "ingestion", "items": items}


@app.get("/api/v1/ingestion/update-logs/{trace_id}/events")
def ingestion_update_log_events(trace_id: str, limit: int = 500) -> dict:
    from core import run_log

    try:
        events = run_log.list_events(trace_id, limit=limit)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, f"日志不可读: {e}") from e
    return {"trace_id": trace_id, "events": events}


@app.get("/api/v1/ops/clock")
def ops_clock(client_epoch: float | None = Query(None, description="浏览器 Date.now()/1000（UTC epoch 秒）")) -> dict:
    """时钟漂移检测（只读）。比较浏览器/MySQL 与 data-svc 的 UTC epoch，附校时操作建议。"""
    from core import clock_status

    mysql_epoch: float | None = None
    try:
        rows = _mysql_query("SELECT UNIX_TIMESTAMP() AS epoch", {})
        if rows and rows[0].get("epoch") is not None:
            mysql_epoch = float(rows[0]["epoch"])
    except Exception:  # noqa: BLE001 — fail-open：库不可达仍返回进程时钟
        mysql_epoch = None

    return clock_status.snapshot(client_epoch=client_epoch, mysql_epoch=mysql_epoch)


@app.get("/api/v1/ops/logs")
def ops_logs(
    date: str = Query(..., min_length=10, max_length=10),
    domain: str | None = None,
    limit: int = 100,
) -> dict:
    """跨 domain 运行日志汇总（B 域只读）。"""
    from datetime import date as date_cls
    from core import run_log

    try:
        day = date_cls.fromisoformat(date)
    except ValueError as e:
        raise HTTPException(400, "date 须为 YYYY-MM-DD") from e
    if domain and domain not in run_log._DOMAINS:
        raise HTTPException(400, "非法 domain")
    try:
        items = run_log.list_day(day, domain=domain, limit=limit)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, f"日志不可读: {e}") from e
    return {"date": day.isoformat(), "domain": domain, "items": items}


@app.get("/api/v1/ops/logs/{trace_id}/events")
def ops_log_events(trace_id: str, limit: int = 500) -> dict:
    from core import run_log

    try:
        events = run_log.list_events(trace_id, limit=limit)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, f"日志不可读: {e}") from e
    return {"trace_id": trace_id, "events": events}


@app.get("/api/v1/demo/data")
def demo_data_status() -> dict:
    """演示用：查看在现有库上补齐数据的进度。不触发自动采集。"""
    from service.demo_data import snapshot

    return snapshot()


@app.get("/api/v1/ingestion/gyzq")
def gyzq_status() -> dict:
    """主办方数据包的备查、清洗与缺陷汇总。只读。"""
    from core import gyzq_import as gyzq

    return gyzq.status()


@app.get("/api/v1/ingestion/gyzq/browse")
def gyzq_browse(dataset: str = "asset_price", limit: int = 30, offset: int = 0) -> dict:
    from core import gyzq_import as gyzq

    try:
        return gyzq.browse(dataset, limit, offset)
    except KeyError:
        raise HTTPException(400, "未知数据集") from None


@app.get("/api/v1/ingestion/gyzq/provenance")
def gyzq_provenance() -> dict:
    """GYZQ 存量数据分类溯源：与基础数据的关系、分类标识、重叠与展示比例。只读。"""
    from core.gyzq_provenance import provenance

    return provenance()


class GyzqRunBody(BaseModel):
    action: str = "all"


@app.post("/api/v1/ingestion/gyzq/run")
def gyzq_run(body: GyzqRunBody) -> dict:
    """导入、清洗、核验或重置。导入在后台执行，进度看 GET。"""
    import threading
    from core import gyzq_import as gyzq

    action = body.action or "all"
    if action not in {"all", "verify", "reset"}:
        raise HTTPException(400, "action 只能是 all、verify、reset")
    current = gyzq.status()
    if current.get("job", {}).get("status") == "running":
        raise HTTPException(409, "导入正在进行")
    if action == "all" and not os.path.isfile(gyzq.sqlite_path() or ""):
        raise HTTPException(400, "服务内看不到国元 SQLite，未开始导入")

    def work():
        if action == "all":
            gyzq.run_all()
        elif action == "verify":
            gyzq.verify()
        else:
            gyzq.run_reset()

    threading.Thread(target=_gyzq_work, args=(work,), name="gyzq-import", daemon=True).start()
    return {"status": "started", "action": action}


def _gyzq_work(fn) -> None:
    from core import gyzq_import as gyzq

    try:
        fn()
    except Exception as e:  # noqa: BLE001
        try:
            gyzq._job("failed", "中断", str(e)[:500], "all")
        except Exception:
            pass


@app.post("/api/v1/demo/data/start")
def demo_data_run() -> dict:
    """演示用：只补当前还没有的指数、跨资产、宏观和资讯。"""
    from service.demo_data import start

    body = start()
    if body is None:
        raise HTTPException(409, "数据完善正在进行")
    return body
