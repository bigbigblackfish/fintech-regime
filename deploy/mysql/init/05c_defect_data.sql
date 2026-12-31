DELETE FROM data_defect_register;
INSERT INTO data_defect_register
 (dataset, asset_class, severity, defect_kind, description, evidence, resolution, resolution_note, found_at) VALUES

('ods.macro_indicator','FX','HIGH','ANOMALY_SCALE',
 'JY 指标 110096210「汇率中间价-即期汇率:美元兑人民币:当期值:日」返回值数量级异常',
 '实测该指标返回 0.005-0.06，而同日中债/中间价口径约 6.78，相差约两个数量级；判定为变动率而非水平值',
 'EXCLUDED','已排除该指标，汇率改用 110253785「期末值:日」。不自行修正源数据。','2026-10-06 00:00:00'),

('ods.macro_indicator','COMMODITY','MEDIUM','SOURCE_DUP',
 'JY 指标 1085340045「欧洲:现货价:布伦特原油:当期值:日」单次返回中存在完全重复记录',
 '单次调用返回中整段数据出现两次完全相同记录',
 'OPEN','ETL 落库前必须按 (indicator_code, period_end) 去重，并在质量探针中增加唯一率检查','2026-10-06 00:00:00'),

('ods_northbound_daily',NULL,'MEDIUM','EMPTY_TABLE',
 '北向资金表已建结构但长期 0 行，易被下游误认为「已接入」',
 "SELECT COUNT(*) FROM ods_northbound_daily → 0",
 'ACCEPTED','在 dataset_contract 中标注 EMPTY_BY_DESIGN；补充采集需 gangtise fund_flow 或 JY 相关工具','2026-10-06 00:00:00'),

('audit_log',NULL,'LOW','EMPTY_TABLE',
 '审计表 0 行',
 "SELECT COUNT(*) FROM audit_log → 0",
 'ACCEPTED','服务未启用审计写入，属预期；后续启用 compliance-svc 审计时填充','2026-10-06 00:00:00'),

('ods_news_sentiment',NULL,'HIGH','METHOD_LABELING',
 '情感分由金融情感词典规则法生成，非训练模型，存在被误述为「情感分析模型」的风险',
 "SELECT DISTINCT sentiment_method FROM ods_news_sentiment → dict-cn-fin-v1（唯一值）；分布 POSITIVE 1452(score=1) / NEGATIVE 183(score=-1) / NEUTRAL 364(score=0) / MIXED 647(score 连续于[-0.95,0.885])",
 'ACCEPTED','所有对外材料必须标注为「词典法基线」。如需模型版情感，作为模型层独立产出并单独命名版本号','2026-10-06 00:00:00'),

('ods.market_bar','ALL','BLOCKER','PROCESS_DEFECT',
 '手工从模型上下文批量转录 MCP 返回值生成 crossasset_daily.csv，产生编造数值',
 '自查发现：Brent 2026-08-31=89.89 为完全编造（MCP 返回中无此点）；08-06/08-14/08-17/08-20/08-25/08-28 共 6 处与 MCP 实际返回不符；bond5Y 7 月中段与整个 8 月缺失却未标注',
 'FIXED','文件已删除（移入回收站），raw/crossasset/ 现为空目录。已固化规则：禁止大批量手工转录；小批量须重新调用 MCP 交叉校验；无法保证时如实登记可用性而不落数据','2026-10-06 00:00:00'),

('ods.market_bar','BOND;COMMODITY;FX','HIGH','WINDOW_MISMATCH',
 '多资产行情完全空缺，股票窗口 3 年而新闻/资金流窗口仅 3 个月，跨资产回测窗口无法对齐',
 "asset_type 分组仅 EQUITY(108604)/INDEX(10890)，无 BOND/COMMODITY/FX；market_bar 2023-10-09~2026-09-30；ods_news/ods_fund_flow_daily 2026-07-01~2026-10-06",
 'OPEN','任何多资产或跨源回测必须在输出中显式声明窗口范围，不得用短窗口结果暗示长周期结论','2026-10-06 00:00:00');