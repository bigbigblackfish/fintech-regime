# MCP 应用指南：跨市场资产数据获取（quartDB 项目）

> 目的：把当前环境已接入的 **MCP 数据连接器** 按「资产类别」分类，列出每个工具的用途、入参与适用边界，帮助 Agent 在跨市场分析中**直接选对工具、调对参数**，避免盲目试错。
> 适用范围：A股/港股/美股/指数/基金/ETF/债券/期货期权/宏观/行业/研报/公告/工商等资产数据的**实时或历史获取**。
> 数据底座：申万宏源研究所自研 MCP 数据服务平台（`swsai.swhyresearch.com` 网关，streamableHttp），本指南同时收录平台内置服务与当前会话已挂载的外部连接器。
> 状态：所有工具名均来自本会话已加载的 MCP schema（已验证），非虚构；参数说明与工具自述一致。

---

## 一、连接器总览（按数据来源）

| 连接器（MCP 前缀） | 数据商 | 接入形态 | 核心能力 | 工具数 |
|---|---|---|---|---|
| `mcp__http-service-gangtise` | 钢钛（Gangtise） | 自然语言 + 结构化参数 | 行情、财报、基金/ETF、公告、研报、观点、外资观点、概念、投资者问答、内部知识库、专家纪要、AI云盘（**实测 22 项***；会话实际暴露更多） | 22* |
| `mcp__http-service-JY` | 聚源（mcpgroups-jy） | 自然语言提问 | 结构化金融数据、宏观/行业时序、研报、公告、新闻、工商、选股/选基 | 9 |
| `mcp__http-service-tinysoft` | 同花顺 iFinD / 天软 | 精确参数（TDate） | 个股/指数/基金行情、申万行业财务(8类_SWHY)、期货期权结算与持仓、涨跌停、报告期/交易日推算（**实测 25 项***；会话实际暴露更多） | 25* |
| `mcp__mx-ds-mcp` | 东方财富 | 自然语言提问 | A股/港股/美股/债券/基金/指数板块结构化查询、宏观/行业/商品、综合跨市场、条件选股、新闻/公告 | 11 |
| `wind-stock` | Wind | 自然语言 + `windcode`/精确参数 | A股/海外个股：档案/财务估值/K线/分钟行情/技术/事件/股本股东/风险/选股 | 10 |
| `wind-fund` | Wind | 自然语言 + `windcode`/精确参数 | 基金：档案/净值业绩评价/K线/分钟行情/持仓/财报/份额持有人/管理人/选基 | 10 |
| `wind-bond` | Wind | 自然语言提问 | 债券：静态档案/发债主体档案/发行主体财务/行情估值 | 4 |
| `wind-index` | Wind | 自然语言 + `windcode`/精确参数 | 指数：基本档案/加权估值/K线点位/分钟点位/行情快照/技术 | 6 |
| `wind-economic` | Wind EDB | 自然语言提问 | 宏观经济指标（Wind 经济数据库）检索与时间序列提取，支持单位/频率/币种对齐 | 2 |
| `wind-news` | Wind | 自然语言提问 | 财经新闻、上市公司公告检索 | 2 |
| `wind-analytics` | Wind | 自然语言提问 | 自定义指标组合/跨实体聚合/灵活数据加工（兜底计算） | 1 |
| `swhy` / `research-reports` / `swsindex` / `alphaengine`（平台生产服务） | 申万宏源自研 | streamableHttp（独立 tool endpoint） | ⚠️ **当前会话未连接 / 无可用工具暴露**（本会话 ToolSearch 全量检索零命中）；规划能力：研究所研报、申万指数（swsindex 可由 tinysoft `TS_*` SW 系列承载）、算法因子。接入后务必以实际 schema 为准 | 0（未接入） |

> **\* 实测子集说明**：gangtise / tinysoft 两个连接器的工具量为**本会话通过 ToolSearch 实测命中的高频项**（共 22 / 25 项），用于确保指南「不遗漏、不虚构」。该二连接器在会话中**实际暴露的工具更多**（例如 gangtise 还含债券、基金经理、股票摘要等系列，tinysoft 还含大量个股财务/`TS_Get_*` 系列与高频期权期货工具）。获取完整工具清单请用 `ToolSearch`（按类别查询）或 `list_installed_plugins`。其余连接器（JY 9 / mx-ds 11 / Wind 7×35）已**完整核实**。
> **数据底座修正**：之前版本将 swhy/research-reports/swsindex/alphaengine 列为「已连接可用」是不准确的——本会话实测它们**没有暴露任何可用工具**，已从清单移除并明确标注为「未接入」。

> **选型原则**：能指定具体标的的**结构化数据**优先 JY `FinQuery` / gangtise `quote·company_indicator` / tinysoft `TS_Get_*` / **Wind 各实体 `*_kline·*_fundamentals·*_performance`**；**指数/个股/基金/债券行情序列**Wind 的 `*_kline`（分钟至年、支持复权）最全；**宏观/行业时序**用 JY `MacroIndustryData` 或 **Wind `wind-economic`（EDB 口径，支持单位/频率/币种自动对齐）**；**叙事性研报/公告/新闻**用 gangtise `report`/`announcement` + JY `FinancialResearchReport`/`AnnouncementData`/`NewsDataQuery` + **Wind `wind-news`**；**申万行业财务**用 tinysoft `TS_Get_*_SWHY`；**条件筛选**用 JY `Smart*` / gangtise `screener` / mx `mx_stocks_screener` / **Wind `search_stocks·search_funds`**；**自定义计算/跨实体聚合**用 **Wind `wind-analytics.get_financial_data`**。

