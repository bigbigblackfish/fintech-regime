"""东财公开接口适配（docs/16 §3/§4/§6，P2/P3 用）。

覆盖三类接口，全部走统一 HttpClient（限速 / 熔断 / SSL / 编码集中处理）：
1. datacenter-web 宏观报表 RPT_ECONOMY_*（D2 宏观，最稳定的东财主机）；
2. datacenter-web 舆情代理变量报表（D3：股东户数 / 机构调研 / 龙虎榜）；
3. reportapi 研报列表（D5，qType=0 按个股过滤）。

★ 两个实测坑（docs/16 §3/§6.2，2026-10-08 验证）：
- datacenter-web 只给统计期 REPORT_DATE，不含发布日 → release_date 必须按
  库内 statutory_rule 口径自行推算（docs/17 R7：不跨源校准）；
- reportapi 的个股过滤参数是 code 不是 stockCode，传错会被**静默忽略**
  （HTTP 200、hits 不减、返回别家标的）→ fetch_report_pages 强制断言
  每行 stockCode == 请求值，防串档。

★ GDP 口径陷阱（2026-10-08 实测）：RPT_ECONOMY_GDP 的 SUM_SAME 是
  **累计同比**（"2026年第1-2季度"=4.7），主链 110252269 存的是**当季同比**
  （Q2=4.3）。两者不可直换，GDP 不进 MACRO_MAP，这是诚实的边界而非疏漏。
"""
from __future__ import annotations

import urllib.parse
from dataclasses import dataclass
from datetime import date
from typing import Optional

from .http import HttpClient

DATACENTER = "https://datacenter-web.eastmoney.com/api/data/v1/get"
REPORTAPI = "https://reportapi.eastmoney.com/report/list"


class ReportCrossContamination(Exception):
    """研报列表返回了非请求标的的行 —— code 参数被静默忽略的串档信号。"""


def _datacenter_url(report_name: str, *, sort_columns: str, page_size: int,
                    filter_expr: Optional[str] = None) -> str:
    parts = [
        f"reportName={report_name}", "columns=ALL", "pageNumber=1",
        f"pageSize={page_size}", f"sortColumns={sort_columns}", "sortTypes=-1",
    ]
    if filter_expr:
        parts.append(f"filter={urllib.parse.quote(filter_expr, safe='()=,')}")
    return f"{DATACENTER}?{'&'.join(parts)}"


@dataclass(frozen=True)
class MacroMapping:
    """备源宏观映射：库内 indicator_code ← 东财报表字段。

    value_field 取出的值与库内 value 同单位同口径（已实测对齐，
    见模块 docstring 与 docs/16 §3 样本）。
    """

    indicator_code: str
    indicator_name: str   # 与库内 indicator_name 对齐
    report_name: str
    value_field: str
    unit: str
    stat_source: str      # 备源行的 stat_source（诚实标注数据从哪来）


# 已实测核对的五条映射（GDP 因累计/当季口径不同被排除，见模块 docstring）
MACRO_MAP: dict[str, MacroMapping] = {m.indicator_code: m for m in [
    MacroMapping("110255493", "中国:居民消费价格指数(CPI):上年同月=100:当期同比增长率:月",
                 "RPT_ECONOMY_CPI", "NATIONAL_SAME", "%", "东方财富datacenter-web(备源)"),
    MacroMapping("191001533", "中国:居民消费价格指数(CPI):上月=100:环比增长率:月",
                 "RPT_ECONOMY_CPI", "NATIONAL_SEQUENTIAL", "%", "东方财富datacenter-web(备源)"),
    MacroMapping("110251401", "中国:工业生产者出厂价格指数(PPI):上年同月=100:当期同比增长率:月",
                 "RPT_ECONOMY_PPI", "BASE_SAME", "%", "东方财富datacenter-web(备源)"),
    MacroMapping("110166523", "中国:制造业采购经理指数(制造业PMI):季调:当期值:月",
                 "RPT_ECONOMY_PMI", "MAKE_INDEX", "%", "东方财富datacenter-web(备源)"),
    MacroMapping("110210612", "中国:非制造业采购经理指数(非制造业PMI):商务活动:季调:当期值:月",
                 "RPT_ECONOMY_PMI", "NMAKE_INDEX", "%", "东方财富datacenter-web(备源)"),
]}

