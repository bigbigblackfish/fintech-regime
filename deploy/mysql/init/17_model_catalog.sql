-- 模型目录。重复执行只刷新说明，不覆盖启用和有效性。
CREATE TABLE IF NOT EXISTS model_catalog (
    model_id VARCHAR(64) NOT NULL,
    version VARCHAR(64) NOT NULL,
    asset_class ENUM('macro','fx','bond','commodity','equity','cross') NOT NULL,
    title VARCHAR(128) NOT NULL,
    algorithm VARCHAR(128) NOT NULL,
    explanation TEXT NOT NULL,
    constraints TEXT NOT NULL,
    code_ref VARCHAR(255) NOT NULL,
    data_shape ENUM('price_return','yield_spread','monthly_index','ratio','cross_daily') NOT NULL,
    min_obs INT NOT NULL,
    enabled TINYINT(1) NOT NULL DEFAULT 0,
    publish_to JSON NOT NULL,
    effectiveness_status ENUM('effective','limited','unevaluated','blocked') NOT NULL,
    effectiveness_note TEXT NOT NULL,
    updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
    PRIMARY KEY (model_id, version),
    KEY idx_asset (asset_class, enabled)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS model_input (
    model_id VARCHAR(64) NOT NULL,
    version VARCHAR(64) NOT NULL,
    input_name VARCHAR(64) NOT NULL,
    source_series VARCHAR(128) NOT NULL,
    align ENUM('same_day','latest_released','on_or_before') NOT NULL,
    required TINYINT(1) NOT NULL DEFAULT 1,
    PRIMARY KEY (model_id, version, input_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

INSERT INTO model_catalog (model_id, version, asset_class, title, algorithm, explanation, constraints, code_ref, data_shape, min_obs, enabled, publish_to, effectiveness_status, effectiveness_note) VALUES
    ('model.macro_pmi_rule', '1.0.0', 'macro', 'PMI 阈值', '阈值规则', '已发布制造业 PMI 与 50 比较。不低于 50 记为扩张，否则记为收缩。', '只用发布日不晚于截止日的 PMI。缺数留空，不用别的序列顶上。不输出权益权重。', 'services/feature-svc/service/model_runtime.py', 'monthly_index', 1, 1, '["research"]', 'limited', '这是阈值或映射定义，没有样本外预测检验。'),
    ('model.macro_factor', '1.0.0', 'macro', '宏观静态因子', '第一主成分', 'PMI、CPI、M2、SHIBOR 在共同月份上标准化后取第一主成分，再对照全部共同月份的中位数。', '四个指标都已发布的月份少于 12 个时留空。月频序列不能当成日频观测。不并入 PMI 阈值的标签。', 'services/feature-svc/service/model_runtime.py', 'monthly_index', 12, 1, '["research"]', 'limited', '这是阈值或映射定义，没有样本外预测检验。'),
    ('model.macro_ms', '1.0.0', 'macro', '因子两状态切换', '两状态高斯切换', '对月频第一主成分得分做两状态高斯马尔可夫切换。后验低于 0.60 时不区分扩张或收缩。', '共同月份少于 24 个则不拟合。观测是因子得分，不取对数。不替代 PMI 阈值。', 'packages/core/models/single.py', 'monthly_index', 24, 1, '["research"]', 'limited', '两状态切换只描述得分分段，没有样本外预测检验。'),
    ('model.fx_ms', '1.0.0', 'fx', '中间价两状态切换', '两状态高斯切换', '美元兑人民币中间价的对数变动做两状态高斯马尔可夫切换。高均值状态表示人民币贬值。后验低于 0.60 记为盘整。', '只使用中间价 JY:110253785。观测至少 61 个。广义美元不是这个模型的输入。', 'packages/core/models/markov.py', 'price_return', 61, 1, '["research"]', 'limited', '切换描述中间价分段。后验不足时不硬给方向，也没有样本外择时检验。'),
    ('model.fx_slope', '1.0.0', 'fx', '中间价水平斜率', '滚动一元斜率', '中间价对时间做 60 日一元线性斜率，再对照自身历史斜率的分位。', '只使用中间价水平，不使用对数收益。样本短于 80 个观测时留空。同号比例接近一半时有效性保持有限。', 'packages/core/models/single.py', 'price_return', 80, 1, '["research"]', 'limited', '有效性看斜率符号与其后 20 日变动是否同号。接近一半则保持有限。'),
    ('model.bond_spread', '1.0.0', 'bond', '期限利差分位', '分位规则', '利差等于 5 年收益率减 1 年收益率。为负记倒挂，历史分位不低于 60 记陡峭，其余记平坦。', '收盘列是收益率。至少 30 个同日交点。禁止把收益率当成价格取对数。', 'packages/core/models/single.py', 'yield_spread', 30, 1, '["research"]', 'limited', '这是阈值或映射定义，没有样本外预测检验。'),
    ('model.bond_ms', '1.0.0', 'bond', '利差两状态切换', '两状态高斯切换', '对 5 年减 1 年利差的一阶差分做两状态高斯切换。高均值状态表示利差走阔。', '利差可以为负，禁止先取对数。差分少于 60 个则不拟合。不把三条收益率曲线混成一个价格模型。', 'packages/core/models/single.py', 'yield_spread', 61, 1, '["research"]', 'limited', '切换描述利差变化的分段，没有样本外预测检验。'),
    ('model.cmd_ratio', '1.0.0', 'commodity', '铜金比与黄金动量', '比价分位', '伦敦金与 LME 铜的铜金比对照自身历史分位，再看伦敦金 20 日变动。', '铜、金单位不同，只比较比值。布伦特只作旁证，不进入状态。同日至少 60 个。', 'packages/core/models/single.py', 'ratio', 60, 1, '["research"]', 'limited', '这是阈值或映射定义，没有样本外预测检验。'),
    ('model.cmd_ms', '1.0.0', 'commodity', '伦敦金两状态切换', '两状态高斯切换', '只对伦敦金收盘的对数变动做两状态高斯切换。高均值状态表示金价上涨。', '序列锁定 JY:1330025173。铜和布伦特不能进入这个模型。观测至少 61 个。', 'packages/core/models/markov.py', 'price_return', 61, 1, '["research"]', 'limited', '单序列切换不代表商品整体状态，也没有样本外择时检验。'),
    ('model.eq_hmm', 'hmm-gauss-diag-v2', 'equity', '高斯隐马尔可夫', '对角协方差高斯 HMM', '市场特征上的对角协方差高斯隐马尔可夫模型。标签是事后解释，映射成牛市、熊市或震荡。', '与规则基线分表。样本外相对样本内似然比高于 1.15 时，标签仍保留，但必须连同后验一起看。不把联合模型的状态映射进来。', 'deploy/seed/realdata/model_lib/hmm_regime.py', 'price_return', 250, 1, '["research"]', 'limited', 'hmm-gauss-diag-v2 的样本外相对样本内似然比为 1.5954，高于 1.15，泛化有限。'),
    ('model.eq_pelt', 'pelt-l2-v1', 'equity', 'PELT 变点', 'PELT', '指数日收益上的 PELT。惩罚项决定变点数。只确认分段，不单独映射牛熊。', '序列固定为 mkt_ret_1d。段数不超过 1 表示没有拆出新段。不能与隐马尔可夫标签合并。', 'deploy/seed/realdata/model_lib/changepoint.py', 'price_return', 60, 1, '["research"]', 'limited', '变点是描述性分段。日收益序列上曾检不出变点，不能写成结构已经切换。'),
    ('model.eq_baseline', 'regime-rule-v1', 'equity', '规则基线', '阈值规则', '对特征做阈值判断，没有概率推断，也没有状态转移。', '结果在 ads.regime_verdict。禁止把基线标签叫做隐马尔可夫结果。', 'packages/core/regime_label.py', 'price_return', 1, 1, '["research"]', 'limited', '规则基线没有样本外似然。与统计模型并列时只比较方向，不写成分类准确率。'),
    ('model.eq_factor', 'xs-factor-v1', 'equity', '横截面因子', '横截面打分', '动量、低波、反转等因子横截面标准化后等权合成。前瞻收益用真实收盘构造。', '不映射市场状态。样本内分组未计交易成本，不是回测。', 'deploy/seed/realdata/model_lib/xs_score.py', 'price_return', 60, 1, '["research"]', 'limited', '修复前视后各因子绝对 IC 小于 0.025，预测力接近零。'),
    ('model.allocation_rule', 'regime-rule-v1', 'equity', '配置权重规则', '状态映射', '只消费已经映射好的股票状态代码。牛市权益 0.80、防御 0.20；震荡各 0.50；熊市权益 0.20、防御 0.80。', '输入是 BULL、RANGE 或 BEAR，不是 ERP，也不是联合模型状态。未知代码按震荡。不得内插权重。', 'packages/core/allocation.py', 'price_return', 1, 1, '["research"]', 'limited', '权重是规则档位，不是优化器输出，也没有样本外收益检验。'),
    ('model.cross_align', '1.0.0', 'cross', '五层标签对齐', '描述性对照', '同一截止日并列宏观、汇率、债券、商品、股票已经算好的标签，并给出窗口内两边都非中性时的同向占比。', '这是对照，不是联合预测，不能写成分类准确率。不改配置权重。宏观按发布月对齐，不把月频插成日频观测。', 'packages/core/models/align.py', 'cross_daily', 20, 1, '["research"]', 'limited', '同向占比是描述性对照，不能当成分类准确率，也不进入配置权重。'),
    ('model.cross_hmm', 'hmm-cross-diag-v1', 'cross', '跨资产联合状态', '三状态对角高斯 HMM', '四个日频平稳序列放进同一个对角协方差高斯隐马尔可夫模型，状态数固定为 3。标签按训练窗内各特征均值事后命名。', '输入只限沪深300日对数收益、中间价日对数收益、5年减1年利差的日变化、铜金比的日对数变化。宏观月频不进入发射分布。标签不映射成牛熊，不进入配置权重。共同交易日少于 250 则不拟合。', 'packages/core/models/joint.py', 'cross_daily', 250, 1, '["research"]', 'effective', '似然比 1.0314，中位持续 15.0 天。标签仍不映射成牛熊，也不进入配置权重。')
ON DUPLICATE KEY UPDATE
    title=VALUES(title),
    algorithm=VALUES(algorithm),
    explanation=VALUES(explanation),
    constraints=VALUES(constraints),
    code_ref=VALUES(code_ref),
    data_shape=VALUES(data_shape),
    min_obs=VALUES(min_obs);

INSERT INTO model_input (model_id, version, input_name, source_series, align, required) VALUES
    ('model.macro_pmi_rule', '1.0.0', 'pmi', '110166523', 'latest_released', 1),
    ('model.macro_factor', '1.0.0', 'pmi', '110166523', 'latest_released', 1),
    ('model.macro_factor', '1.0.0', 'cpi', '110255493', 'latest_released', 1),
    ('model.macro_factor', '1.0.0', 'm2', '110111411', 'latest_released', 1),
    ('model.macro_factor', '1.0.0', 'shibor', '601280005', 'latest_released', 1),
    ('model.macro_ms', '1.0.0', 'factor_score', 'macro_factor_score', 'latest_released', 1),
    ('model.fx_ms', '1.0.0', 'usdcny', 'JY:110253785', 'same_day', 1),
    ('model.fx_slope', '1.0.0', 'usdcny', 'JY:110253785', 'same_day', 1),
    ('model.bond_spread', '1.0.0', 'y1', 'JY:600020005', 'same_day', 1),
    ('model.bond_spread', '1.0.0', 'y5', 'JY:600020009', 'same_day', 1),
    ('model.bond_ms', '1.0.0', 'y1', 'JY:600020005', 'same_day', 1),
    ('model.bond_ms', '1.0.0', 'y5', 'JY:600020009', 'same_day', 1),
    ('model.cmd_ratio', '1.0.0', 'copper', 'JY:1030120001', 'same_day', 1),
    ('model.cmd_ratio', '1.0.0', 'gold', 'JY:1330025173', 'same_day', 1),
    ('model.cmd_ratio', '1.0.0', 'brent', 'JY:1085340045', 'same_day', 0),
    ('model.cmd_ms', '1.0.0', 'gold', 'JY:1330025173', 'same_day', 1),
    ('model.eq_hmm', 'hmm-gauss-diag-v2', 'hmm', 'ads.regime_hmm', 'same_day', 1),
    ('model.eq_pelt', 'pelt-l2-v1', 'mkt_ret_1d', 'ads.changepoint_segment', 'same_day', 1),
    ('model.eq_baseline', 'regime-rule-v1', 'baseline', 'ads.regime_verdict', 'same_day', 1),
    ('model.eq_factor', 'xs-factor-v1', 'score', 'dws.stock_factor_score', 'same_day', 1),
    ('model.allocation_rule', 'regime-rule-v1', 'regime', 'BULL|RANGE|BEAR', 'same_day', 1),
    ('model.cross_align', '1.0.0', 'layers', 'five_layers', 'on_or_before', 1),
    ('model.cross_hmm', 'hmm-cross-diag-v1', 'equity', '000300.SH', 'same_day', 1),
    ('model.cross_hmm', 'hmm-cross-diag-v1', 'fx', 'JY:110253785', 'same_day', 1),
    ('model.cross_hmm', 'hmm-cross-diag-v1', 'spread', 'JY:600020009-JY:600020005', 'same_day', 1),
    ('model.cross_hmm', 'hmm-cross-diag-v1', 'copper_gold', 'JY:1030120001/JY:1330025173', 'same_day', 1)
ON DUPLICATE KEY UPDATE source_series=VALUES(source_series), align=VALUES(align), required=VALUES(required);