---

## 二、资产类别 → MCP 工具 决策矩阵（核心）

> 用法：根据「我需要什么资产/数据的什么字段」在左列定位，首选列即为应调用的工具；备选列为同口径可替换源。

| 资产 / 数据需求 | 首选工具 | 备选工具 | 备注 |
|---|---|---|---|
| **A股指数日/周/月行情**（收盘、开高低、量额） | `wind-index.get_index_kline` | `tinysoft.TS_Get_IndexQuotes_Daily`、`JY.FinQuery`、`gangtise.quote` | Wind 支持分钟至年、复权；指数代码 `000300.SH` / `SH000300` |
| **指数加权估值（PE/PB/股息率/分位数）** | `wind-index.get_index_fundamentals` | `JY.FinQuery` | 按成份股加权聚合口径 |
| **指数成分股 / 基本档案** | `wind-index.get_index_basicinfo` | `tinysoft.TS_Get_IndexCompZDT_SW`（涨跌停） | 含基日/基点/样本数/跟踪基金 |
| **A股/海外个股行情**（日/分钟/快照、复权） | `wind-stock.get_stock_kline` | `gangtise.quote`、`tinysoft.TS_Get_StockQuotes_Daily`、`JY.FinQuery` | Wind 含复权类型/停牌参数；分钟走 `get_stock_quote` |
| **个股财务 / 估值（报告期+交易日）** | `wind-stock.get_stock_fundamentals` | `gangtise.financial`、`JY.FinQuery` | 三大报表+ROE等比率+PE/PB/PS/股息率/市值 |
| **个股风险指标**（Beta/Alpha/波动率/夏普/回撤/VaR） | `wind-stock.get_risk_metrics` | — | 量化风险口径，覆盖回看窗口 |
| **个股事件 / 股本股东** | `wind-stock.get_stock_events` / `get_stock_equity_holders` | `JY.FinQuery` | 分红/增发/解禁/ST/诉讼；前十大股东 |
| **条件选股**（财务+行情+技术多维） | `wind-stock.search_stocks` | `JY.SmartStockSelection`、`gangtise.screener`、`mx.mx_stocks_screener` | 「ROE>15% 且 市值>500亿」 |
| **港股 / 美股行情** | `gangtise.quote`（`all_market_markets=hk/us`） | `JY.FinQuery`、`wind-stock.search_stocks`(全球)、`mx.mx_comprehensive_finance_data` | 港股/美股走 gangtise 或 JY 最稳 |
| **申万行业财务**（盈利/偿债/营运/成长/现金流/估值/每股） | `tinysoft.TS_Get_*_SWHY`（6 类） | `tinysoft.TS_ReportOfAll_SWIndex` | 指数代码 `SW801010` 等；DataID 见 §3.3 |
| **行业编码映射**（申万一二三级） | `tinysoft.TS_GetIndustryCodeList` | `gangtise.concept` | 取行业代码后再查财务 |
| **基金净值 / 业绩度量 / 风险评价** | `wind-fund.get_fund_performance` | `gangtise.fund_nav`、`tinysoft.TS_Get_FundNAV`、`JY.FinQuery`、`mx.mx_fund_finance_data` | Wind 含 Alpha/Beta/夏普/回撤/IOPV |
| **ETF/LOF 场内行情（K线/分钟/快照）** | `wind-fund.get_fund_kline` / `get_fund_quote` / `get_fund_price_indicators` | `gangtise.quote` | 场内用 Wind 行情；场外净值走 `get_fund_performance` |
| **基金持仓明细 / 资产配置** | `wind-fund.get_fund_holdings` | `gangtise.fund_portfolio` / `fund_allocation`、`JY.FinQuery` | 持股/持债/持基、行业分布（申万/Wind/中信） |
| **基金财报 / 分红 / 份额持有人** | `wind-fund.get_fund_financials` / `get_fund_holders` | `gangtise.fund_profile` | 利润/费用/分红；规模/机构占比/申赎 |
| **基金档案 / 费率 / 经理 / 管理人** | `wind-fund.get_fund_info` / `get_fund_company_info` | `gangtise.fund_profile`、`mx.mx_fund_finance_data` | basic/fee/manager 三类 |
| **基金多维筛选 / 排名** | `wind-fund.search_funds` | `JY.SmartFundSelection`、`mx.mx_stocks_screener`（含基金） | 「重仓XX且规模>50亿」 |
| **基金经理筛选** | `JY.SmartFundManagerSelection` | — | 规模/业绩/回撤维度 |
| **债券档案 / 发行要素 / 信用评级** | `wind-bond.get_bond_basicinfo` / `get_bond_issuer_info` | `JY.FinQuery` | 发行规模/票息/期限/债项与主体评级 |
| **债券行情 / 估值（收益率/久期/利差）** | `wind-bond.get_bond_market_data` | `JY.FinQuery` | 频率日/周/月/年；含到期/估价收益率、久期、凸性 |
| **发债主体财务** | `wind-bond.get_bond_financial_data` | `JY.FinQuery` | 营收/利润/资产负债比率 |
| **中国宏观时序**（GDP/CPI/PPI/M1/M2/进出口/财政/货币） | `wind-economic.query_economic_indicator_data`（EDB） | `JY.MacroIndustryData`、`mx.mx_comprehensive_finance_data` | Wind EDB 支持单位/频率/币种自动对齐；先 `search_economic_indicator` 定位指标 |
| **行业经济指标**（31 行业产量/销量/库存/订单） | `JY.MacroIndustryData` | `wind-economic.query_economic_indicator_data` | 覆盖全球主要经济体 |
| **卖方研报检索 / 观点** | `gangtise.report` + `gangtise.opinion` | `JY.FinancialResearchReport`、`wind-news.get_financial_news` | 可下载 PDF/MD；opinion 含首席多维筛选 |
| **公司深度研究大纲** | `gangtise.research_outline` | — | 撰写长篇研报骨架 |
| **A股/港股/基金公告原文** | `wind-news.get_company_announcements` | `gangtise.announcement`、`JY.AnnouncementData` | 按公司/类型/时间检索 |
| **公开资讯 / 舆情 / 热点** | `wind-news.get_financial_news` | `JY.NewsDataQuery`、`mx.mx_finance_search_news` | 主题/实体/时间范围检索 |
| **工商档案 / 合规风控 / 司法涉诉** | `JY.IcEnterpriseDataQuery` | — | 股权/质押/失信/税收违法/裁判文书 |
| **投资者问答 / 调研纪要 / 电话会** | `gangtise.qa` | — | 互动平台/会议/调研三源 |
| **内部知识库向量检索** | `gangtise.kb` | — | 研报/纪要/公众号/AI 云盘 |
| **期货 / 期权行情、结算价、持仓量** | `tinysoft.stockSettlement3` / `StockPreSettlement3` / `stockopeninterestsum3` | — | 仅期货/期权；支持高频周期 |
| **跨市场综合查询**（期货/期权/日股/韩股/台股/德股/非上市企业） | `mx.mx_comprehensive_finance_data` | `JY.FinQuery`、`wind-stock.search_stocks` | 不确定品种时兜底 |
| **自定义指标组合 / 跨实体聚合 / 灵活加工** | `wind-analytics.get_financial_data` | — | 当预定义工具无法直接返回结果时的兜底计算 |

