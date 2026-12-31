-- 任务二新增特征的注册。版本 2.1.0，不覆盖 2.0.0 已有行。

INSERT INTO feature_registry
    (feature_name, feature_version, display_name, description, category, dtype,
     owner, code_ref, upstream_refs, staleness_sensitive, status)
VALUES
    ('skew_20d', '2.1.0', '20日收益偏度', '20 日收益滚动偏度。样本不足为空', '分布', 'float',
     'feature-pipeline', 'packages/core/features.py',
     JSON_ARRAY('ods.market_bar.close'), 0, 'active'),
    ('kurt_20d', '2.1.0', '20日收益峰度', '20 日收益滚动峰度。样本不足为空', '分布', 'float',
     'feature-pipeline', 'packages/core/features.py',
     JSON_ARRAY('ods.market_bar.close'), 0, 'active'),
    ('amplitude_1d', '2.1.0', '日内振幅', '(最高-最低)/前收。缺价格时为空', '分布', 'float',
     'feature-pipeline', 'packages/core/features.py',
     JSON_ARRAY('ods.market_bar.high', 'ods.market_bar.low', 'ods.market_bar.close'), 0, 'active'),
    ('reversal_5d', '2.1.0', '5日反转', '5 日收益取负', '动量', 'float',
     'feature-pipeline', 'packages/core/features.py',
     JSON_ARRAY('ods.market_bar.close'), 0, 'active'),
    ('breakout_20', '2.1.0', '20日突破', '收盘高于此前 20 日最高收盘为 1，否则为 0。窗口不足为空', '动量', 'float',
     'feature-pipeline', 'packages/core/features.py',
     JSON_ARRAY('ods.market_bar.close'), 0, 'active'),
    ('trend_slope_20', '2.1.0', '20日趋势斜率', '收盘对时间的一元线性斜率', '动量', 'float',
     'feature-pipeline', 'packages/core/features.py',
     JSON_ARRAY('ods.market_bar.close'), 0, 'active'),
    ('liquidity_20d', '2.1.0', '20日流动性压力', 'Amihud：绝对收益除以成交额，再取 20 日均值。成交额为 0 时为空', '风险', 'float',
     'feature-pipeline', 'packages/core/features.py',
     JSON_ARRAY('ods.market_bar.close', 'ods.market_bar.amount'), 0, 'active'),
    ('cov_spectral_gap', '2.1.0', '协方差谱间隙', '60 日横截面相关矩阵 (最大特征值-次大)/最大特征值', '相关性', 'float',
     'feature-pipeline', 'packages/core/features.py',
     JSON_ARRAY('ods.market_bar.close'), 0, 'active'),
    ('risk_appetite', '2.1.0', '风险偏好', '站上 20 日均线的个股占比，写成 0 到 1', '风险', 'float',
     'feature-pipeline', 'packages/core/features.py',
     JSON_ARRAY('ods.market_breadth.pct_above_ma20'), 0, 'active'),
    ('pca_pc1', '2.1.0', '第一主成分', '市场特征在训练窗内拟合 PCA 后的第一主成分得分', '分布', 'float',
     'feature-pipeline', 'packages/core/feature_reduce.py',
     JSON_ARRAY('dws.daily_features'), 0, 'active')
ON DUPLICATE KEY UPDATE
    display_name = VALUES(display_name),
    description = VALUES(description),
    code_ref = VALUES(code_ref),
    upstream_refs = VALUES(upstream_refs),
    status = VALUES(status);
