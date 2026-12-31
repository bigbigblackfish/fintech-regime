-- 数据源可用性实测登记（内容全部来自真实 MCP 调用观察，无推测）
-- 同一工具会留下多条实测（不同指标、不同结论），不能用唯一键把后一条丢掉。
SET @drop_uk = (
  SELECT IF(COUNT(*) > 0,
    'ALTER TABLE source_availability_probe DROP INDEX uk_probe',
    'SELECT 1')
  FROM information_schema.statistics
  WHERE table_schema = 'regime'
    AND table_name = 'source_availability_probe'
    AND index_name = 'uk_probe'
);
PREPARE stmt_drop_uk FROM @drop_uk;
EXECUTE stmt_drop_uk;
DEALLOCATE PREPARE stmt_drop_uk;
SET @add_idx = (
  SELECT IF(COUNT(*) = 0,
    'ALTER TABLE source_availability_probe ADD KEY idx_probe (requirement, asset_class, provider, tool_name, probe_kind)',
    'SELECT 1')
  FROM information_schema.statistics
  WHERE table_schema = 'regime'
    AND table_name = 'source_availability_probe'
    AND index_name = 'idx_probe'
);
PREPARE stmt_add_idx FROM @add_idx;
EXECUTE stmt_add_idx;
DEALLOCATE PREPARE stmt_add_idx;
DELETE FROM source_availability_probe;
INSERT INTO source_availability_probe
 (requirement, asset_class, provider, tool_name, probe_kind, verdict, observed_evidence, known_defect, probed_at, operator_note) VALUES

-- ===== 多资产行情 =====
('多资产行情','FX','JY','MacroIndustryData','INDICATOR_CODE','AVAILABLE',
 'indicator_id=110253785「汇率中间价:美元兑人民币:期末值:日」，实测区间约 6.73-6.80，与汇率水平一致',
 NULL,'2026-10-06 00:00:00','采用为汇率口径唯一来源'),

('多资产行情','FX','JY','MacroIndustryData','INDICATOR_CODE','EXCLUDED_DEFECT',
 'indicator_id=110096210「汇率中间价-即期汇率:美元兑人民币:当期值:日」实测返回 0.005-0.06 数量级，同日中间价约 6.78',
 '口径异常：返回值为汇率变动率而非水平值，相差约两个数量级','2026-10-06 00:00:00',
 '已排除，不自行修正源数据，改用 110253785'),

('多资产行情','COMMODITY','JY','MacroIndustryData','INDICATOR_CODE','AVAILABLE',
 'indicator_id=1330025173「环球:现货价:伦敦黄金:IDC:当期值:日」，实测区间约 4000-4600 美元/盎司',
 NULL,'2026-10-06 00:00:00','量级与现货金价一致'),

('多资产行情','COMMODITY','JY','MacroIndustryData','INDICATOR_CODE','PARTIAL',
 'indicator_id=1085340045「欧洲:现货价:布伦特原油:当期值:日」，实测区间约 68-131 美元/桶',
 '源端重复：单次返回中整段数据出现两次完全相同记录，入库前必须去重','2026-10-06 00:00:00',
 '可用但需在 ETL 内置去重'),

('多资产行情','COMMODITY','JY','MacroIndustryData','INDICATOR_CODE','AVAILABLE',
 'indicator_id=1030120001「英格兰:伦敦:收盘价:铜:现货(LME)」，实测区间约 13000-14800 美元/吨',
 NULL,'2026-10-06 00:00:00','量级与 LME 铜一致'),

('多资产行情','BOND','JY','MacroIndustryData','INDICATOR_CODE','AVAILABLE',
 'indicator_id=600020005「中债国债到期收益率:1年期限:日」与 600020009「5年期限:日」均可取到',
 NULL,'2026-10-06 00:00:00','10年期限(600020013)已在 macro_indicators.csv 中'),

('多资产行情','COMMODITY','gangtise','industry_indicator','INDICATOR_CODE','UNAVAILABLE',
 '以 JY 指标代码 1330025173 / 1085340045 等调用 gangtise industry_indicator，返回「时序数据为空」',
 'gangtise 使用独立指标代码空间，无法直接取 JY 的代码','2026-10-06 00:00:00',
 '两源指标代码不可混用，需各自维护映射'),

-- ===== 接口限制 =====
('多资产行情','ALL','JY','MacroIndustryData','CAPABILITY','PARTIAL',
 '实测仅接受 query 单一参数；传入 indicator_ids / start_date / end_date 不被接受',
 '时间区间必须写进自然语言 query 文本，无法用结构化参数约束','2026-10-06 00:00:00',
 '采集脚本需拼接 query 字符串'),

-- ===== 舆情数据 =====
('舆情数据','SOCIAL','JY','NewsDataQuery','CAPABILITY','UNAVAILABLE',
 '工具自述覆盖「财经资讯、宏观新闻、行业新闻、市场动态、公司动态、金融产品动态、政策快讯」，无社交媒体板块',
 '非社交媒体源，不可用于满足赛题社媒条目','2026-10-06 00:00:00',
 '当前新闻数据来自该工具，但不能计为社媒'),

('舆情数据','SOCIAL','gangtise','wechat_message','CAPABILITY','PERMISSION_PENDING',
 '工具存在，检索已绑定微信群并可按群名拉取群聊消息，但文档标注需账号已激活「群消息助理」；本轮未验证该权限是否已开通',
 '权限未确认','2026-10-06 00:00:00',
 '待实测；在验证通过前不得声称已具备社媒数据'),

('舆情数据','RESEARCH','JY','FinancialResearchReport','CAPABILITY','AVAILABLE',
 '实测检索命中 66 条 research 记录，可返回研报叙事片段',
 NULL,'2026-10-06 00:00:00','当前仅登记工具能力，尚未落盘数据'),

-- ===== 研报数据 =====
('研报数据','RESEARCH','gangtise','report','CAPABILITY','AVAILABLE',
 '工具支持按机构/行业/评级/页数/语义标签检索国内卖方研报，可下载 PDF/Markdown',
 NULL,'2026-10-06 00:00:00','尚未落盘数据'),

('研报数据','ANNOUNCEMENT','gangtise','announcement','CAPABILITY','AVAILABLE',
 '工具支持按证券/日期/公告类型筛选 A 股与港股公告，可下载全文',
 NULL,'2026-10-06 00:00:00','尚未落盘数据'),

('研报数据','ANNOUNCEMENT','gangtise','pdf_parse','CAPABILITY','AVAILABLE',
 '高精度 PDF → Markdown（含图片），异步任务制：submit 返回 taskId，再以 result 取结果',
 '异步任务制，需轮询 taskId','2026-10-06 00:00:00','尚未落盘数据'),

-- ===== 执行环境限制 =====
('多资产行情','ALL','(运行环境)','子代理 MCP 调用','CAPABILITY','UNAVAILABLE',
 '本轮并行采集 worker（bg_3d92e059 采汇率商品、bg_d6cedb0e 采公告研报）均零产出，子代理无法可靠调用 MCP',
 '数据采集必须由主代理或具备 MCP 权限的执行者完成','2026-10-06 00:00:00',
 '不可依赖子代理并行采集');