---

## 三、各连接器工具详解（分类 + 描述）

### 3.1 gangtise（钢钛）— 行情/财报/基金/资讯一体化

> 以下为**本会话实测命中的 22 个工具**（已通过 ToolSearch 核验 schema）；该连接器实际暴露的工具更多（如债券、基金经理、股票摘要等系列），完整清单以 ToolSearch 按类别查询为准。

| 工具 | 类别 | 描述 | 关键入参 |
|---|---|---|---|
| `quote` | 行情 | A/港/美股及指数行情（前/后复权，含实时与历史） | `securities` / `keyword`；`market` 参数 |
| `company_indicator` | 公司指标 | 行情/三大财报科目/财务比率/分红/盈利预测/证券属性（A/港/美股+存托凭证） | `indicator_codes` + `securities`；`start/end_date` |
| `financial` | 财报 | 个股/公司三大财务报表（利润表/资产负债表/现金流量表）CSV | `securities`；`report_type`/`period` |
| `fund_nav` | 基金净值 | 单位/累计/复权净值 | `securities` |
| `fund_profile` | 基金档案 | 基本信息/费率/历任经理（basic/fee/manager） | `securities`；`category` |
| `fund_portfolio` | 基金持仓 | 持股/持债/持基明细（定期报告） | `securities`；`report_date` |
| `fund_allocation` | 基金配置 | 资产配置/持股行业分布（申万或中信一级）/券种 | `securities` |
| `fund_etf_components` | ETF成分股 | ETF 申赎成分股（代码/数量/现金替代） | `securities` |
| `fund_etf_header` | ETF资料 | ETF 申赎基本资料 | `securities` |
| `fund_etf_share` | ETF份额 | ETF 份额每日变动与规模（净申赎判断） | `securities`；`start/end_date` |
| `report` | 研报 | 国内卖方研报检索与下载（PDF/MD） | `keyword` / `securities`；`download` |
| `report_image` | 研报图片 | 研报中图片检索（图注/页码/chunkId） | `keyword`；`start/end_date` |
| `opinion` | 机构观点 | 国内首席观点（券商/首席/题材/标签多维筛选） | `keyword`；`chiefs`/`concepts`/`llm_tags`；`download` |
| `foreign_opinion` | 外资观点 | 外资机构/独立观点检索与下载 | `source`(institution/independent)；`download` |
| `announcement` | 公告 | A股/港股公告索引检索与全文下载 | `keyword` / `securities`；`category_list`；`download` |
| `research_outline` | 研究大纲 | 指定股票的深度研究大纲骨架 | `security` / `securities` |
| `kb` | 知识库 | 内部知识库向量检索（研报/纪要/公众号/AI云盘） | `query` |
| `qa` | 投关/纪要 | 投资者问答（互动平台/电话会议/调研纪要） | `securities`；`source_list` |
| `private_cloud` | AI云盘 | 云盘文件检索/下载/管理（search/get/upload 等） | `mode`；`keyword`/`file_ids` |
| `concept` | 概念/题材 | 题材指数画像+成分股 | `concepts` |
| `screener` | 条件选股 | 条件选股（财务/行情/技术） | `query` |
| `pamirs_summary` | 专家纪要 | 帕米尔专家纪要检索（需权限） | `keyword`；`securities`；`download` |

