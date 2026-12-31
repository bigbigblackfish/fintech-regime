"""三个金融 MCP 的工具目录 —— 生成 mcp_tool_catalog / mcp_tool_playbook 的数据。

★ 为什么单独维护一份清单而不是靠人翻工具列表：
  三个源的命名互不兼容（tinysoft 的 TS_Get_StockQuotes_Daily / stockclose3 两种
  风格、JY 的自然语言提问、gangtise 的业务语义命名），工具总数近 200 个。
  这里把「能取什么数、按什么粒度、有没有可得时刻」结构化，
  取数前先按场景查 playbook，再按资产/粒度查 catalog。

★ pit_available（时点可得性）为什么单列一列：
  本项目以「时点正确性」为创新点，**必须**能区分
  「返回里自带 available_at / 统计期」与「哪些字段事后才知道」。
    YES     —— 返回自带可得时刻或统计期，可直接做 PIT 对齐
    PARTIAL —— 部分字段有，整体仍需自行构造发布时刻
    NO      —— 只有行情时点，无经济含义的发布时刻
    UNKNOWN —— 未确认，按最保守处理
  凡 UNKNOWN/PARTIAL 的，取数后必须自行构造 available_at，
  否则会把未来信息泄漏进特征。

用法：python mcp_tool_catalog.py [--dry-run]
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from datetime import datetime

# ── 字段顺序 ────────────────────────────────────────────────
# (short, group, asset, gran, purpose, params, returns, pit, flags, used, proj, caveat)
#   flags: c=支持CSV导出  b=支持批量多标的  p=需要额外权限
CATALOG_HEADERS = [
    "tool_id", "mcp_server", "short_name", "tool_group", "asset_class",
    "granularity", "purpose", "key_params", "returns", "pit_available",
    "csv_export", "batch_capable", "auth_needed", "used_in_project",
    "project_use", "caveat",
]

TOOL_GROUPS = [
    "行情", "指数", "财务", "资金", "宏观", "行业分类", "选股筛选",
    "研报", "公告", "资讯舆情", "基金", "债券", "期货期权", "派生指标",
    "日历", "元数据", "工商",
]

# ════════════════════════════════════════════════════════════
# tinysoft（天软）—— 底层数据服务，接口最细，字段最全
# ════════════════════════════════════════════════════════════
TINYSOFT: list[tuple] = [
    # ---- 股票行情 ----
    ("TS_Get_StockQuotes_Daily", "行情", "股票", "日频",
     "日线 OHLCV 全字段（前复权），主力取数入口", "StockID/SYMBOL, StartDate/EndDate, Rate 复权",
     "开高低收、成交量额、换手率、涨跌停价", "NO", "b", 0,
     None,
     "Market=us/hk 前缀；复权基准日须显式传，Rate=前复权(1)"),
    ("TS_Get_StockQuotes_HQ", "行情", "股票", "分钟",
     "分钟 K 线（1/2/3/5/10/15/20/30/60/120 分钟及秒线）", "StockID, EndT, Cycle, Rate",
     "指定周期 OHLCV", "NO", "", 0, "", "Cycle 枚举不含「任意周期」，只支持高频"),
    ("TS_Get_StockQuotes_L1", "行情", "股票", "实时",
     "指定历史时点的交易所 L1 快照", "StockID, EndT(TDateTime), Rate",
     "最新价/开高低/累计量额", "NO", "", 0, "",
     "支持历史时点回放，但只有 Level-1 深度"),
    ("TS_Get_StockQuotes_RD", "行情", "股票", "实时",
     "交易所最新推送的行情（不支持历史）", "StockID, DataID",
     "最新价/开高低/累计量额", "NO", "", 0, "",
     "★ 仅最新一帧，回测取数绝不能用"),
    ("stockopen3", "行情", "股票", "高频",
     "指定时间的开盘价（紧凑版）", "sysparam.StockID, EndT, cycle",
     "单个数值", "NO", "", 0, "", "单指标单调用，大批量要 N 次，慎用"),
    ("stockhigh3", "行情", "股票", "高频", "指定时间的最高价（紧凑版）",
     "sysparam.StockID, EndT, cycle", "单个数值", "NO", "", 0, "", "同上"),
    ("stocklow3", "行情", "股票", "高频", "指定时间的最低价（紧凑版）",
     "sysparam.StockID, EndT, cycle", "单个数值", "NO", "", 0, "", "同上"),
    ("stockclose3", "行情", "股票", "高频", "指定时间的收盘价（紧凑版）",
     "sysparam.StockID, EndT, cycle", "单个数值", "NO", "", 0, "", "同上"),
    ("stockvolsum3", "行情", "股票", "高频", "指定时间截至的累计成交量（紧凑版）",
     "sysparam.StockID, EndT, cycle", "单个数值", "NO", "", 0, "", "同上"),
    ("stockamountsum3", "行情", "股票", "高频", "指定时间截至的累计成交金额（紧凑版）",
     "sysparam.StockID, EndT, cycle", "单个数值", "NO", "", 0, "", "同上"),
    ("stockcjbssum3", "行情", "股票", "高频", "指定时间截至的累计成交笔数（紧凑版）",
     "sysparam.StockID, EndT, cycle", "单个数值", "NO", "", 0, "", "同上"),
    ("TS_Get_StockQuoRangeIndicators", "行情", "股票", "区间",
     "区间涨跌幅/振幅/换手率/最高最低及其发生日期", "StockID, BegT, EndT, DataID",
     "区间统计量", "NO", "", 0, "", "★ 一次只能取 1 个 DataID，需循环"),
    ("TS_Get_StockQuoPointRangeIndicators", "行情", "股票", "区间",
     "时点区间涨跌幅/振幅/换手率（比上式多「时点」维度）", "StockID, BegT, EndT, DataID",
     "区间统计量", "NO", "", 0, "", "同上"),

    # ---- 盘中分时/委托 ----
    ("StockSectionVol", "行情", "股票", "实时", "当天截至指定时点的成交量",
     "sysparam.StockID, EndT, cycle", "数值", "PARTIAL", "", 0, "", "需要 EndT 精确到时分"),
    ("StockSectionAmount", "行情", "股票", "实时", "当天截至指定时点的成交金额",
     "sysparam.StockID, EndT, cycle", "数值", "PARTIAL", "", 0, "", "同上"),
    ("StockSectionHigh", "行情", "股票", "实时", "当天截至指定时点的最高价",
     "sysparam.StockID, EndT, cycle", "数值", "PARTIAL", "", 0, "", "同上"),
    ("StockSectionLow", "行情", "股票", "实时", "当天截至指定时点的最低价",
     "sysparam.StockID, EndT, cycle", "数值", "PARTIAL", "", 0, "", "同上"),
    ("StockSectionTradeCount", "行情", "股票", "实时", "当天截至时点的累计成交笔数",
     "sysparam.StockID, EndT, cycle", "数值", "PARTIAL", "", 0, "", "同上"),
    ("StockSectionalActiveBuyVol", "行情", "股票", "实时", "截至时点的累计主动买入量",
     "sysparam.StockID, EndT, cycle", "数值", "PARTIAL", "", 0, "", "逐笔方向分类，源端算法不透明"),
    ("StockSectionalActiveBuyAmount", "行情", "股票", "实时", "截至时点的累计主动买入金额",
     "sysparam.StockID, EndT, cycle", "数值", "PARTIAL", "", 0, "", "同上"),
    ("StockSectionalActiveSaleVol", "行情", "股票", "实时", "截至时点的累计主动卖出量",
     "sysparam.StockID, EndT, cycle", "数值", "PARTIAL", "", 0, "", "★ 工具说明里字段名与描述不一致（描述写主买、名为 Sale）"),
    ("StockSectionalActiveSaleAmount", "行情", "股票", "实时", "截至时点的累计主动卖出金额",
     "sysparam.StockID, EndT, cycle", "数值", "PARTIAL", "", 0, "", "★ 同上命名/描述错位，实测前先验证方向"),
    ("StockSectionalOrderBuyVol", "行情", "股票", "实时", "截至时点的累计委买量（挂单）",
     "sysparam.StockID, EndT, cycle", "数值", "PARTIAL", "", 0, "", "Level-1 快照，盘口易失真"),
    ("StockSectionalOrderSaleVol", "行情", "股票", "实时", "截至时点的累计委卖量（挂单）",
     "sysparam.StockID, EndT, cycle", "数值", "PARTIAL", "", 0, "", "同上"),
    ("StockSectionalOrderBSR", "行情", "股票", "实时", "截至时点的累计委比",
     "sysparam.StockID, EndT, cycle", "数值", "PARTIAL", "", 0, "", "同上"),
    ("StockOpenAuctionVol", "行情", "股票", "实时", "开盘集合竞价成交量",
     "sysparam.StockID, EndT", "数值", "PARTIAL", "", 0, "", "仅股票"),
    ("StockOpenAuctionCjbs", "行情", "股票", "实时", "开盘集合竞价成交笔数",
     "sysparam.StockID, EndT", "数值", "PARTIAL", "", 0, "", "仅股票"),
    ("StockSectionOpenInterest", "期货期权", "期货", "实时", "当天截至时点的持仓量",
     "sysparam.StockID, EndT, cycle", "数值", "NO", "", 0, "", "仅期货/期权有效"),

    # ---- 极值与事件定位 ----
    ("StockHighDate", "派生指标", "股票", "区间", "区间最高价发生的日期",
     "sysparam.StockID, BegT, EndT, Cycle", "日期", "NO", "", 0, "", "用于「N 日新高」类特征"),
    ("StockHighDate2", "派生指标", "股票", "日频", "N 日内最高价发生的日期",
     "sysparam.StockID, N, CurrentDate, Cycle", "日期", "NO", "", 0, "", "比 StockHighDate 更省事"),
    ("StockLowDate", "派生指标", "股票", "区间", "区间最低价发生的日期",
     "sysparam.StockID, BegT, EndT, Cycle", "日期", "NO", "", 0, "", "同上"),
    ("StockLowDate2", "派生指标", "股票", "日频", "N 日内最低价发生的日期",
     "sysparam.StockID, N, CurrentDate, Cycle", "日期", "NO", "", 0, "", "同上"),
    ("StockMaxCloseDate", "派生指标", "股票", "区间", "区间收盘价最高值发生的日期",
     "sysparam.StockID, BegT, EndT, Cycle", "日期", "NO", "", 0, "", "收盘价口径，与最高价不同"),
    ("StockMaxCloseDate2", "派生指标", "股票", "日频", "N 日收盘价最高值发生的日期",
     "sysparam.StockID, N, CurrentDate, Cycle", "日期", "NO", "", 0, "", "同上"),
    ("StockMinCloseDate", "派生指标", "股票", "区间", "区间收盘价最低值发生的日期",
     "sysparam.StockID, BegT, EndT, Cycle", "日期", "NO", "", 0, "", "同上"),
    ("StockMinCloseDate2", "派生指标", "股票", "日频", "N 日收盘价最低值发生的日期",
     "sysparam.StockID, N, CurrentDate, Cycle", "日期", "NO", "", 0, "", "同上"),
    ("StockMaxDownDate2", "派生指标", "股票", "日频", "N 日最大跌幅发生的日期",
     "sysparam.StockID, N, CurrentDate, Cycle", "日期", "NO", "", 0, "", "注意是「日期」不是幅度"),
    ("StockMaxRateDate2", "派生指标", "股票", "日频", "N 日最大涨幅发生的日期",
     "sysparam.StockID, N, CurrentDate, Cycle", "日期", "NO", "", 0, "", "同上"),
    ("StockHighVolDate2", "派生指标", "股票", "日频", "N 日成交量最高值发生的日期",
     "sysparam.StockID, N, CurrentDate, Cycle", "日期", "NO", "", 0, "", "同上"),
    ("StockLowVolDate2", "派生指标", "股票", "日频", "N 日成交量最低值发生的日期",
     "sysparam.StockID, N, CurrentDate, Cycle", "日期", "NO", "", 0, "", "同上"),
    ("StockHighAmountDate2", "派生指标", "股票", "日频", "N 日最高成交金额发生的日期",
     "sysparam.StockID, N, CurrentDate, Cycle", "日期", "NO", "", 0, "", "同上"),
    ("StockLowAmountDate2", "派生指标", "股票", "日频", "N 日最低成交金额发生的日期",
     "sysparam.StockID, N, CurrentDate, Cycle", "日期", "NO", "", 0, "", "同上"),
    ("StockStockPrevClose3", "行情", "股票", "日频", "昨收价（支持复权与复权基准）",
     "sysparam.StockID, EndT, cycle, bRate, RateDay", "数值", "NO", "", 0, "", "算涨跌必备"),

    # ---- 涨跌停与市场行为 ----
    ("TS_Get_StockZDT", "派生指标", "股票", "日频",
     "涨停价/跌停价/封单额/一字板/T 板等涨跌停形态指标",
     "StockID, EndT, DataID", "涨跌停形态指标", "NO", "", 0, "",
     "★ DataID 一次一个，共 14 个；封单额反映情绪但不可跨日简单比较"),
    ("IsBullishLine", "派生指标", "股票", "日频", "当日是否涨（相对昨收）",
     "sysparam.StockID, EndT", "0/1", "NO", "", 0, "", "布尔型，适合做涨跌标签"),
    ("IsBearishLine", "派生指标", "股票", "日频", "当日是否跌（相对昨收）",
     "sysparam.StockID, EndT", "0/1", "NO", "", 0, "", "同上"),
    ("TS_QueryByStockMarketData_day", "选股筛选", "市场", "日频",
     "指定日全市场满足条件的股票（涨停股/跌停股/一字板）",
     "BKName 市场板块, EndT, ConditionExp, TopN", "股票列表", "NO", "", 1,
     "", "★ 服务端条件筛选，一次拿全市场，比逐只循环快得多"),
    ("TS_QueryByStockMarketData_period", "选股筛选", "市场", "区间",
     "区间内涨停天数达 N 的股票", "BKName, BegT, EndT, NDay, TopN",
     "股票列表", "NO", "", 1, "", "可用于「连板梯队」类情绪特征"),
    ("TS_QueryDayListByMarket", "选股筛选", "市场", "日频", "按证券查区间内满足条件的交易日",
     "StockID, BegT, EndT, ConditionExp, TopN", "交易日列表", "NO", "", 1, "", "同上"),

    # ---- 股票基础信息 ----
    ("TS_Get_StockInfo", "元数据", "股票", "截面",
     "股票名称/所属市场/申万一二三级行业/中证行业/停牌状态",
     "StockID, EndT, DataID", "基础档案字段", "PARTIAL", "b", 0,
     None,
     "DataID 一次一个；★ 本项目实际用聚源 FinQuery 取行业，此处为交叉校验"),
    ("TS_Get_StockIDbyName", "元数据", "股票", "截面", "按证券名称查代码",
     "SName, CType 查找方式", "证券代码列表", "NO", "", 1, "", "CType=0 先精确后模糊"),
    ("TS_Get_StockIPOAndList", "元数据", "股票", "截面",
     "IPO 发行价/募资/上市日/中签率等发行要素", "StockID, DataID",
     "发行要素", "YES", "", 0, "", "★ 发布时点即上市日，PIT 友好"),
    ("TS_Get_StockSeasonedIssue", "元数据", "股票", "截面", "增发要素（发行价/数量/募资净额）",
     "StockID, EndT, DataID", "增发要素", "PARTIAL", "", 0, "", "需按 EndT 截断，勿用最新值回填历史"),
    ("ts_get_stockequitystructure", "财务", "股票", "截面",
     "总股本/A 股总股本/已流通 A 股/股东户数/人均持股",
     "StockID, EndT, IfPubDate, DataID", "股本结构", "YES", "", 0, "",
     "★ IfPubDate=0 考虑公布日，做 PIT 必须用 0（默认）"),
    ("ts_get_stocktradinginfo", "行情", "股票", "日频",
     "大宗交易/龙虎榜/融券明细", "StockID, EndT, DataID", "交易明细", "PARTIAL", "", 0, "",
     "龙虎榜对状态归因很有用，但只在异动日出现"),

    # ---- 财务报表 ----
    ("TS_Get_StockBalanceSheet", "财务", "股票", "截面",
     "合并资产负债表全科目（货币资金/存货/商誉/有息负债等）",
     "StockID, RDate 报告期, EndT 截止日, DataType, DataID",
     "单个科目金额", "YES", "", 0, "",
     "★ EndT 截断已披露信息；DataID 一次一个科目，大批量需循环"),
    ("TS_Get_StockIncomeStatement", "财务", "股票", "截面",
     "合并利润表全科目（营收/净利/费用/公允价值变动等）",
     "StockID, RDate, EndT, DataType, DataID", "单个科目金额", "YES", "", 0, "", "同上"),
    ("TS_Get_StockCashFlowStatement", "财务", "股票", "截面",
     "合并现金流量表全科目", "StockID, RDate, EndT, DataType, DataID",
     "单个科目金额", "YES", "", 0, "", "同上"),
    ("TS_Get_StockIncomeStatement_TB", "财务", "股票", "截面", "利润表科目同比（%）",
     "StockID, RDate, EndT, DataID, DataType, ReturnType", "同比增长率", "YES", "", 0, "",
     "工具名 _TB 即同比；比自算更稳"),
    ("TS_Get_StockIncomeStatement_HB", "财务", "股票", "截面", "利润表科目环比（%）",
     "StockID, RDate, EndT, DataID, DataType, ReturnType", "环比增长率", "YES", "", 0, "", "同上"),
    ("TS_Get_StockBalanceSheet_TB", "财务", "股票", "截面", "资产负债表科目同比（%）",
     "StockID, RDate, EndT, DataID, ReturnType", "同比增长率", "YES", "", 0, "", "同上"),
    ("TS_Get_StockBalanceSheet_HB", "财务", "股票", "截面", "资产负债表科目环比（%）",
     "StockID, RDate, EndT, DataID, ReturnType", "环比增长率", "YES", "", 0, "", "同上"),
    ("TS_Get_StockCashFlowStatemen_TB", "财务", "股票", "截面", "现金流量表科目同比（%）",
     "StockID, RDate, EndT, DataID, DataType, ReturnType", "同比增长率", "YES", "", 0, "",
     "★ 工具名拼写缺一个 t（Statemen），调用时别写对"),
    ("TS_Get_StockCashFlowStatemen_HB", "财务", "股票", "截面", "现金流量表科目环比（%）",
     "StockID, RDate, EndT, DataID, DataType, ReturnType", "环比增长率", "YES", "", 0, "", "同上拼写问题"),

    # ---- 财务分析指标 ----
    ("TS_Get_StockKeyFinancialMetrics", "财务", "股票", "截面",
     "每股收益/扣非 EPS/平均 ROE/每股经营现金流", "StockID, RDate, EndT, DataID",
     "每股与回报指标", "YES", "", 0, "", "DataID 一次一个"),
    ("TS_Get_PerShareIndicators", "财务", "股票", "截面",
     "每股净资产/每股营收/每股股利/每股 EBITDA 等每股指标",
     "StockID, RDate, DataID", "每股指标", "YES", "", 0, "", "同上"),
    ("TS_Get_ProfitAbilityIndicators", "财务", "股票", "截面",
     "盈利能力（ROE/ROA/毛利率/净利率/营业利润率等）", "StockID, RDate, DataID",
     "盈利比率", "YES", "", 0, "", "同上"),
    ("TS_Get_OperatingIndicators", "财务", "股票", "截面",
     "经营能力（存货/应收/应付周转率与天数、营业周期）", "StockID, RDate, DataID",
     "周转指标", "YES", "", 0, "", "同上"),
    ("TS_Get_SolvencyIndicators", "财务", "股票", "截面",
     "偿债能力（流动/速动比率、资产负债率、利息保障倍数）", "StockID, RDate, DataID",
     "偿债比率", "YES", "", 0, "", "同上"),
    ("TS_Get_GrowthIndicators", "财务", "股票", "截面",
     "成长能力（营收/营业利润/净利润/扣非净利润增长率）", "StockID, RDate, DataID",
     "增长率", "YES", "", 0, "", "同上"),
    ("TS_Get_CashflowIndicators", "财务", "股票", "截面",
     "现金流质量（销售现金比率、现金净利润比率、债务保障率）", "StockID, RDate, DataID",
     "现金流比率", "YES", "", 0, "", "同上"),
    ("TS_Get_InvIncomeIndicators", "财务", "股票", "截面",
     "股东回报（股利支付率、股利保障倍数、可持续增长率）", "StockID, RDate, DataID",
     "回报指标", "YES", "", 0, "", "同上"),
    ("TS_Get_ValuationIndicators", "财务", "股票", "截面",
     "估值衍生（EBITDA/EV/ROIC/自由现金流 FCFF）", "StockID, RDate, DataID",
     "企业价值指标", "YES", "", 0, "", "★ FCFF 可直接做估值特征，无需自算"),
    ("TS_Get_CapitalStructureIndicators", "财务", "股票", "截面",
     "资本结构（产权比率、权益乘数、长期负债比例）", "StockID, RDate, DataID",
     "资本结构比率", "YES", "", 0, "", "同上"),
    ("TS_Get_StockEarningsExpress", "财务", "股票", "截面", "业绩快报数据",
     "StockID, RDate, DataID", "快报指标", "YES", "", 0, "", "快报早于正式年报，是重要的早期信号"),
    ("TS_Get_StockEarningsForecast", "财务", "股票", "截面", "业绩预告/预警",
     "StockID, RDate, DataID", "预告指标", "PARTIAL", "", 0, "",
     "★ 预警内容是文本，注意编码；预告有修正公告，取最新可能引入未来信息"),

    # ---- 分红与事件 ----
    ("TS_Get_StockDividend", "财务", "股票", "截面",
     "报告期分红（分红总额、送股比、转增比、分红基数）", "StockID, RDate, DataID",
     "分红要素", "YES", "", 0, "", "★ 必须配 TS_Get_StockEventDate 的除权除息日做 PIT"),
    ("TS_Get_StockDividend_Range", "财务", "股票", "截面", "区间累计分红",
     "StockID, BeginRDate, EndRDate, DataID", "区间分红", "YES", "", 0, "", "同上"),
    ("fenhong", "财务", "股票", "截面", "证券历史全部分红送股", "stockid",
     "分红送股全历史", "YES", "", 0, "", "一次性给全历史，取分红序列最省事"),
    ("TS_Get_StockEventDate", "日历", "股票", "截面",
     "分红/增发/融资融券/龙虎榜/股本结构等事件的具体日期",
     "StockID, EndT, EventID", "事件日期", "YES", "", 1, "",
     "★ EventID 0~16 共 17 类；做 PIT 必须用 EndT 截断「已发生」的事件"),
    ("TS_Get_StockEventDateList", "日历", "股票", "区间", "区间内的事件日期列表",
     "StockID, BegT, EndT, EventID", "事件日期列表", "YES", "", 1, "", "同上"),

    # ---- 股东与机构 ----
    ("TS_Get_StockShareholders", "财务", "股票", "截面",
     "十大股东 / 十大流通股东 / 控股股东", "StockID, RDate, DataID",
     "股东名单", "YES", "", 1, "", "★ 持股有滞后，PIT 用 RDate + 披露日推算"),
    ("TS_Get_StockInstitutionHold", "财务", "股票", "截面",
     "机构持股（基金/保险/社保/QFII 等分类的家数与市值）",
     "StockID, RDate, InstitutionType, DataID", "机构持股统计", "YES", "", 1, "",
     "InstitutionType -1=所有机构，否则按类别"),
    ("TS_Get_StockShareholderTrade", "资金", "股票", "区间",
     "区间内高管/大股东增减持金额、数量、均价", "StockID, BegT, EndT, DataID",
     "增减持统计", "YES", "", 0, "",
     "★ 重要股东动向，是硬伤类信号的首选数据源"),

    # ---- 资金与两融 ----
    ("TS_Get_StockHSGHolding", "资金", "股票", "日频",
     "沪深港通持股明细（A 股=北向，港股=南向）", "StockID, EndT, DataID",
     "持股数/市值/占比/净增", "PARTIAL", "", 0, "",
     "★ 北向持股每日更新，是外资情绪的直接口径"),
    ("TS_Get_StockHSGTrade", "资金", "市场", "日频",
     "沪深港通通道成交与前 N 大活跃股", "BKID 通道, EndT, TopN, DataID",
     "通道买卖额/净买入/活跃股", "PARTIAL", "", 1, "",
     "BKID：HG000001 沪股通、HG000004 深股通、HG000002/4 陆股通"),
    ("TS_Get_StockMarginTradeMarket", "资金", "市场", "日频",
     "融资融券市场余额（融资余额/融券余量/两融余额）",
     "IndexID 市场, EndT, DataID", "市场两融统计", "NO", "", 1, "",
     "市场级，非个股级；杠杆情绪的高频代理"),

    # ---- 指数 ----
    ("TS_Get_IndexQuotes_Daily", "指数", "指数", "日频", "沪深指数日线 OHLCV",
     "StockID, EndT, Cycle, DataID", "单指标数值", "NO", "", 0,
     None,
     "★ 前缀 SH/SZ；一次一个 DataID，要自己拼成一行"),
    ("TS_Get_IndexQuotes_HQ", "指数", "指数", "分钟", "沪深指数分钟 K 线",
     "StockID, EndT, Cycle, DataID", "单指标数值", "NO", "", 1, "", "同上"),
    ("TS_Get_IndexQuotes_L1", "指数", "指数", "实时", "沪深指数 L1 快照",
     "StockID, EndT, DataID", "最新价等", "NO", "", 1, "", "同上"),
    ("TS_Get_IndexQuotes_RD", "指数", "指数", "实时", "沪深指数交易所最新推送",
     "IndexID, DataID", "最新价等", "NO", "", 1, "", "仅最新一帧"),
    ("TS_Get_IndexSWQuotes_Daily", "指数", "指数", "日频", "申万行业指数日线",
     "StockID(SW 前缀), EndT, Cycle, DataID", "单指标数值", "NO", "", 1, "",
     "申万指数前缀是 SW，与沪深的 SH/SZ 不同"),
    ("TS_Get_IndexSWQuotes_HQ", "指数", "指数", "分钟", "申万行业指数分钟线",
     "StockID, EndT, Cycle, DataID", "单指标数值", "NO", "", 1, "", "同上"),
    ("TS_Get_IndexSWQuotes_L1", "指数", "指数", "实时", "申万行业指数 L1 快照",
     "StockID, EndT, DataID", "最新价等", "NO", "", 1, "", "同上"),
    ("TS_Get_IndexSWQuotes_RD", "指数", "指数", "实时", "申万行业指数交易所最新推送",
     "IndexID, DataID", "最新价等", "NO", "", 1, "", "同上"),
    ("TS_Get_IndexInfo", "元数据", "指数", "截面",
     "指数基本信息（名称/类型/样本数/基日/加权方式）", "IndexID, DataID",
     "指数档案", "NO", "", 1, "", "一次一个 DataID"),
    ("TS_GetIndexBase", "元数据", "指数", "截面", "指数成立日期/基点/币种",
     "IndexID", "指数基准", "NO", "", 1, "", "多指数用半角逗号分隔"),
    ("TS_Get_IndexValuation", "指数", "指数", "截面",
     "指数估值（PE/PB/PS/PCF，可选总股本加权或中位数）",
     "IndexID, EndT, DataType, CalcType, SampleRange, DataID", "估值倍数",
     "PARTIAL", "", 1, "", "★ 支持 SH/SZ/SW 三种前缀，是取指数估值最直接的方式"),
    ("TS_Get_ReturnAndRisk", "指数", "指数", "区间",
     "指数区间收益风险（年化收益/波动/最大回撤/夏普）",
     "IndexID, BegT, EndT, RightType, Rf", "风险收益指标", "NO", "", 1, "",
     "RightType 加权方式会显著改变结果，需与权重口径一致"),
    ("TS_Get_IndexDividend", "指数", "指数", "日频", "指数已实现分红与股息率（全收益法/股息点法）",
     "IndexID, Endt, DataID", "分红点位/股息率", "YES", "", 1, "",
     "★ 指数股息率是全 A 估值分位的重要输入"),
    ("TS_Get_IndexDividend_Range", "指数", "指数", "区间", "区间已实现分红",
     "IndexID, Begt, Endt, DataID", "区间分红", "YES", "", 1, "", "同上"),
    ("TS_Get_IndexOFStock", "元数据", "股票", "截面", "按股票查所属指数",
     "StockID, EndT", "指数代码列表", "NO", "", 1, "", "反查口径：股票 → 指数"),
    ("TS_ReportOfAll_SWIndex", "财务", "指数", "截面",
     "申万行业指数财务指标（ROE/毛利/周转/负债等，600+ 个指标 ID）",
     "IndexID, InfoID, Rdate", "行业财务指标", "PARTIAL", "", 1, "",
     "★ 只支持申万一二级；InfoID 编号庞大，需查工具描述对照"),
    ("TS_Get_IndexCompZDT", "指数", "指数", "日频", "指数成分股涨跌停统计（涨停数/封板率/连板梯队）",
     "IndexID, EndT, DataID", "涨跌停统计", "NO", "", 1, "",
     "★ 市场情绪的高频代理，比逐只统计快得多"),
    ("TS_Get_IndexCompZDT_SW", "指数", "指数", "日频", "申万指数成分股涨跌停统计",
     "IndexID(SW), EndT, DataID", "涨跌停统计", "NO", "", 1, "", "同上"),
    ("TS_Get_IndexSwIndustryCompWeight", "指数", "指数", "截面", "申万行业指数成分股权重",
     "IndexID, EndT, DataID", "权重列表", "PARTIAL", "", 1, "", "做行业中性化需要"),

    # ---- 行业分类 ----
    ("TS_GetIndustryCodeList", "行业分类", "市场", "截面", "行业编码列表（一级/二级/全部）",
     "EndT, IndustryType", "行业编码与名称", "NO", "", 1, "",
     "行业分类体系的底表"),
    ("TS_GetIndustryIndexList", "行业分类", "市场", "截面", "行业指数列表",
     "EndT, IndustryType", "行业指数代码与名称", "NO", "", 1, "", "同上"),
    ("TS_GetIndustryOFStock", "行业分类", "股票", "截面", "按股票查所属申万行业编码",
     "StockID, EndT", "行业编码与名称", "NO", "", 0,
     None, "本项目实际用聚源 FinQuery 取行业分类，此处仅登记未调用"),
    ("TS_GetIndustryIndexOFStock", "行业分类", "股票", "截面", "按股票查所属申万行业指数",
     "StockID, EndT, IndustryType", "行业指数代码与名称", "NO", "", 1, "", "比编码版更直接"),
    ("TS_IndustryLVToIndustryLV2", "行业分类", "市场", "截面", "按一级行业编码查下属二级编码",
     "IndustryLVIDLV1, EndT", "二级行业列表", "NO", "", 1, "", "行业层级下钻"),
    ("TS_IndexIDLV1ToLV2", "行业分类", "指数", "截面", "按一级行业指数查下属二级指数",
     "IndexIDLV1, EndT", "二级行业指数", "NO", "", 1, "", "同上"),
    ("TS_IndexIDLV2ToLV1", "行业分类", "指数", "截面", "按二级行业指数查所属一级",
     "IndexIDLV2, EndT", "一级行业指数", "NO", "", 1, "", "层级上卷"),
    ("TS_IndustryToIndexID", "行业分类", "指数", "截面", "行业编码 → 行业指数",
     "IndustryID, EndT", "行业指数", "NO", "", 1, "", "编码与指数的桥接表"),
    ("TS_Get_StockList", "元数据", "市场", "截面",
     "市场板块/指数的成分股列表（A股/上证A股/科创板/沪深300 等）",
     "IndexID 市场或指数代码, EndT", "成分股列表", "NO", "", 1, "",
     "★ 建股票池首选；本项目用 gangtise block_constituents 取的沪深300"),
    ("TS_Get_StockList_SW", "元数据", "市场", "截面", "申万行业指数的成分股列表",
     "IndexID(SW), EndT", "成分股列表", "NO", "", 1, "", "做行业内横截面时必备"),

    # ---- 基金 ----
    ("TS_Get_FundNAV", "基金", "基金", "日频", "基金单位净值/累计净值/净值增长率",
     "FundID(OF 前缀), EndT, DataID", "净值", "YES", "", 0, "",
     "★ OF 是开放式基金前缀，与场内 ETF 的 SH/SZ 不同"),
    ("TS_Get_FundQuotes_Daily", "基金", "基金", "日频", "场内 ETF/LOF 日线行情",
     "StockID(SH/SZ), EndT, Cycle, Rate, DataID", "行情字段", "NO", "", 1, "",
     "场内外基金代码前缀不同，取错会返回空"),
    ("TS_Get_FundShares", "基金", "基金", "日频", "基金份额总额",
     "FundID, EndT, DataID", "份额数", "YES", "", 0, "", "份额变动是申赎压力的直接口径"),
    ("TS_Get_FundFinancialMetrics", "基金", "基金", "截面",
     "基金财务指标（本期利润、净值增长率、期末份额净值）", "FundID, RDate, DataID",
     "基金业绩指标", "YES", "", 0, "", "同上"),
    ("TS_Get_FundHoldingDetails", "基金", "基金", "截面",
     "基金持仓明细（持股/持债/持基/可转债/贵金属/期货）",
     "FundID, RDate, DataID, TOPN", "持仓列表", "YES", "", 0, "",
     "★ TOPN=-1 返回全部；季度披露，有滞后"),
    ("TS_Get_FundIndustryAllocation", "基金", "基金", "截面", "基金行业配置与集中度",
     "FundID, RDate, DataID", "行业分布", "YES", "", 0, "", "同上"),
    ("TS_Get_FundAssetAllocation", "基金", "基金", "截面", "基金资产配置（权益/固收/基金市值占比）",
     "FundID, RDate, DataID", "配置比例", "YES", "", 0, "", "同上"),
    ("TS_Get_FundBondAllocation", "基金", "基金", "截面", "债券配置与集中度",
     "FundID, RDate, DataID", "债券分布", "YES", "", 0, "", "同上"),
    ("TS_Get_FundBalanceSheet", "基金", "基金", "截面", "基金资产负债表全科目",
     "FundID, RDate, DataID", "科目金额", "YES", "", 0, "", "科目 ID 众多"),
    ("TS_Get_FundIncomeStatement", "基金", "基金", "截面", "基金利润表全科目",
     "FundID, RDate, DataID", "科目金额", "YES", "", 0, "", "同上"),
    ("TS_Get_FundHolderStructure", "基金", "基金", "截面",
     "持有人结构（户数/机构与个人占比/前 N 大持有人集中度）", "FundID, Rdate, DataID",
     "持有人统计", "YES", "", 0, "", "机构占比高意味着赎回冲击大"),
    ("TS_Get_FundMajorHolder", "基金", "基金", "截面", "基金主要持有人名单",
     "FundID, Rdate, TopN, DataID", "持有人列表", "YES", "", 0, "", "同上"),
    ("TS_Get_FundTrade", "基金", "基金", "截面", "累计买入/卖出前 20 股票明细",
     "FundID, Rdate, TopN, BSType, DataID", "交易明细", "YES", "", 0, "", "同上"),
    ("TS_Get_FundMgrSubRedemption", "基金", "基金", "截面", "基金申购赎回份额",
     "FundID, Rdate, DataID", "申赎份额", "YES", "", 0, "", "净申赎是资金流向的直接证据"),
    ("TS_Get_FundMgrShareChangeDetail", "基金", "基金", "截面", "基金管理人自身交易份额",
     "FundID, RDate, TradeType, DataID", "管理人交易", "YES", "", 0, "", "同上"),
    ("TS_Get_FundStockHoldingAndTrading", "基金", "股票", "截面",
     "基金对某只个股的持股与买卖明细", "FundID, StockID, Rdate, DataID",
     "个股持仓变动", "YES", "", 0, "", "反向查「谁在买这只票」"),
    ("TS_Get_FundRiskandReturn", "基金", "基金", "区间",
     "基金区间风险收益（收益率/基准/超额/β/跟踪误差/信息比率/胜率）",
     "FundID, BegT, EndT, DataID", "风险收益指标", "NO", "", 0, "", "基于复合基准"),
    ("TS_Get_FundDeviation", "基金", "基金", "截面",
     "基金业绩偏离（基准覆盖率/主动比率/久期/行业偏离度/HHI）",
     "FundID, RDate, DataID", "偏离指标", "PARTIAL", "", 0, "", "同上"),
    ("TS_Get_FundAvgRemainTerm", "基金", "基金", "截面", "投资组合平均剩余期限及分布",
     "FundID, Rdate, DataID", "久期分布", "YES", "", 0, "", "债基久期风险的直接口径"),
    ("TS_Get_FundBKList", "元数据", "基金", "截面",
     "基金市场板块（类型/风格/交易方式/管理人）", "BKName",
     "基金分类列表", "NO", "", 1, "", "做基金筛选的底表"),
    ("TS_Get_FundETFCrInfo", "基金", "基金", "截面", "ETF 申赎基本信息（最小申赎单位/现金替代比例）",
     "FundID, Endt, DataID", "申赎参数", "NO", "", 0, "", "仅 ETF"),
    ("TS_Get_FundETFCrBasket", "基金", "基金", "截面", "ETF 申购赎回成分股",
     "FundID, Endt, TopN, DataID", "申赎篮子", "NO", "", 0, "", "同上"),

    # ---- 债券 ----
    ("TS_Get_BondInfo", "债券", "债券", "截面",
     "债券基本信息（发行额/票面利率/付息方式/到期日/正股代码）", "BondID, DataID",
     "债券档案", "YES", "", 0, "", "SH/SZ 前缀；DataID 一次一个"),
    ("TS_Get_BondIndicator", "债券", "债券", "截面",
     "债券付息与折算指标（计息天数/上下个付息日/标准券折算率/评级）",
     "BondID, Endt, DataID", "债券要素", "PARTIAL", "", 0, "", "同上"),
    ("TS_Get_BondConvIndicator", "债券", "债券", "截面",
     "可转债指标（转股价/纯债溢价/转股溢价率/回售触发价/是否强赎）",
     "BondID, Endt, DataID", "可转债指标", "YES", "", 0, "",
     "★ 可转债强赎信号是重要的状态线索；DataID 约 65 个"),
    ("TS_Get_BondConvIndicator_Range", "债券", "债券", "区间",
     "可转债区间指标（区间转股/回售/赎回数量、正股年化波动率）",
     "BondID, Begt, Endt, DataID", "区间统计", "YES", "", 0, "", "同上"),

    # ---- 期货与期权 ----
    ("TS_Get_FutureInfo", "期货期权", "期货", "截面",
     "期货合约参数（乘数/涨跌停/保证金率/手续费/交割日/主力连续代码）",
     "FutureID, Endt, DataID", "合约参数", "NO", "", 0, "",
     "★ 主力连续代码在这里取，做连续合约拼接的关键"),
    ("TS_Get_FutureTrade", "期货期权", "期货", "日频", "期货结算会员成交持仓排名",
     "FutureID, Endt, TOPN, DataID", "会员排名", "PARTIAL", "", 0, "", "持仓集中度是商品情绪口径"),
    ("TS_Get_FutureCMTradePos", "期货期权", "期货", "日频", "期货前 N 名机构成交量与持仓占比",
     "FutureID, Endt, TOPN, DataID", "机构持仓", "PARTIAL", "", 0, "", "同上"),
    ("TS_Get_OptionInfo", "期货期权", "期权", "截面",
     "期权合约信息（行权价/合约单位/虚实值/到期天数/保证金/状态）",
     "OptionID, Endt, DataID", "期权合约要素", "NO", "", 0, "",
     "★ OP + 8 位交易代码；ETF 期权与商品期权 DataID 支持范围不同"),
    ("TS_Get_OptionQuotes_Daily", "期货期权", "期权", "日频", "期权日线行情",
     "StockID(OP), EndT, Cycle, DataID", "行情字段", "NO", "", 0, "", "同上"),
    ("TS_Get_OptionGreeks", "期货期权", "期权", "日频",
     "期权希腊字母（Delta/Gamma/Rho/Theta/Vega）", "OptionID, Endt, Cycle, Method, Rate, Std, Rf, DataID",
     "Greeks", "PARTIAL", "", 0, "", "★ 波动率与利率须自行传入，非源端给定"),
    ("TS_Get_OptionTrade", "期货期权", "期权", "日频",
     "期权合约列表与每日最活跃/持仓最大合约", "OPUnderlyID, Endt, DataID",
     "合约列表", "NO", "", 0, "", "标的可以是 ETF 代码或期货合约"),
    ("StockPreSettlement3", "期货期权", "期货", "日频", "指定日期的前结算价",
     "sysparam.StockID, EndT", "数值", "NO", "", 0, "", "仅期货/期权有效"),
    ("stockSettlement3", "期货期权", "期货", "日频", "指定日期的结算价",
     "sysparam.StockID, EndT", "数值", "NO", "", 0, "", "同上"),
    ("stockopeninterestsum3", "期货期权", "期货", "日频", "指定时间截至的持仓量（紧凑版）",
     "sysparam.StockID, EndT, cycle", "数值", "NO", "", 0, "", "同上"),

    # ---- 日历与元数据 ----
    ("TS_Get_Nday", "日历", "市场", "日频", "往前推 N 个交易日（返回单个日期）",
     "StockID, EndT, Cycle, N", "日期", "NO", "", 1, "",
     "★ SH000001 代表 A 股市场交易日序列；本项目的 dim_calendar 就是用它反推的"),
    ("TS_Get_NdayList", "日历", "市场", "日频", "往前推 N 个交易日序列（返回列表）",
     "StockID, EndT, Cycle, N", "日期列表", "NO", "", 1, "",
     "★ 取交易日历首选，比自己猜节假日可靠"),
    ("TS_Get_NReportDate", "日历", "股票", "截面", "往前推第 N 个报告期（返回单个）",
     "StockID, EndT, IfPubDate, ReportType, N", "报告期", "YES", "", 1, "",
     "★ IfPubDate=0 考虑公布日，做 PIT 的关键开关"),
    ("TS_Get_NReportDateList", "日历", "股票", "截面", "往前推 N 个报告期序列",
     "StockID, EndT, IfPubDate, ReportType, N", "报告期列表", "YES", "", 1, "", "同上"),
    ("TS_Get_FuncList", "元数据", "市场", "截面", "按资产类型/功能类型列出全部可用接口",
     "AssetType, FuncType", "接口清单", "NO", "", 1, "",
     "★ 不知道有什么工具时的兜底查询入口"),
]

# ════════════════════════════════════════════════════════════
# 聚源 JY —— 自然语言提问型，聚合度高
# ════════════════════════════════════════════════════════════
JY: list[tuple] = [
    ("FinQuery", "财务", "全市场", "区间",
     "★ 结构化金融数据查询（行情/财务/估值/指数/股东等），自然语言提问",
     "query 自然语言；标的 >20 个须分批，时间跨度大须分段",
     "数据表格（非叙事）", "PARTIAL", "", 1,
     "dim_instrument 的申万一二三级行业分类（分 4 批取 150 只股票）",
     "★ 不能用于「筛选取 TopN」，那是 SmartStockSelection 的事；"
     "一次拉太多会超时或被截断，务必按标的/时间分段"),
    ("SmartStockSelection", "选股筛选", "股票", "截面",
     "★ 多维条件筛选股票（财务/行情/技术/行业/概念），返回命中名单",
     "query 自然语言；topk 控制条数（-1 表示全部）",
     "排序后的股票列表 + 指标数据", "PARTIAL", "", 1,
     "", "★ 与 FinQuery 的区别：这是「筛选」，FinQuery 是「查明细」；"
     "topk 未指定时行为不同于 -1"),
    ("SmartFundSelection", "选股筛选", "基金", "截面",
     "多维条件筛选基金候选名单（业绩/风险/持仓/类型）", "query, topk",
     "基金候选清单", "PARTIAL", "", 1, "", "不返回单只基金详情"),
    ("SmartFundManagerSelection", "选股筛选", "基金", "截面",
     "筛选基金经理（管理规模/业绩/风格）", "query, topk",
     "基金经理候选清单", "PARTIAL", "", 1, "", "不返回单个经理详情"),
    ("MacroIndustryData", "宏观", "宏观", "区间",
     "★ 宏观与行业经济指标时序（GDP/CPI/PMI/社融/利率/产量/销量等）",
     "query 自然语言；indicator_ids 时取数（≤10 个一批）",
     "时序数值", "PARTIAL", "", 1,
     "ods.macro_indicator 的 15 个指标 / 1,508 行",
     "★ 只传 keyword 时免费检索元信息，带 indicator_ids 取数才收费；"
     "★ 无「实际发布日期」字段，发布日须自行按规则推算（本项目记 statutory_rule）"),
    ("FinancialResearchReport", "研报", "全市场", "截面",
     "券商研报内容检索（分析师观点/行业判断/公司发展史）", "query 自然语言",
     "研报文本片段（非结构化）", "PARTIAL", "", 1,
     "ods_news 的 research 通道 66 条",
     "★ 返回叙事性内容，不能当结构化数据入库；"
     "研报属 RESTRICTED 分级，二次分发受限"),
    ("AnnouncementData", "公告", "全市场", "截面",
     "上市公司/公募基金公告原文检索（财报/重大事项/问询函/分红等）",
     "query 自然语言", "公告原文片段", "PARTIAL", "", 1, "",
     "★ 原文型，需自行抽取结构化字段；公告有明确披露时点，是 PIT 友好的源"),
    ("NewsDataQuery", "资讯舆情", "全市场", "区间",
     "财经资讯与舆情检索（市场动态/公司动态/政策快讯，2021-01 至今）",
     "query 自然语言", "资讯摘要/事件片段", "PARTIAL", "", 1,
     "ods_news 的 news 通道 1,094 条",
     "★ 返回 url 全空（源未带），做溯源需另找途径"),
    ("IcEnterpriseDataQuery", "工商", "全市场", "截面",
     "工商主体深度档案与合规风控（股东/担保/失信/被执行/税收违法/司法涉诉）",
     "query 自然语言（给企业全称或统一社会信用代码）",
     "工商档案数据表", "PARTIAL", "", 1, "",
     "★ 覆盖 A股/港股/非上市企业；不适合金融标的的行情财务查询"),
]

# ════════════════════════════════════════════════════════════
# gangtise —— 业务语义命名，批量导出能力最强
# ════════════════════════════════════════════════════════════
GANGTISE: list[tuple] = [
    # ---- 行情与截面 ----
    ("quote", "行情", "股票", "日频",
     "★ 日K/分钟K/截面快照行情，支持全市场 cn/hk/us、复权、日期区间",
     "securities（逗号分隔或 .csv）；data_type=daily/minute/snap；adjust_mode",
     "CSV 行数上限 5000/10000", "PARTIAL", 1, 1,
     "ods.market_bar 全部 119,490 行（分 5 批 × 4 时间片，取 165 标的）",
     "★ CSV 下载链接**有效期约 1 天**，必须及时下载落盘；"
     "★ 不支持全市场 + 分钟线；一次传标的数别过多，分批最稳"),
    ("valuation", "财务", "股票", "日频", "估值指标（PE/PB/PS/PEG/PCF）及历史分位",
     "securities, start_date, end_date", "CSV", "NO", 1, 1, "",
     "带历史分位，做估值择时直接可用"),
    ("security", "元数据", "全市场", "截面", "证券代码解析与搜索（名称/简称/拼音/代码）",
     "keyword, category, top", "证券列表", "NO", "", 0, "",
     "标的对不上时的第一排查工具"),
    ("screener", "选股筛选", "股票", "截面",
     "条件选股（表达式 + 三个 action：run/resolve_indicator/resolve_universe）",
     "expression, universe, indicators, trade_date, report_date",
     "CSV", "PARTIAL", 1, 1, "",
     "★ 歧义时返回 blocked 并给候选，先 resolve_* 确认再 run；"
     "文本 contains 须给字符串加引号"),
    ("block_constituents", "元数据", "股票", "截面",
     "按板块关键词或板块 ID 取成分股列表", "keyword 或 sector_id, top",
     "CSV", "NO", 1, 1,
     "hs300_constituents.csv（300 只沪深300 成分股，股票池来源）",
     "keyword 搜索只返回匹配项，不是全量板块目录；top 上限 10"),
    ("concept", "元数据", "股票", "截面",
     "题材指数画像 + 成分股（定义/投资逻辑/空间/竞争格局）", "concepts, query_type, top",
     "Markdown 文本", "NO", "", 1, "", "纯字母数字视为 ID，否则按名称搜索"),
    ("fund_flow", "资金", "股票", "日频",
     "A 股日资金流向（超大单/大单/中单/小单及主力净流入）",
     "securities 或 all_market；start_date, end_date, field_list",
     "CSV（上限 10000 行）", "PARTIAL", 1, 1,
     "ods_fund_flow_daily 的 9,750 行（分 3 批 × 150 只 × 3 个月）",
     "★ 「总净流入」字段源端未计算，恒为 0，只能用分单档字段；仅历史数据，无实时"),

    # ---- 财务 ----
    ("financial", "财务", "股票", "截面",
     "三大报表（利润表/资产负债表/现金流量表），Q1-Q4、累计/单季",
     "securities, table_type, period, granularity, field_list, fiscal_year",
     "CSV", "YES", 1, 1, "",
     "★ 粒度口径要对齐：accumulated=累计（默认），quarterly=单季"),
    ("company_indicator", "财务", "股票", "截面",
     "公司指标大全（行情/三大报表科目/财务比率/分红/盈利预测/公司属性）",
     "securities, indicator_codes, start_date, end_date",
     "CSV", "PARTIAL", 1, 1, "",
     "★ 仅 keyword 时免费检索；带 indicator_codes + securities 才取数（收费）；"
     "财报截面日期须传报告期季度末，如 2026-03-31"),
    ("main_business", "财务", "股票", "截面", "主营构成（按产品/行业/地区拆分）",
     "securities, breakdown, start_date, end_date, period",
     "CSV", "YES", 1, 1, "", "只支持 Q2 中报 / Q4 年报"),
    ("earning_forecast", "财务", "股票", "截面", "券商一致预期盈利预测",
     "securities, consensus_list, start_date, end_date", "CSV", "YES", 1, 1, "",
     "★ 与 company_indicator 的盈利预测是**不同接口**，勿混用"),
    ("management_discuss", "财务", "股票", "截面",
     "管理层讨论与分析（MD&A）正文/业绩会口径",
     "securities, report_date, discuss_type, discussion_dimension", "文本", "PARTIAL", "", 1, "",
     "按「报告期 + 证券 + 讨论维度」取，维度写不对会返回空"),

    # ---- 资金/股东/公告 ----
    ("shareholder", "财务", "股票", "截面",
     "股东结构（十大股东 / 十大流通股东）", "securities, holder_type, period, fiscal_year",
     "CSV", "YES", 1, 1, "", "holder_type：top10 / top10Float"),
    ("investment_calendar", "公告", "全市场", "区间",
     "投资日历（路演/调研/策略会/论坛/财报日历）", "kind, securities, start_date, end_date",
     "列表", "YES", "", 1, "", "★ kind 为必填；财报日历区分已发布/未发布"),
    ("announcement", "公告", "全市场", "区间",
     "A 股/港股公告索引检索，可选下载全文",
     "securities, keyword, category_list, start_date, end_date, download",
     "列表 + 可下载正文", "YES", "", 1, "",
     "search_type=1 标题 / 2 全文；下载格式 pdf / markdown"),
    ("get_announcement_types", "元数据", "全市场", "截面", "公告分类树（cn / hk）",
     "market", "分类树", "NO", "", 0, "",
     "category_list 取值必须来自这里，别猜"),
    ("security_clue", "研报", "全市场", "区间",
     "证券线索聚合（研报/纪要/公告/观点的相关片段）",
     "securities 或按行业；source 多选；query_mode", "文本片段", "PARTIAL", "", 1, "",
     "多源聚合，取「围绕某标的的公开观点」最快"),
    ("qa", "财务", "股票", "区间",
     "投资者问答（互动平台/电话会议/调研纪要）",
     "securities, source_list, question_category_list, answer_important",
     "问答列表", "PARTIAL", "", 1, "",
     "★ 是「非结构化」但信息密度高的一手材料；answer_important 可筛重要问答"),

    # ---- 研报与观点 ----
    ("report", "研报", "全市场", "区间",
     "国内卖方研报检索（机构/行业/评级/页数/语义标签），可下载 PDF/Markdown",
     "securities, keyword, institutions, rating_list, llm_tag_list, start_date, end_date",
     "列表 + 可下载全文", "PARTIAL", 1, 1, "",
     "★ 研报属 RESTRICTED，落库须走 MinIO + 合规审计通道"),
    ("foreign_report", "研报", "全市场", "区间", "海外/外资研报检索",
     "securities, keyword, institutions, region_list, rating_list", "列表 + 正文",
     "PARTIAL", 1, 1, "", "region_list 取值须来自 get_regions"),
    ("report_image", "研报", "全市场", "区间", "按关键词搜研报中的图片",
     "keyword, source_id, start_date, end_date", "图片列表", "NO", "", 0, "", ""),
    ("official_account", "研报", "全市场", "区间", "金融公众号文章检索",
     "keyword, accounts, industry_list, category_list", "列表 + 正文", "PARTIAL", 1, 1, "",
     "部分来源分类需帕米尔专家纪要权限"),
    ("foreign_opinion", "研报", "全市场", "区间", "外资机构/独立观点",
     "source=institution/independent, securities, institutions", "摘要 + 正文",
     "PARTIAL", 1, 1, "", "institution 下正文 txt/zh；independent 下 HTML"),
    ("opinion", "研报", "全市场", "区间", "国内机构首席观点（列表仅摘要）",
     "securities, industries, chiefs, concepts, llm_tags, download",
     "摘要 + 可下载正文", "PARTIAL", 1, 1, "", "download 按条计积分"),
    ("pamirs_summary", "研报", "全市场", "区间",
     "帕米尔专家纪要（公司/行业分析）", "securities, keyword, industries, market_list",
     "列表 + 原始文件/HTML", "PARTIAL", 1, 1, "",
     "★ 需已购买专家纪要数据库权限；category_list 可选 companyAnalysis/industryAnalysis"),
    ("get_chiefs", "元数据", "全市场", "截面", "首席分析师列表检索",
     "keyword, name, institution, group", "候选 ID 与简介", "NO", "", 1, "", "作为 chiefs 参数的取值来源"),
    ("get_institutions", "元数据", "全市场", "截面",
     "卖方/买方机构列表检索（返回机构 ID）",
     "keyword, category_list", "机构 ID 列表", "NO", "", 1, "",
     "作为 institutions 参数的取值来源"),
    ("get_industries", "元数据", "全市场", "截面", "行业分类与研究领域映射表", "无",
     "映射表", "NO", "", 0, "", "industries 参数的取值来源"),
    ("get_regions", "元数据", "全市场", "截面", "外资研报/观点的地区代码", "无",
     "地区代码列表", "NO", "", 0, "", "region_list 参数的取值来源"),

    # ---- 选题与主题 ----
    ("hot_topic", "资讯舆情", "全市场", "日频",
     "热点话题报告（早报/午报/盘中快报/晚报）含驱动事件/投资逻辑/核心标的",
     "start_date, end_date, category_list, with_related_securities",
     "结构化热点 + 相关证券", "PARTIAL", 1, 1,
     "ods_news 的 hot_topic 通道 1,486 条",
     "★ 服务端仅回溯约 29 天，2026-07/08 无覆盖"),
    ("theme_tracking", "资讯舆情", "全市场", "日频", "按主题 ID/名称追踪题材资讯（晨报/晚报）",
     "theme_id 或 theme_name, date, types", "跟踪内容", "PARTIAL", "", 1, "",
     "名称不唯一时返回候选列表"),
    ("kb", "研报", "全市场", "截面",
     "内部知识库向量检索（研究报告/公告/纪要等）",
     "query, file_types, start_date, end_date, download", "文本片段", "PARTIAL", 1, 1, "",
     "file_types 可选：研究报告/外资研报/内部报告/首席观点/公司公告/会议纪要 等"),
    ("private_cloud", "研报", "全市场", "截面", "个人云盘文件列表 / 按 file_ids 取正文",
     "keyword, file_ids, file_type_list, space_type_list", "文件 + 正文", "PARTIAL", "", 1, "",
     "不含对话/AI 速记/AI 翻译文件夹"),
    ("private_record", "研报", "全市场", "截面",
     "个人录音与转写记录（需账号授权）", "keyword, record_ids, content_types",
     "原文/语音识别/AI 速记", "PARTIAL", "", 1, "", "需账号授权"),
    ("wechat_message", "研报", "全市场", "区间", "微信群消息拉取（需激活群消息助理）",
     "room_name, keyword, wechat_group_id_list, start_time, end_time", "群消息",
     "PARTIAL", "", 1, "", "需已激活群消息助理"),

    # ---- 分析与叙事 ----
    ("stock_one_pager", "研报", "股票", "截面",
     "单只/多只股票「一页纸」投研摘要（基本面要点+催化+观点）",
     "security 或 securities（逗号分隔）", "结构化摘要", "PARTIAL", "", 1, "", ""),
    ("stock_one_line_summary", "研报", "股票", "截面", "个股「一句话总结」批量查询",
     "security 或 securities", "摘要文本", "PARTIAL", "", 1, "",
     "★ 仅 A 股/港股个股；无总结的标的不返回"),
    ("investment_logic", "研报", "股票", "截面",
     "投资逻辑梳理（核心驱动/关键假设/风险点/验证路径）", "security 或 securities",
     "结构化逻辑", "PARTIAL", "", 1, "", ""),
    ("research_outline", "研报", "股票", "截面",
     "深度研究大纲（行业/公司/财务/估值/催化剂章节结构）", "security 或 securities",
     "大纲", "PARTIAL", "", 1, "", "写长篇研报的骨架"),
    ("earnings_review", "研报", "股票", "截面",
     "业绩点评（收入利润拆解、超预期点、管理层表述与展望）", "security, securities, period",
     "点评结构化", "PARTIAL", "", 1, "", "需提供报告期，如 2025q3"),
    ("peer_comparison", "研报", "股票", "截面",
     "同业可比对比（估值/盈利/成长/市场地位）", "security 或 securities", "对比表",
     "PARTIAL", "", 1, "", ""),
    ("viewpoint_debate", "研报", "股票", "截面",
     "正反方辩论式分析（检验观点完备性与潜在反驳）", "viewpoint（≤1000 字）, securities",
     "正反论证", "PARTIAL", "", 1, "", ""),
    ("pdf_parse", "研报", "全市场", "截面",
     "PDF 高精度解析为 Markdown（含图片），submit/result 两段式异步",
     "action=submit, pdf_path → task_id → action=result", "Markdown + 图片 ZIP",
     "NO", "", 0, "", "★ 异步：先 submit 拿 taskId，再 result 取；勿并发重复 submit"),

    # ---- 其他 ----
    ("stockpool", "选股筛选", "股票", "截面", "自选股池列表 / 按 pool_id 取池内成分股",
     "keyword, pool_ids, all_pools", "股票池 + 成分股", "NO", "", 1, "",
     "仅字母数字与逗号时视为 ID 直接 get"),
    ("get_job_result", "元数据", "全市场", "截面", "按 job_id 查询异步附件处理结果",
     "job_id", "处理结果或 status", "NO", "", 0, "",
     "配合 pdf_parse 等异步工具轮询"),
]
# ════════════════════════════════════════════════════════════
# 取数场景手册 —— 「我要 X 数据，该调哪些工具」
# ════════════════════════════════════════════════════════════
PLAYBOOK_HEADERS = [
    "scenario_code", "scenario", "primary_tool", "fallback_tool",
    "output_target", "workflow", "gotchas", "row_scale",
]

PLAYBOOK: list[tuple] = [
    ("quote_daily_bars", "A 股/指数 3 年日线行情（OHLCV + 换手率 + 成交额）",
     "mcp__http-service-gangtise__quote", "mcp__http-service-tinysoft__TS_Get_StockQuotes_Daily",
     "ods.market_bar",
     "① block_constituents 分别取全沪深300、科创50成分 → ② 成分并集与指数主数据分开调用 quote "
     "→ ③ collect_mcp_universe.py 按 4500 行预算分批，股票 adjust_mode=forward，指数 adjust_mode=none "
     "→ ④ 磁盘上没有的标的从 2023-10-09 补历史，已有标的只取水位次日之后 → ⑤ 每次调用后立刻下载 CSV",
     "★ CSV 下载链接有效期约 1 天，取完不下载就等于没取；"
     "★ 单次行数上限约 10000，长历史每批少放标的；增量只有少数交易日，不会顶到上限；"
     "★ 指数用 adjust_mode=none，股票用 forward",
     "沪深300成分 + 科创50成分的并集，外加指数主数据；历史回补多批，日增量少批"),

    ("macro_time_series", "宏观经济指标时序（PMI/CPI/社融/M2/利率等）",
     "mcp__http-service-JY__MacroIndustryData", "mcp__http-service-gangtise__industry_indicator",
     "ods.macro_indicator",
     "① 先用 keyword 检索指标 ID（免费）→ ② 确认口径后用 indicator_ids 拉时序"
     "（≤10 个一批）→ ③ 按 period_end 与 release_date 落盘 CSV → "
     "④ **自行构造 available_at**：统计期结束日 ≠ 发布时刻",
     "★ **源端无「实际发布日期」字段**，只能按发布规律推算；"
     "PMI 实际月末发布而常见「次月 10 日」规则有偏差，最多约 10 天（偏保守，不泄露）；"
     "★ M1 同比 2025-01 起口径变更；★ 部分代码会返回两条冲突记录，必须交叉验证",
     "15 指标 / 1,508 行 / 2023-01-03 ~ 2026-09-30"),

    ("news_sentiment", "财经资讯与舆情（多通道）",
     "mcp__http-service-JY__NewsDataQuery", "mcp__http-service-gangtise__hot_topic",
     "ods_news + ods_news_sentiment",
     "① NewsDataQuery 按关键词/时间范围取资讯 → ② hot_topic 取热点话题报告 → "
     "③ research 取研报片段 → ④ 本地词典法打情绪分并留 matched_terms → ⑤ 落 MySQL",
     "★ hot_topic 服务端**仅回溯约 29 天**，更早的日期取不到；"
     "★ NewsDataQuery 返回的 **url 全空**（源未带），做不了溯源；"
     "★ 情绪打分建议用可解释的词典法而非黑盒模型，便于答辩解释",
     "2,646 条 = news 1094 + hot_topic 1486 + research 66"),

    ("fund_flow_daily", "个股日资金流向",
     "mcp__http-service-gangtise__fund_flow", "mcp__http-service-tinysoft__TS_Get_StockHSGHolding",
     "ods_fund_flow_daily",
     "① fund_flow 按 securities + start_date/end_date 取分单档资金流 → "
     "② 落 CSV → ③ 入库并标注 available_at",
     "★ **「总净流入」字段源端未计算，恒为 0**，只能用超大单/大单/中单/小单分档字段；"
     "★ 仅历史数据，无实时；★ 行数上限 10000/次，3 个月 150 只 = 9750 行接近上限，"
     "须分批（本项目分 3 批）",
     "150 只 × 65 交易日 = 9,750 行 / 3 批"),

    ("industry_classification", "标的的申万一/二/三级行业分类",
     "mcp__http-service-JY__FinQuery", "mcp__http-service-tinysoft__TS_GetIndustryOFStock",
     "dim_instrument",
     "① FinQuery 用自然语言问行业分类，**按 ≤20 个标的分批** → "
     "② 硬编码进 instrument_meta.py → ③ ETL 时与 dim_instrument 合并",
     "★ FinQuery 一次传超过 20 个标的会超时，必须分批；"
     "★ 行业分类会随申万版本调整，需记录采集时点",
     "150 只股票，分 4 批"),

    ("universe_construction", "构建股票池（成分股）",
     "mcp__http-service-gangtise__block_constituents", "mcp__http-service-tinysoft__TS_Get_StockList",
     "raw/hs300_constituents.csv",
     "① block_constituents 用 keyword 分别搜沪深300、科创50 → ② 名单不足时用 sector_id 再取全量成分 "
     "→ ③ 沪深300低于 250 或科创50低于 40 则拒绝把残缺名单当成覆盖合同 → ④ 落 CSV 与 universe_manifest.json",
     "★ keyword 搜索只返回匹配项，top 上限 10，名单不完整时必须用板块 ID 再取一次；"
     "★ 成分会调整，每次采集刷新名单，新进成分从历史起点补日频",
     "沪深300全成分与科创50全成分"),

    ("fundamental_financials", "个股财务报表与财务比率",
     "mcp__http-service-gangtise__financial", "mcp__http-service-tinysoft__TS_Get_StockBalanceSheet",
     "（待建）",
     "① financial 按 securities + table_type 取三大报表 → ② 明确 granularity "
     "(accumulated 累计 / quarterly 单季) → ③ 财务比率用 company_indicator → "
     "④ **按报告期季度末设 start/end_date**",
     "★ granularity 口径必须与下游对齐，accumulated 与 quarterly 混用会算错同比；"
     "★ company_indicator 仅 keyword 时免费，带 indicator_codes 取数才收费；"
     "★ 财报截面日期要传季度末（如 2026-03-31）而非任意日期",
     "本轮未采集"),

    ("point_in_time_safe", "★ 需要严格时点正确性的取数（防前视偏差）",
     "mcp__http-service-tinysoft__TS_Get_NReportDate", "mcp__http-service-tinysoft__TS_Get_StockEventDate",
     "（所有带 PIT 要求的表）",
     "① 财务类一律用 IfPubDate=0（考虑公布日）→ ② 宏观类自行按发布规律构造 "
     "available_at 并**如实标注 release_date_source** → ③ as-of join 左键取"
     "**当日 15:00 收盘**而非 00:00 → ④ 回测特征一律 direction=backward",
     "★ 左键用当日 00:00 会让「发布日当天 09:30 公布」的数据被误判为未发布，"
     "3 年窗口实测少用 25 次更新；★ IfPubDate 默认值随接口而异，务必显式传；"
     "★ 任何「源端没有的发布时刻」都必须登记为推算，不能当作实测",
     "本项目 as-of 重算不一致行数 = 0"),

    ("quality_probe", "数据质量探针（对已入库数据实测）",
     # 这条**不是 MCP 工具**，而是本仓库内的只读探针脚本。
     # 写成路径而不是占位词，读者一眼就知道它不来自 MCP，
     # 也避免被当成「引用了不存在的工具」。
     "LOCAL:deploy/seed/realdata/quality_probes.py", None,
     "ods.data_quality_metric",
     "① 对每个已入库表写只读探针（完整性/一致性/时效性/准确性）→ "
     "② 结果落 stage/quality_probes.tsv → ③ 按 DDL 列序逐字对齐后 INSERT",
     "★ TSV 列序必须与 DDL 列序**逐字一致**，否则报误导性的「列数不匹配」；"
     "★ 探针本身也会有 bug（曾用 JOIN ON value 相等造出假泄露数），"
     "probe 结果异常时先怀疑 probe；★ 违反阈值的项要如实标 is_breached=1 而不是调阈值",
     "19 项探针 / 4 维度 / 1 条诚实 BREACH"),
]

# ════════════════════════════════════════════════════════════
# 入库
# ════════════════════════════════════════════════════════════
SERVER_PREFIX = {
    "tinysoft": "mcp__http-service-tinysoft__",
    "jy": "mcp__http-service-JY__",
    "gangtise": "mcp__http-service-gangtise__",
}
SERVER_DESC = {"tinysoft": "天软", "jy": "聚源", "gangtise": "甘特斯"}

# 显式支持多标的的接口覆盖集。
# 为什么要单列：这些接口的参数说明里写的是「多证券用半角逗号分隔」
# 或「IndexID 指数代码列表」，实际可以一次传多个，
# 但逐条写在 157 行元组里既容易漏、也不好复查，集中列在这里更清楚。
# 判断依据是**工具参数说明原文**，不是推测。
MULTI_SECURITY_TOOLS = {
    "TS_GetIndexBase", "TS_Get_IndexOFStock", "TS_Get_IndustryOFStock",
    "TS_Get_IndustryIndexOFStock", "TS_IndustryLVToIndustryLV2",
    "TS_IndexIDLV1ToLV2", "TS_IndexIDLV2ToLV1", "TS_IndustryToIndexID",
    "TS_ReportOfAll_SWIndex", "TS_Get_ReturnAndRisk",
    "TS_Get_IndexDividend", "TS_Get_IndexDividend_Range",
    "TS_Get_StockQuotes_Daily", "TS_Get_StockInfo",
    "TS_Get_StockShareholders", "TS_Get_StockInstitutionHold",
    "TS_Get_StockDividend_Range", "TS_Get_StockEventDateList",
}


def _esc(v) -> str:
    """转义成 SQL 字面量。

    ★ 用 NULL 关键字而不是 mysql 客户端的 \\N 反斜杠转义：
      \\N 的语义依赖客户端的 sql_mode（NO_BACKSLASH_ESCAPES 下会失效），
      属于「本机碰巧能用」而非「一定对」。NULL 是 SQL 标准，无歧义。
    """
    if v is None or v == "":
        return "NULL"
    return "'" + str(v).replace("\\", "\\\\").replace("'", "''") + "'"


def _flags(raw) -> tuple[int, int]:
    """flags 列有两种写法：字符串 'cb'，或数字 1/0。统一成 (csv, batch)。"""
    if isinstance(raw, int):
        return int(bool(raw)), int(bool(raw))
    s = str(raw)
    return int("c" in s), int("b" in s)


def build_rows() -> list[list]:
    rows: list[list] = []
    demoted = 0
    for srv, lst in (("tinysoft", TINYSOFT), ("jy", JY), ("gangtise", GANGTISE)):
        for (short, grp, asset, gran, purpose, params, returns,
             pit, flags, used, proj, caveat) in lst:
            csv_ok, batch_ok = _flags(flags)
            if short in MULTI_SECURITY_TOOLS:
                batch_ok = 1
            auth = "PAMIRS" if short in ("pamirs_summary", "official_account") else "NONE"
            # ★ 强制不变量：used_in_project=1 必须能说出用它干了什么。
            #   「用过」是一个可被质疑的事实，光打勾不写用途等于没有证据。
            #   这里自动降级为未使用并计数，避免目录自己先失真。
            if used == 1 and not (proj or "").strip():
                used, demoted = 0, demoted + 1
            rows.append([
                SERVER_PREFIX[srv] + short, srv, short, grp, asset, gran,
                purpose, params, returns, pit, csv_ok, batch_ok, auth,
                used, proj or None, caveat or None,
            ])
    if demoted:
        print(f"  ! {demoted} 条「已使用但无用途说明」已自动降级为未使用")
    return rows


def build_playbook() -> list[list]:
    return [[str(x) if x is not None else r"\N" for x in row] for row in PLAYBOOK]


def to_sql(rows: list[list], headers: list[str], table: str,
           key_cols: list[str]) -> str:
    cols = ",".join(f"`{c}`" for c in headers)
    upd = ",".join(f"`{c}`=VALUES(`{c}`)" for c in headers if c not in key_cols)
    parts = [
        f"USE regime;",
        f"DELETE FROM `{table}`;",
    ]
    for r in rows:
        vals = ",".join(_esc(v) for v in r)
        parts.append(
            f"INSERT INTO `{table}` ({cols}) VALUES ({vals}) "
            f"ON DUPLICATE KEY UPDATE {upd};")
    return "\n".join(parts) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--out", default=os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "stage", "mcp_tool_catalog.sql"))
    a = ap.parse_args()

    rows = build_rows()
    pb = build_playbook()

    # 字段数校验：宁可炸掉，也不要静默错位入库
    for r in rows:
        if len(r) != len(CATALOG_HEADERS):
            print(f"!! 目录行字段数 {len(r)} != {len(CATALOG_HEADERS)}：{r[2]}")
            return 1
    for r in pb:
        if len(r) != len(PLAYBOOK_HEADERS):
            print(f"!! 手册行字段数 {len(r)} != {len(PLAYBOOK_HEADERS)}：{r[0]}")
            return 1

    sql = to_sql(rows, CATALOG_HEADERS, "mcp_tool_catalog", ["tool_id"]) + \
        to_sql(pb, PLAYBOOK_HEADERS, "mcp_tool_playbook", ["scenario_code"])

    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(sql)

    print(f"mcp_tool_catalog : {len(rows)} 行")
    for s, n in (("tinysoft", len(TINYSOFT)), ("jy", len(JY)), ("gangtise", len(GANGTISE))):
        print(f"    {s:9} {n:>4}")
    print(f"mcp_tool_playbook: {len(pb)} 个场景")
    print(f"-> {a.out}")
    if a.dry_run:
        return 0

    env = dict(os.environ)
    rc = subprocess.run(
        ["docker", "exec", "-i", "mysql-regime", "mysql",
         "--default-character-set=utf8mb4",
         "-u", env.get("MYSQL_USER", "regime"),
         f"-p{env['MYSQL_PASSWORD']}", "regime"],
        input=sql, text=True, capture_output=True)
    if rc.returncode != 0:
        print(rc.stderr, file=sys.stderr)
        return rc.returncode
    print("LOADED OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
