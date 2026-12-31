"""每晚两份日报的归类和重点提示。查询由调用方完成。"""
from __future__ import annotations

import re
from datetime import date, datetime

_CATEGORY = {
    "ods.market_bar": "行情",
    "ods.macro_indicator": "宏观",
    "dws.daily_features": "特征",
    "ods_news": "资讯",
    "ods_document": "资讯",
    "ods_fund_flow_daily": "资金",
    "ods_index_valuation_daily": "估值",
    "ods.data_quality_metric": "质量",
}
_LAG_DAYS = {
    "行情": 0,
    "特征": 0,
    "资金": 3,
    "资讯": 2,
    "估值": 3,
    "宏观": 45,
    "质量": 7,
    "其他": 7,
}
_OK_MODEL = {"已对齐", "现算"}
_ORDER = ("行情", "宏观", "特征", "资金", "估值", "资讯", "质量", "其他")
_BRIEF = {
    "ods.market_bar": "日频行情水位",
    "ods.macro_indicator": "宏观指标",
    "dws.daily_features": "日频特征",
    "ods_news": "新闻与舆情",
    "ods_document": "公告、研报与财报",
    "ods_fund_flow_daily": "资金流向",
    "ods_index_valuation_daily": "指数估值",
    "ods.data_quality_metric": "数据质量探针",
}
_TARGET_BRIEF = {
    "ALL": "该数据集汇总水位",
    "FILING": "财务报告",
    "ANNOUNCEMENT": "公告",
    "REPORT": "研报",
    "NEWS": "新闻",
    "SOCIAL": "社交与公众号",
    "real-feat-v1": "股票日频特征",
    "SH000300": "沪深300估值",
}
_ASSET_BRIEF = {
    "EQUITY": "个股日线，按来源汇总",
    "INDEX": "指数日线，按来源汇总",
    "BOND": "债券行情，按来源汇总",
    "COMMODITY": "商品行情，按来源汇总",
    "FX": "汇率行情，按来源汇总",
}
_ASSET_LABEL = {
    "macro": "宏观",
    "fx": "汇率",
    "bond": "债券",
    "commodity": "商品",
    "equity": "股票",
    "cross": "跨资产",
}
_ASSET_SECTION = {
    "EQUITY": "股票",
    "INDEX": "指数",
    "FUND": "基金",
    "BOND": "债券",
    "COMMODITY": "商品",
    "FX": "汇率",
    "FUTURE": "期货",
}
_SECTION_ORDER = (
    "股票", "指数", "基金", "债券", "商品", "汇率", "期货",
    "市场概况公开序列", "跨资产", "行情汇总",
    "宏观", "特征", "资金", "估值", "资讯", "质量", "其他",
)
_TASK1_COLUMNS = (
    ("item", "数据项"),
    ("summary", "简要内容"),
    ("as_of", "业务日"),
    ("updated_at", "更新时间"),
    ("symbols", "标的数量"),
    ("source", "来源"),
    ("status", "更新状态"),
    ("note", "更新说明"),
)
_TASK2_COLUMNS = (
    ("asset", "资产"),
    ("name", "模型"),
    ("model_id", "模型编号"),
    ("status", "核对"),
    ("computed_at", "计算写入"),
    ("result_as_of", "计算截止"),
    ("data_as_of", "依赖截止"),
    ("ready", "依赖就绪"),
    ("lag_note", "时间差"),
    ("schedule", "调度"),
)


def _day(value) -> date | None:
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