### 3.2 JY（聚源 / mcpgroups-jy）— 结构化数据 + 宏观 + 文本检索

| 工具 | 类别 | 描述 | 关键入参 |
|---|---|---|---|
| `FinQuery` | 结构化数据 | 金融标的（股票/债券/基金/经理/指数/行业/概念/理财/期权/市场）基本资料/财务/行情快照/估值，返回数据表 | `query`（自然语言，含标的+时间范围） |
| `MacroIndustryData` | 宏观/行业 | 中国/全球宏观、31 行业经济指标时序（GDP/CPI/PPI/M1/M2/产量/销量/库存…） | `query` |
| `FinancialResearchReport` | 研报文本 | 研报内容/观点/行业格局/事件回溯检索（叙事片段） | `query` |
| `AnnouncementData` | 公告文本 | A股/港股/基金公告原文与披露核实 | `query` |
| `NewsDataQuery` | 新闻 | 聚源舆情库公开资讯检索（2021 起，高时效） | `query` |
| `IcEnterpriseDataQuery` | 工商 | 工商档案/股权质押/司法涉诉/税收违法/行政处罚等企业风控 | `query` |
| `SmartStockSelection` | 选股 | 财务+行情+技术多维筛选股票，返回候选清单 | `query` / `topk` |
| `SmartFundSelection` | 选基 | 业绩/风险/持仓/经理/公司/类型多维筛选基金 | `query` / `topk` |
| `SmartFundManagerSelection` | 选经理 | 规模/业绩/风控多维筛选基金经理 | `query` / `topk` |

> JY 的 9 个工具全部为**自然语言提问**（`query` 单参数），无需拼字段；但 FinQuery 对「超 20 标的 / 超 5000 行」建议分批、分段查询。

### 3.3 tinysoft（同花顺 iFinD / 天软）— 精确参数行情 + 申万行业财务 + 期权期货

> tinysoft 工具为**精确参数**形态，注意时间入参 `EndT` 为「天软 TDate」：基准日 `1899-12-30 = 0`，如 `2026-08-01 = 46235`；需用 `date(1899,12,30)+偏移` 换算。证券代码格式：`SZ000001`（深）、`SH600000`（沪）、`BJ...`（北）、`OF040001`（基金）、指数 `SH000300` / 申万 `SW801010`。

> 以下为**本会话实测命中的 25 个工具**（已通过 ToolSearch 核验 schema）；该连接器实际暴露的工具更多（大量 `TS_Get_*` 个股财务/技术指标系列与高频期权期货工具），完整清单以 ToolSearch 按类别查询为准。

| 工具 | 类别 | 描述 | 关键入参 |
|---|---|---|---|
| `TS_Get_IndexQuotes_Daily` | 指数行情 | 指数日/周/月线（开高低收/量额/复权） | `IndexID` / `EndT` / `Cycle` / `DataID` |
| `TS_Get_StockQuotes_Daily` | 个股行情 | A股/港股/美股个股日/周/月线（开高低收/量额/复权） | `StockID` / `EndT` / `Cycle` / `Rate` / `RateDay` / `DataID` |
| `TS_Get_IndexCompZDT_SW` | 申万涨跌停 | 申万指数涨停/跌停/连板个数与金额等 | `IndexID`(SW 前缀) / `EndT` / `DataID` |
| `TS_Get_IndexSwIndustryCompWeight` | 申万成分股权重 | 申万行业指数成分股权重 | `IndexID` / `EndT` / `DataID`(8100007) |
| `TS_ReportOfAll_SWIndex` | 申万指数报告 | 申万一二三级指数财务指标（每股收益/ROE 等） | `IndexID` / `InfoID` / `Rdate` |
| `TS_Get_Nday` | 交易日推算 | 历史第 N 个交易周期点（单一值） | `StockID` / `EndT` / `Cycle` / `N` |
| `TS_Get_NReportDate` | 报告期推算 | 历史第 N 个报告期（单一值） | `StockID` / `EndT` / `IfPubDate` / `ReportType` / `N` |
| `TS_Get_NReportDateList` | 报告期序列 | 历史 N 个报告期序列（数组） | 同上 |
| `TS_GetIndustryCodeList` | 行业编码 | 申万一二三级行业编码与名称（命名入口一） | `EndT` / `IndustryType`(0/1/2) |
| `TS_Get_IndustryCodeList` | 行业编码 | 申万一二三级行业编码与名称（命名入口二） | `EndT` / `IndustryType`(0/1/2) |
| `TS_Get_StockInfo` | 证券属性 | 名称/市场/申万行业与代码/是否停牌上市等 | `StockID` / `EndT` / `DataID` |
| `TS_Get_FundNAV` | 基金净值 | 单位/累计净值、万份收益、净值增长率 | `FundID` / `EndT` / `DataID` |
| `TS_Get_FutureInfo` | 期货信息 | 期货合约基本信息 | 参数依 schema |
| `TS_Get_FutureTrade` | 期货成交 | 期货成交数据 | 参数依 schema |
| `StockPreSettlement3` / `stockSettlement3` | 期货结算价 | 期货/期权结算价 / 前结算价（日线） | `EndT` / `sysparam.StockID` |
| `stockopeninterestsum3` | 期货持仓量 | 期货/期权持仓量（支持高频/低频周期） | `EndT` / `cycle` / `sysparam.StockID` |
| `TS_Get_ProfitAbilityIndicators_SWHY` | 申万财务 | 盈利能力（ROE/净利率/毛利率等 60+ DataID） | `IndexID` / `RDate` / `DataType` / `CalcType` / `SampleRange` / `DataID` |
| `TS_Get_SolvencyIndicators_SWHY` | 申万财务 | 偿债能力（流动/速动/超速动比率、资产负债率、利息保障倍数） | 同上 |
| `TS_Get_OperatingIndicators_SWHY` | 申万财务 | 营运能力（存货/应收/总资产周转率、各类增长） | 同上 |
| `TS_Get_GrowthIndicators_SWHY` | 申万财务 | 成长能力（营收/营业利润/净利润增长率） | 同上 |
| `TS_Get_CashflowIndicators_SWHY` | 申万财务 | 现金流（销售现金比率、现金净利润比率、债务保障率等） | 同上 |
| `TS_Get_PerShareIndicators_SWHY` | 申万财务 | 每股指标（EPS/每股净资产/每股现金流/EBITDA 等） | 同上 |
| `TS_Get_ValuationIndicators_SWHY` | 申万财务 | 估值（EV/EBITDA、EV/IC、ROIC、有形资本回报率等） | 同上 |
| `TS_Get_InvIncomeIndicators_SWHY` | 申万财务 | 投资收益（股息支付率） | 同上 |