# D3 舆情代理变量（docs/16 §4）：是代理变量不是情绪分，只进影子表，无主表对应。
SENTIMENT_PROXY_REPORTS: dict[str, dict] = {
    "HOLDER_NUM": {
        "report_name": "RPT_HOLDERNUMLATEST", "sort_columns": "END_DATE",
        "date_field": "END_DATE", "metric": "HOLDER_NUM",
        "metric_name": "股东户数",
    },
    "ORG_SURVEY": {
        "report_name": "RPT_ORG_SURVEYNEW", "sort_columns": "RECEIVE_START_DATE",
        "date_field": "RECEIVE_START_DATE", "metric": "SURVEY_COUNT",
        "metric_name": "机构调研次数",
    },
    "BILLBOARD": {
        "report_name": "RPT_DAILYBILLBOARD_DETAILSNEW", "sort_columns": "TRADE_DATE",
        "date_field": "TRADE_DATE", "metric": "BILLBOARD_HIT",
        "metric_name": "龙虎榜上榜次数",
    },
}


class EastmoneyDatacenter:
    """datacenter-web 客户端（宏观 + 舆情代理，D2/D3 共用）。"""

    key = "eastmoney_dc"

    def __init__(self, *, client: Optional[HttpClient] = None):
        self.client = client or HttpClient()

    def get_report(self, report_name: str, *, sort_columns: str, page_size: int = 10,
                   filter_expr: Optional[str] = None) -> list[dict]:
        url = _datacenter_url(report_name, sort_columns=sort_columns,
                              page_size=page_size, filter_expr=filter_expr)
        data = self.client.get_json(url)
        result = (data or {}).get("result") or {}
        rows = result.get("data")
        return rows or []

    def fetch_macro_periods(self, n_periods: int = 6) -> list[dict]:
        """取 MACRO_MAP 全部指标最近 n_periods 期。

        同一张报表（CPI/PMI 各两字段）只请求一次，避免重复限速。
        返回行：{indicator_code, indicator_name, period_end(date), value(float),
                unit, stat_source, report_time}
        """
        by_report: dict[str, list[MacroMapping]] = {}
        for m in MACRO_MAP.values():
            by_report.setdefault(m.report_name, []).append(m)

        rows: list[dict] = []
        for report_name, mappings in by_report.items():
            raw = self.get_report(report_name, sort_columns="REPORT_DATE",
                                  page_size=max(1, n_periods))
            for item in raw:
                report_date = str(item.get("REPORT_DATE") or "")[:10]
                for m in mappings:
                    value = item.get(m.value_field)
                    if value is None:
                        continue
                    rows.append({
                        "indicator_code": m.indicator_code,
                        "indicator_name": m.indicator_name,
                        "period_end": _month_end(report_date),
                        "value": float(value),
                        "unit": m.unit,
                        "stat_source": m.stat_source,
                        "report_time": item.get("TIME") or "",
                    })
        rows.sort(key=lambda r: (r["indicator_code"], r["period_end"]))
        return rows


def _month_end(report_date: str) -> date:
    """REPORT_DATE '2026-08-01' → 统计期期末 2026-08-31。

    库内 period_end 是月末（my_macro.tsv 实测：2026-08-31），
    东财给的是统计期首日，直接入库会错位一个月。"""
    from calendar import monthrange
    y, m = int(report_date[:4]), int(report_date[5:7])
    return date(y, m, monthrange(y, m)[1])


class EastmoneyReportApi:
    """reportapi 研报列表客户端（D5）。必须 UA；串档断言内置。"""

    key = "eastmoney_report"

    def __init__(self, *, client: Optional[HttpClient] = None):
        self.client = client or HttpClient()

    def list_reports(self, code: str, *, begin: date, end: date,
                     page_size: int = 50) -> list[dict]:
        """按个股取研报元数据。code 是 6 位裸代码（600519）。

        ⚠️ 参数名必须是 code；stockCode 会被静默忽略（docs/16 §6.2）。
        每行强制断言 stockCode == code，命中串档立即抛
        ReportCrossContamination，绝不静默入库。
        """
        url = (f"{REPORTAPI}?industryCode=*&pageSize={page_size}"
               f"&beginTime={begin.isoformat()}&endTime={end.isoformat()}"
               f"&pageNo=1&qType=0&code={code}")
        data = self.client.get_json(url, headers={"User-Agent": "Mozilla/5.0"})
        rows = (data or {}).get("data") or []
        bad = sorted({str(r.get("stockCode") or "") for r in rows
                      if str(r.get("stockCode") or "") != code})
        if bad:
            raise ReportCrossContamination(
                f"code={code} 返回了其他标的 {bad[:5]} —— 参数被静默忽略，疑似串档")
        return rows