def _stamp(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    return str(value).replace("T", " ")[:19]


def _category(dataset: str) -> str:
    return _CATEGORY.get(dataset, "其他")


def _span_section(asset: str, source: str) -> str:
    if source.startswith(("PUBLIC", "LITE")):
        return "市场概况公开序列"
    return _ASSET_SECTION.get(asset, "其他")


def _mark_section(dataset: str, target: str, category: str) -> str:
    if dataset == "ods.market_bar":
        if target.startswith("LITE"):
            return "市场概况公开序列"
        if target in {"EQUITY", "HS300;STAR50"}:
            return "股票"
        if target == "INDEX":
            return "指数"
        if target in _ASSET_SECTION:
            return _ASSET_SECTION[target]
        if ";" in target:
            return "跨资产"
        if target == "ALL":
            return "行情汇总"
        return "行情汇总"
    return {
        "宏观": "宏观",
        "特征": "特征",
        "资金": "资金",
        "估值": "估值",
        "资讯": "资讯",
        "质量": "质量",
    }.get(category, "其他")


def _summary(dataset: str, target: str) -> str:
    return _TARGET_BRIEF.get(target) or _BRIEF.get(dataset) or dataset


_SOURCE_CODE = re.compile(r"[A-Z][A-Z0-9_]{2,}")


def _source_token(note: str, fallback: str) -> str:
    for token in _SOURCE_CODE.findall(note or ""):
        if token not in {"PDF", "ALL"}:
            return token
    return fallback


def _is_archive(source: str) -> bool:
    return source.startswith("SQLITE")


def _is_fallback(source: str) -> bool:
    return source in {"WIND", "TINYSOFT"}


def _in_daily_book(source: str) -> bool:
    return not source.startswith(("PUBLIC", "LITE")) and not _is_archive(source)


def _span_status(
    asset: str,
    source: str,
    latest_day: date | None,
    asof: date,
    *,
    book_latest: str = "",
) -> str:
    if _is_archive(source):
        return "历史"
    if latest_day is None:
        return "无数据"
    if source.startswith(("PUBLIC", "LITE")):
        return "OK"
    latest = latest_day.isoformat()
    if _is_fallback(source) and book_latest and latest < book_latest:
        return "降级"
    lag = (asof - latest_day).days
    if asset in {"EQUITY", "INDEX"} and lag > 1:
        return "STALE"
    if asset in {"BOND", "COMMODITY", "FX"} and lag > 3:
        return "STALE"
    return "OK"


def _span_note(status: str, lag: int | None, book_latest: str) -> str:
    if status == "历史":
        return "一次性历史入库，不纳入日常更新"
    if status == "降级":
        return f"主链按序取数，空结果或报错才用本源，未写到该资产最新日 {book_latest}"
    if status == "STALE" and lag is not None:
        return f"落后 {lag} 天"
    return ""


def _coverage_note(total: int, current: int, inactive: int, asof: date, ends: list[tuple[str, int]]) -> str:
    gap = max(total - current, 0)
    note = f"上市交易 {total} 只，收盘到参照日 {asof.isoformat()} 的 {current} 只"
    if gap:
        note += f"，未完成 {gap} 只"
    if inactive:
        note += f"。末笔早于参照日 60 天的退市或长期停更 {inactive} 只，不纳入日常更新"
    behind = [f"{n} 只到 {day}" for day, n in ends if day < asof.isoformat()][:3]
    if behind:
        note += "。未到参照日的末笔：" + "；".join(behind)
    return note


def _fill_coverage(grouped: dict[str, list[dict]], alerts: list[str], coverage: list[dict], asof: date) -> None:
    labels = {"EQUITY": ("股票", "股票日线"), "INDEX": ("指数", "指数日线")}
    for item in coverage:
        asset = str(item.get("asset_type") or "")
        section, title = labels.get(asset, ("其他", asset or "未分类"))
        total = int(item.get("total") or 0)
        current = int(item.get("current") or 0)
        inactive = int(item.get("inactive") or 0)
        latest = str(item.get("latest") or "")[:10]
        ends = list(item.get("ends") or [])
        gap = max(total - current, 0)
        if total <= 0:
            status = "无数据"
        elif gap == 0:
            status = "OK"
        else:
            status = "未完整"
        grouped[section].append({
            "category": section,
            "item": title,
            "summary": "按标的取各来源中的最新收盘日。只统计未退市、仍在上市交易的标的是否完整、及时",
            "as_of": latest,
            "updated_at": "",
            "symbols": str(total) if total else "",
            "source": "标的",
            "status": status,
            "note": _coverage_note(total, current, inactive, asof, ends),
        })
        if gap:
            alerts.append(
                f"异常：{title} 上市交易 {total} 只，到参照日 {asof.isoformat()} 的 {current} 只，"
                f"未完成 {gap} 只。"
            )


def task1_report(
    watermarks: list[dict],
    spans: list[dict],
    *,
    asof: date,
    feature_day: str = "",
    generated_at: str = "",
    coverage: list[dict] | None = None,
) -> dict:
    """任务一：按数据底座分类列出更新状态。落后、失败和特征未跟上行情放进重点提示。"""
    alerts: list[str] = []
    grouped: dict[str, list[dict]] = {name: [] for name in _SECTION_ORDER}
    covered = {str(item.get("asset_type") or "") for item in coverage or []}
    _fill_coverage(grouped, alerts, list(coverage or []), asof)
    equity_day = ""
    for item in coverage or []:
        if str(item.get("asset_type") or "") == "EQUITY" and item.get("latest"):
            equity_day = str(item.get("latest") or "")[:10]
    asset_latest: dict[str, str] = {}
    present_assets: set[str] = set()
    ordered_spans = sorted(
        spans,
        key=lambda item: (str(item.get("asset_type") or ""), str(item.get("source") or "")),
    )
    book_latest: dict[str, str] = {}
    for span in ordered_spans:
        asset = str(span.get("asset_type") or "")
        source = str(span.get("source") or "")
        latest = str(span.get("latest") or "")[:10]
        if asset and _in_daily_book(source) and latest > book_latest.get(asset, ""):
            book_latest[asset] = latest
    for span in ordered_spans:
        asset = str(span.get("asset_type") or "")
        latest = str(span.get("latest") or "")[:10]
        source = str(span.get("source") or "")
        symbols = int(span.get("symbols") or 0)
        if asset in covered:
            continue
        latest_day = _day(latest)
        status = _span_status(
            asset, source, latest_day, asof, book_latest=book_latest.get(asset, ""),
        )
        lag = (asof - latest_day).days if latest_day is not None else None
        if _in_daily_book(source) and asset == "EQUITY" and (not equity_day or latest > equity_day):
            equity_day = latest
        if _in_daily_book(source):
            present_assets.add(asset)
            previous = asset_latest.get(asset, "")
            if latest and latest > previous:
                asset_latest[asset] = latest
        section = _span_section(asset, source)
        summary = _ASSET_BRIEF.get(asset, "行情，按来源汇总")
        if status == "历史":
            summary = "一次性历史个股日线，不参与日常增量"
        grouped[section].append({
            "category": section,
            "item": f"{asset or '未分类'} / {source or '未标来源'}",
            "summary": summary,
            "as_of": latest,
            "updated_at": "",
            "symbols": str(symbols) if symbols else "",
            "source": source,
            "status": status,
            "note": _span_note(status, lag, book_latest.get(asset, "")),
        })
        if status == "STALE":
            alerts.append(
                f"异常：{asset} / {source or '未标来源'} 行情截止 {latest or '无'}，"
                f"参照日 {asof.isoformat()}，落后 {lag} 天。"
            )
    for asset in sorted(present_assets):
        latest = asset_latest.get(asset, "")
        latest_day = _day(latest)
        if asset in covered:
            continue
        if asset in {"EQUITY", "INDEX"} and (latest_day is None or latest_day < asof):
            alerts.append(f"异常：{asset} 行情截止 {latest or '无'}，参照交易日是 {asof.isoformat()}。")
        elif asset in {"BOND", "COMMODITY", "FX"} and latest_day is not None and (asof - latest_day).days > 3:
            alerts.append(f"异常：{asset} 行情截止 {latest}，比参照日晚了 {(asof - latest_day).days} 天。")

    for mark in watermarks:
        dataset = str(mark.get("dataset") or "")
        category = _category(dataset)
        target = str(mark.get("target") or "ALL")
        status = str(mark.get("status") or "")
        if dataset == "ods.market_bar" and target in {"EQUITY", "INDEX", "HS300;STAR50"} and (
            target in covered or (target == "HS300;STAR50" and "EQUITY" in covered)
        ):
            continue
        period = str(mark.get("last_period_end") or "")[:10]
        note = str(mark.get("note") or "")
        section = _mark_section(dataset, target, category)
        row = {
            "category": section,
            "item": f"{dataset} / {target}",
            "summary": _summary(dataset, target),
            "as_of": period,
            "updated_at": _stamp(mark.get("last_run_at")),
            "symbols": "",
            "source": _source_token(note, dataset),
            "status": status or "未记状态",
            "note": note,
        }
        grouped[section].append(row)
        if status == "FAILED":
            alerts.append(f"异常：{dataset} / {target} 水位失败。{row['note']}")
            continue
        if status == "EMPTY_BY_DESIGN":
            alerts.append(f"缺口：{dataset} / {target} 按设计为空。{row['note']}")
            continue
        if target.startswith("LITE"):
            continue
        if category == "行情" and status != "STALE":
            continue
        period_day = _day(period)
        limit = _LAG_DAYS.get(category, 7)
        if period_day is None:
            alerts.append(f"异常：{dataset} / {target} 没有业务日。")
        elif (asof - period_day).days > limit:
            alerts.append(
                f"异常：{dataset} / {target} 业务日 {period}，参照日 {asof.isoformat()}，"
                f"落后 {(asof - period_day).days} 天。"
            )

    feature = _day(feature_day)
    equity = _day(equity_day)
    if feature and equity and feature < equity:
        alerts.append(
            f"异常：日频特征截止 {feature.isoformat()}，股票行情截止 {equity.isoformat()}。"
            "特征没有新交易日时，横截面打分不会前进。"
        )
    if not alerts:
        alerts.append("没有发现失败、缺口或超过允许滞后天数的数据项。")
    sections = [
        {"name": name, "rows": grouped[name]}
        for name in _SECTION_ORDER
        if grouped.get(name)
    ]
    return {
        "kind": "task1",
        "title": "任务一 · 数据底座分类更新报告",
        "generated_at": generated_at,
        "asof": asof.isoformat(),
        "alerts": alerts,
        "sections": sections,
    }


def task2_report(
    models: list[dict],
    *,
    asof: date,
    feature_day: str = "",
    equity_day: str = "",
    generated_at: str = "",
) -> dict:
    """任务二：每个模型的依赖是否就绪，以及数据截止日和计算截止日是否一致。"""
    alerts: list[str] = []
    feature = _day(feature_day)
    equity = _day(equity_day)
    if feature is None:
        alerts.append("异常：日频特征没有截止日，横截面打分缺少依赖。")
    elif equity and feature < equity:
        alerts.append(
            f"异常：横截面打分依赖的日频特征截止 {feature.isoformat()}，"
            f"股票行情已到 {equity.isoformat()}，依赖尚未就绪。"
        )
    rows = []
    for model in models:
        status = str(model.get("data_status") or "")
        title = str(model.get("title") or model.get("model_id") or "")
        asset = _ASSET_LABEL.get(str(model.get("asset_class") or ""), str(model.get("asset_class") or ""))
        computed_at = str(model.get("computed_at") or "")
        row = {
            "asset": asset,
            "name": title,
            "model_id": str(model.get("model_id") or ""),
            "status": status or "未核对",
            "computed_at": computed_at or ("现算" if status == "现算" else ""),
            "result_as_of": str(model.get("result_as_of") or ""),
            "data_as_of": str(model.get("data_as_of") or ""),
            "ready": "就绪" if status in _OK_MODEL else "未就绪",
            "lag_note": str(model.get("lag_note") or ""),
            "schedule": str(model.get("schedule") or ""),
        }
        rows.append(row)
        if status not in _OK_MODEL:
            alerts.append(
                f"异常：{title} 为{status or '未核对'}。"
                f"计算截止 {row['result_as_of'] or '无'}，依赖截止 {row['data_as_of'] or '无'}。"
                f"{row['lag_note']}"
            )
    if not alerts:
        alerts.append("模型计算截止日与依赖数据截止日一致，没有未就绪的依赖。")
    return {
        "kind": "task2",
        "title": "任务二 · 模型与因子计算核对报告",
        "generated_at": generated_at,
        "asof": asof.isoformat(),
        "alerts": alerts,
        "sections": [{
            "name": "模型",
            "rows": rows,
        }],
    }


def _cell(value) -> str:
    text = str(value or "").replace("\r", " ").replace("\n", " ").replace("|", "｜").strip()
    return text or "—"


def _alert_parts(text: str) -> tuple[str, str]:
    for prefix, level in (("异常：", "异常"), ("缺口：", "缺口")):
        if text.startswith(prefix):
            return level, text[len(prefix):]
    return "正常", text


def _table(columns: tuple[tuple[str, str], ...], rows: list[dict]) -> list[str]:
    header = "| " + " | ".join(label for _, label in columns) + " |"
    rule = "| " + " | ".join("---" for _ in columns) + " |"
    body = [
        "| " + " | ".join(_cell(row.get(key)) for key, _ in columns) + " |"
        for row in rows
    ]
    return [header, rule, *body]


def render_markdown(report: dict) -> str:
    lines = [
        f"# {report.get('title') or '日报'}",
        "",
        f"生成时间：{report.get('generated_at') or ''}",
        f"参照交易日：{report.get('asof') or ''}",
        "",
        "## 重点提示",
        "",
    ]
    alert_rows = [
        {"level": level, "detail": detail}
        for level, detail in (_alert_parts(item) for item in report.get("alerts") or [])
    ]
    lines.extend(_table((("level", "级别"), ("detail", "说明")), alert_rows))
    lines.append("")
    if report.get("kind") == "task2":
        rows = [row for section in report.get("sections") or [] for row in section.get("rows") or []]
        lines.append("## 明细")
        lines.append("")
        lines.extend(_table(_TASK2_COLUMNS, rows))
        lines.append("")
    else:
        for section in report.get("sections") or []:
            rows = section.get("rows") or []
            if not rows:
                continue
            lines.append(f"## {section.get('name')}")
            lines.append("")
            lines.extend(_table(_TASK1_COLUMNS, rows))
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"