> `TS_Get_*_SWHY` 的 `IndexID` 用申万指数代码（如 `SW801010` 农林牧渔、`SW801960` 石油化工）；`DataType`：0 报告期 / 1 TTM / 2 季度；`CalcType`：0 总股本加权 / 1 中位数；`SampleRange`：0 全部 / 1 剔除亏损。

### 3.4 mx-ds（东方财富）— 自然语言综合查询 + 选股

> 以下为**本会话实测命中的 11 个工具**（已通过 ToolSearch 精确核验 schema），按品种拆分，单次请求最多支持 500 只标的。

| 工具 | 类别 | 描述 | 关键入参 |
|---|---|---|---|
| `mx_ashare_finance_data` | A股 | A股资料/行情/技术指标/财务估值/股本股东/事件/量化风险(alpha/beta/夏普) | `query` |
| `mx_hk_finance_data` | 港股 | 港股资料/行情/财务/IPO回购分红等 | `query` |
| `mx_us_finance_data` | 美股 | 美股资料/行情/财务/IPO回购分红等 | `query` |
| `mx_bond_finance_data` | 债券 | 债券发行兑付/行情估值(久期凸性)/主体财务/评级/可转债条款 | `query` |
| `mx_fund_finance_data` | 基金 | 基金资料/业绩绩效/财务分红/份额持有人/资产配置/持仓 | `query` |
| `mx_index_block_finance_data` | 指数/板块 | 指数及行业/概念/市场板块行情/估值/成分股聚合 | `query` |
| `mx_macro_data` | 宏观/行业/商品 | 全球及中国宏观/区域经济/行业景气/大宗商品量价(能源金属化工农产品新能源等) | `query` |
| `mx_comprehensive_finance_data` | 综合 | 跨品种综合(期货/期权/日股/韩股/台股/德股/非上市企业兜底) | `query` |
| `mx_stocks_screener` | 条件选股/选基 | A股/港股/美股/基金/ETF/可转债/期货/板块条件筛选(单品种单query) | `query` |
| `mx_finance_search_news` | 新闻/研报 | 个股/行业/指数/宏观新闻、研报观点、评级目标价 | `query` |
| `mx_finance_search_notice` | 公告 | 上市公司/基金/债券/港美股公告与官方披露检索 | `query` |

### 3.5 Wind 家族（7 连接器 / 35 工具）— 实体级结构化数据 + EDB 宏观 + 资讯

> Wind 工具分两类入参形态：
> - **自然语言类**（`question` 单参数）：`wind-fund` 的 `*_info`/`*_performance`/`*_holdings`/`*_financials`/`*_holders`/`*_company_info`/`search_*`、`wind-bond` 全部、`wind-economic` 全部、`wind-news` 全部、`wind-analytics`。
> - **`windcode` + 精确参数类**：`wind-stock`/`wind-fund`/`wind-index` 的 `*_kline`(begin/end_date, period, aftype, issusp)、`*_quote`(begin/end)、`*_price_indicators`(windcode, indexes)。代码形如 `600519.SH` / `000300.SH` / `510300.SH`；K 线 `period` 1=1分钟…10=日K(默认)…12=月K。

#### 3.5.1 wind-stock（个股，10 工具）

| 工具 | 类别 | 描述 | 关键入参 |
|---|---|---|---|
| `get_stock_basicinfo` | 档案 | 简称/代码/上市板/行业分类/概念/指数归属/主营/ST 状态 | `question`（公司+档案项） |
| `get_stock_fundamentals` | 财务估值 | 三大报表科目、偿债/盈利/成长/杠杆比率、PE/PB/PS(TTM)/股息率/总流通市值及分位数 | `question`（证券+指标+报告期或交易日） |
| `get_stock_kline` | 行情序列 | 开高低收/量额/均价/换手率，分钟至年，支持前/后/不复权、停牌参数 | `windcode` / `begin_date` / `end_date` / `period`(默认10) / `aftype`(0前复权) / `issusp` |
| `get_stock_quote` | 分钟行情 | 每分钟量价序列（单日约240条），长区间改用 kline | `windcode` / `begin` / `end` / `count` |
| `get_stock_price_indicators` | 行情快照 | 当前时刻截面指标（最新价/涨跌幅/成交额/主力净流入等数百字段） | `windcode` / `indexes`（须逐字取自可选值清单） |
| `get_stock_technicals` | 技术指标 | MACD/KDJ/RSI/BOLL、区间涨跌幅、连板/新高新低、技术形态 | `question`（证券+指标+日期） |
| `get_stock_events` | 事件 | 分红派息/增发配股/并购重组/增减持/限售解禁/ST变动/诉讼处罚（结构化） | `question`（证券+事件类型+时间） |
| `get_stock_equity_holders` | 股本股东 | 总股本/流通A股/限售股/前十大股东/解禁时间表 | `question`（证券+指标+报告期） |
| `get_risk_metrics` | 风险 | Beta(标准/剔杠杆/剔税率)/Jensen Alpha/年化波动率/夏普/最大回撤/VaR/财务安全比率/基准相关 | `question`（证券+风险指标+回看窗口） |
| `search_stocks` | 选股 | 按行情/财务/估值/资金/技术+行业概念反查代码列表 | `question`（筛选条件） |

#### 3.5.2 wind-fund（基金，10 工具）

| 工具 | 类别 | 描述 | 关键入参 |
|---|---|---|---|
| `get_fund_info` | 档案 | 代码/简称/投资类型风格/业绩基准/费率/现任历任经理/生命周期/跟踪指数 | `question`（基金+档案项） |
| `get_fund_performance` | 业绩评价 | 单位/累计/复权净值序列、区间/年化收益、同类排名、Alpha/Beta/夏普/回撤/跟踪误差/IOPV/折溢价 | `question`（基金+指标+时间范围） |
| `get_fund_kline` | 场内行情 | ETF/LOF 开高低收/量额/换手率/均价，分钟至年，复权/停牌参数 | `windcode` / `begin_date` / `end_date` / `period` / `aftype` |
| `get_fund_quote` | 分钟内行情 | ETF/LOF 每分钟价格/均价/量/换手率 | `windcode` / `begin` / `end` / `count` |
| `get_fund_price_indicators` | 行情快照 | 场内基金当前截面指标（含净值/IOPV/折溢价/主力净流入等） | `windcode` / `indexes` |
| `get_fund_holdings` | 持仓 | 资产类别配置、重仓股/债/FOF重仓基、行业配置（申万/Wind/中信）、持股集中度 | `question`（基金+持仓项+报告期） |
| `get_fund_financials` | 财报分红 | 基金利润/收入费用/资产净值/分红记录 | `question`（基金+财务项+报告期） |
| `get_fund_holders` | 份额持有人 | 最新规模/份额总数、机构个人占比、申购赎回变动 | `question`（基金+份额指标+报告期） |
| `get_fund_company_info` | 管理人 | 基金公司基本信息/经理团队/在管规模与排名/资产配置 | `question`（基金+管理人档案项） |
| `search_funds` | 选基 | 按业绩/规模/费率/持仓/类型反查基金代码 | `question`（筛选条件） |

#### 3.5.3 wind-bond（债券，4 工具）

| 工具 | 类别 | 描述 | 关键入参 |
|---|---|---|---|
| `get_bond_basicinfo` | 档案 | 发行规模/票面利率/期限/起息到期/兑付/债项评级/跨市场代码 | `question`（债券+档案项） |
| `get_bond_issuer_info` | 主体档案 | 发债主体基本信息/行业/股权/主体信用评级 | `question`（债券+主体档案项） |
| `get_bond_financial_data` | 主体财务 | 发行人营收/利润/资产/负债及比率（报告期） | `question`（债券+财务指标+报告期） |
| `get_bond_market_data` | 行情估值 | 价格/收益率/估价收益率/久期/凸性/利差，日/周/月/年或自定义 | `question`（债券+行情估值项+时间范围与频率） |

#### 3.5.4 wind-index（指数，6 工具）

| 工具 | 类别 | 描述 | 关键入参 |
|---|---|---|---|
| `get_index_basicinfo` | 档案 | 名称/发布机构/基日基点/计算方法/成份股/样本数/分类/跟踪基金 | `question`（指数+档案项） |
| `get_index_fundamentals` | 加权估值 | 成份股加权 PE/PB/股息率及分位数、加权营收 | `question`（指数+估值项+报告期/交易日） |
| `get_index_kline` | 点位序列 | 开高低收点位 K 线，分钟至年 | `windcode` / `begin_date` / `end_date` / `period` |
| `get_index_quote` | 分钟点位 | 每分钟点位序列（单日约240条） | `windcode` / `begin` / `end` / `count` |
| `get_index_price_indicators` | 行情快照 | 当前截面（最新价/涨跌/成交额/PE/PB/52周高低等） | `windcode` / `indexes` |
| `get_index_technicals` | 技术指标 | 区间涨跌/均线/波动/量价资金流向(MFI)/超买超卖 | `question`（指数+指标+日期） |

#### 3.5.5 wind-economic（宏观 EDB，2 工具）

| 工具 | 类别 | 描述 | 关键入参 |
|---|---|---|---|
| `query_economic_indicator_data` | 时序数据 | 提取 Wind EDB 经济指标时间序列；支持单位(targetMagnitude)/频率(targetFrequency)/币种(targetCurrency)自动对齐 | `question` / `beginDate` / `endDate` / `observation`（三选一互斥）/ `target*` |
| `search_economic_indicator` | 指标检索 | 从 EDB 检索匹配指标元信息（名称/代码/频率/单位/来源），不取数 | `question` |

> 用法：先 `search_economic_indicator` 定位指标代码与口径，再 `query_economic_indicator_data` 取数；跨指标拼表/跨国对比务必填 `targetMagnitude`/`targetCurrency`/`targetFrequency`。

#### 3.5.6 wind-news（资讯，2 工具）

| 工具 | 类别 | 描述 | 关键入参 |
|---|---|---|---|
| `get_financial_news` | 新闻 | 财经新闻文本，按主题/实体/时间范围检索（不含公告与研报） | `query` / `top_k`(默认5,最大20) |
| `get_company_announcements` | 公告 | 上市公司公告文本，按公司/类型/时间检索 | `query` |

#### 3.5.7 wind-analytics（灵活计算，1 工具）

| 工具 | 类别 | 描述 | 关键入参 |
|---|---|---|---|
| `get_financial_data` | 数据加工 | 按自然语言执行自定义指标组合、跨实体聚合、灵活数据加工；仅当预定义工具无法直接返回时使用 | `question`（计算/加工描述） |

---

## 四、与 X01–X31 资产标的的对接映射（续拉/扩期指引）

> 将「指标集1 资产识别结果」中的每个已确认资产，绑定到本指南的工具，便于后续**按同一口径续拉更多日期/价格数据**。未定项标注建议探查源。

| 编号 | 资产（代码） | 续拉首选工具 | 调用要点 |
|---|---|---|---|
| X28 | 沪深300（000300.SH） | `tinysoft.TS_Get_IndexQuotes_Daily`(SH000300) / `JY.FinQuery` | DataID=1403002 收盘；周期日线 |
| X27 | 上证50（000016.SH） | 同上（SH000016） | — |
| X15 | 中证500（000905.SH） | 同上（SH000905） | — |
| X29 | 创业板指（399006.SZ） | 同上（SZ399006） | — |
| X01 | 国证红利（399321.SZ） | `JY.FinQuery` / `gangtise.quote` | 巨潮指数走 JY/ gangtise 更全 |
| X16 | 大盘成长（399372.SZ） | 同上 | — |
| X20 | 大盘价值（399373.SZ） | 同上 | — |
| X07 / X11 | 中证全指（000985.SH，日/周） | `tinysoft.TS_Get_IndexQuotes_Daily`(SH000985) | Cycle=日/周 |
| X02 / X21 | 国证2000（399303.SZ） | `JY.FinQuery` / `gangtise.quote` | — |
| X05序列2 | 上证50（同 X27） | 同 X27 | — |
| X09 | CBOE VIX | 外部源（CBOE 官方 CSV / FRED `VIXCLS`） | 非本会话 MCP，走 `fred.py`/官网 |
| X26 | CBOE OVX 原油波动率 | 外部源（CBOE `OVX_History.csv`） | 同上 |
| X04序列1 | 中国 CPI 同比 | `JY.MacroIndustryData` | query「中国 CPI 当月同比」 |
| X04序列2 / X19序列1 | 中国 PPI 同比 | `JY.MacroIndustryData` | query「中国 PPI 当月同比」 |
| X19序列2 / X30序列1 | 中国 M1 同比 | `JY.MacroIndustryData` | query「中国 M1 货币供应年率」 |
| X30序列3 | 中国 M2 同比 | `JY.MacroIndustryData` | query「中国 M2 货币供应年率」 |
| X30序列2 | M1−M2 剪刀差 | 由 X30序列1 − X30序列3 派生 | 同一工具拉两项 |
| X14 | A股股权风险溢价 ERP | `JY.FinQuery`（沪深300 PE）+ 无风险利率派生 | 或 `gangtise.company_indicator` |
| X31 | 国际大宗商品综合指数 | 外部源（CRB/GSCI/BCOM/LMEX 官方） | 指数名待定，待逐值比对后接入 |
| X03 / X18 / X24 | 模型输出型风险指标 | 无公开行情源；需从构造逻辑反查 | 非 MCP 行情任务 |
| X08 / X25 / X10 / X22 / X12 / X13 / X17 / X06 / X23 | 待定序列 | 按 §二 矩阵按「宏观/持仓/资金」类别试 `JY.MacroIndustryData` / `FinQuery` / `IcEnterpriseDataQuery` | 见 `指标集1_资产映射.md` 画像 |

> **Wind 指数续拉补充**：A股/巨潮/国证指数（X28/X27/X15/X29/X01/X16/X20/X07/X02 等）除 tinysoft/JY 外，均可用 **`wind-index.get_index_kline`**（Wind 代码如 `000300.SH`/`399006.SZ`/`399321.SZ`，`period`=10 日K/11 周K/12 月K）按同一口径续拉日/周/月线，并可用 `get_index_fundamentals` 取加权 PE/PB 估值，用于 ERP（X14）的估值侧交叉验证。

---

## 五、调用规范与最佳实践

1. **自然语言 vs 精确参数**
   - gangtise / JY / mx-ds / **Wind 自然语言类**（wind-fund 的 `*_info`/`*_performance`/`*_holdings`/`*_financials`/`*_holders`/`*_company_info`/`search_*`、wind-bond/wind-economic/wind-news/wind-analytics 全部）多为 `query`/`question` 单参数——直接说人话，含「标的 + 字段 + 时间范围」。
   - **Wind 精确参数类**（wind-stock/wind-fund/wind-index 的 `*_kline`/`*_quote`/`*_price_indicators`）：`windcode`（如 `600519.SH`/`000300.SH`）+ `begin_date`/`end_date` + `period`(1=1分钟…10=日K默认…12=月K)；`*_price_indicators` 的 `indexes` 须逐字取自工具可选值清单。
   - tinysoft 为精确参数工具——必须换算 TDate（`1899-12-30=0`），代码带市场前缀。

2. **避免超时/截断**
   - JY `FinQuery`：标的不超 20 个/批，跨段按年或半年分段，行数超 5000 拆分。
   - gangtise `quote`：`limit` 默认 5000、上限 10000；多证券长区间自动拆组，触顶证券会标「不完整」。
   - tinysoft 长区间建议按月拆分复权因子请求。

3. **复权口径**
   - gangtise：`adjust_mode` = forward(前复权,默认) / backward(后复权) / none(不复权)。
   - tinysoft：`Rate` = 0 不复权 / 1 比例复权 / 2 复杂复权(分红不再投资) / 3 比例复权(不考虑股改)；`RateDay` = −1 上市日 / 0 最后交易日 / 指定日。

4. **实时性边界**
   - 日频行情/净值**不含当天实时**；`end_date` 取最近已收盘交易日。
   - 财报截面 `start/end_date` 取报告期季度末（如 2026-03-31）。

5. **组合调用范式（多跳）**
   - 选股 → 取数：`SmartStockSelection` → `FinQuery`/`company_indicator`
   - 宏观 → 解读：`MacroIndustryData` → `FinancialResearchReport`
   - 公告 → 核实：`AnnouncementData` → `FinQuery`（结构化数据交叉验证）
   - 行业 → 财务：`TS_GetIndustryCodeList` → `TS_Get_*_SWHY`(按 SW 代码)

---

## 六、最小可用调用示例

**例1：拉沪深300 近一年日线收盘（tinysoft）**
```json
{ "tool": "mcp__http-service-tinysoft__TS_Get_IndexQuotes_Daily",
  "args": { "StockID": "SH000300", "EndT": 46235,
            "Cycle": "tslcode:cy_day()", "DataID": 1403002 } }
```
> `EndT=46235`≈2026-08-01；拉起点需换算更早 TDate。

**例2：查中国 CPI/PPI 同比时序（JY 宏观）**
```json
{ "tool": "mcp__http-service-JY__MacroIndustryData",
  "args": { "query": "中国 CPI 当月同比 和 PPI 当月同比，2020年至2026年月度数据" } }
```

**例3：取贵州茅台近一年行情与估值（gangtise）**
```json
{ "tool": "mcp__http-service-gangtise__company_indicator",
  "args": { "indicator_codes": "qte_close,pe_ttm,pb_mrq",
            "securities": "贵州茅台", "start_date": "2025-08-01", "end_date": "2026-08-01" } }
```

**例4：筛选高 ROE 低估值股票（JY 选股）**
```json
{ "tool": "mcp__http-service-JY__SmartStockSelection",
  "args": { "query": "ROE大于15%且市盈率低于20且市值大于500亿的消费股", "topk": 20 } }
```

**例5：某 ETF 净申赎判断（gangtise）**
```json
{ "tool": "mcp__http-service-gangtise__fund_etf_share",
  "args": { "securities": "510300", "start_date": "2026-07-01", "end_date": "2026-08-01" } }
```

**例6：沪深300 近一年日线点位（Wind 指数 K 线）**
```json
{ "tool": "mcp__wind-index__get_index_kline",
  "args": { "windcode": "000300.SH", "begin_date": "2025-08-01",
            "end_date": "2026-08-01", "period": "10" } }
```

**例7：贵州茅台 2024 年报 ROE/营收/净利（Wind 个股财务）**
```json
{ "tool": "mcp__wind-stock__get_stock_fundamentals",
  "args": { "question": "查询贵州茅台(600519.SH) 2024-12-31 的 ROE、营业收入和净利润" } }
```

**例8：易方达蓝筹精选近一年收益与回撤（Wind 基金业绩）**
```json
{ "tool": "mcp__wind-fund__get_fund_performance",
  "args": { "question": "查询易方达蓝筹精选近一年的收益率和最大回撤" } }
```

**例9：中国 CPI 同比时序（Wind EDB，单位/频率对齐）**
```json
{ "tool": "mcp__wind-economic__query_economic_indicator_data",
  "args": { "question": "中国 CPI 当月同比 2020年至2026年月度数据",
            "targetFrequency": "月", "targetMagnitude": "百分之一" } }
```

---

## 七、配套机读清单

- `MCP工具清单.csv`：连接器 / 工具名 / 资产类别 / 描述 / 必填入参 / 关键参数，供 Agent 程序化检索与路由。
- `指标集1_资产映射.md` + `指标集1_资产映射.csv`：X01–X31 资产识别结果与本指南的对接锚点。

> 本指南随平台 MCP 服务迭代增量更新；新增连接器或工具请以本会话 `ToolSearch` 实测 schema 为准，禁止凭记忆补全未验证参数。
