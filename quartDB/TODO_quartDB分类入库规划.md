# quartDB 分类入库规划（SQLite → MySQL / ClickHouse / MinIO）

- **任务名称**：将 `quartDB.db`（SQLite，已通过 C1–C9 全部校验）中 8 张业务表按分类写入当前应用栈（Docker 已拉起）
- **源库**：`C:\ShTech\量化\quartDB\quartDB.db`（2.42 GB，8 表 / 1,744,319 行，见 `quartDB_数据字典.md`）
- **目标栈**：ClickHouse 24.3（`ch-regime`，库 ods/dwd/dws/ads）｜ MySQL 8.0（`mysql-regime`，库 regime）｜ MinIO（可选，研报 md 原文）
- **文档创建时间**：2026-10-27
- **当前状态**：**仅规划，未执行**。待本文档 P0 决策项全部确认后，才进入分阶段执行
- **进度回写规则**：每完成一个勾选项，同步回写 ① 本文档复选框 + 完成时间；② MySQL `quartdb_import_log` 批次日志（真实计数，不允许手工估值）
- **完成定义**：8 张业务表全部完成跨引擎入库，行数与源库逐一对齐，C1–C9 校验矩阵 0 项不通过，输出汇总报告

---

## 1. 背景与目标

第一阶段（SQLite 单库落地）已完成：8 张业务表 1,744,319 行全部入库，校验矩阵 227 项 0 不通过（见 `quartDB_入库汇总报告.md`）。SQLite 作为**贴源权威副本**保留不动。

第二阶段目标：按应用技术方案 §2.5 的存储分工，把数据分类写入当前已拉起的服务栈，使 data-svc / feature-svc / Flink 等组件可以直接消费：

| 引擎 | 既有分工 | 本次承接 |
|---|---|---|
| ClickHouse | 时序数据（行情 / 特征值 / 质量时序） | 数值时序 + 事件流 + 大规模文本语料（分析型存储） |
| MySQL | 元数据与业务数据（血缘 / 特征注册表 / 审计） | 维度表 + 小规模业务清单 + 本次入库批次日志 |
| MinIO | 研报原文（`research_doc.parsed` 先例） | （可选）1,000 个资金流研报 md 原文 |

**本文档只规划不执行**：DDL、分类映射、执行阶段、校验、回滚全部落地待确认；确认前不改任何线上库。

---

## 2. 现状盘点

### 2.1 源库表清单（quartDB.db，行数已实测核对）

| # | 源表 | 行数 | 内容 | 数据形态 |
|---|---|---|---|---|
| 1 | 目标资产价格 | 314,318 | 39 个标的价格/收益率时序（长表：标的×日期×close/yield） | 数值时序 |
| 2 | 指标集1_数据 | 292,949 | 31 指标 × 序列1..6 长表（X01..X31） | 数值时序 |
| 3 | 宏观经济日历 | 185,753 | 全球指标日历：前值/预测/实际（**TEXT 含「36.3(初值35.9)」写法**） | 事件流（文本值） |
| 4 | 财经新闻 | 900,704 | 新闻语料，正文为完整 HTML，源 1.79 GB（占源库体积 ~90%） | 大规模文本语料 |
| 5 | 科技_海外社媒推文 | 41,413 | 海外科技推文 32 列，含 19 位平台大整数 ID | 文本 + 计数 |
| 6 | 公众号文章 | 7,218 | 微信文章清单（日期/标题/链接/公众号） | 小规模业务清单 |
| 7 | 商品期货日成交额 | 1,924 | 每日成交额（万亿元）单序列 | 数值时序 |
| 8 | 资产代码对照 | 40 | 标的维度表（名称/Wind代码/大类/日历…） | 维度表 |

> 另有 `全球资金信息摘要\*.md` 1,000 个研报摘要：上一阶段 P0-5 已定为「暂不入库」，本规划列为可选阶段 5，不阻塞主线。

### 2.2 目标栈实测约束（2026-10-27 容器运行中）

| 项 | 实测值 | 对本规划的影响 |
|---|---|---|
| ClickHouse 内存 | 容器 `mem_limit=1280m`；`max_server_memory_usage=1000MB`（lowmem.xml 硬上限） | 大表灌库必须分片 INSERT（2 万行/片）+ 灌前 `SYSTEM DROP MARK/UNCOMPRESSED CACHE`（沿用既有缓解三件套） |
| ClickHouse 磁盘 | VM 磁盘 free ≈ **1.01 TB** | 增量约 0.6–1.0 GB，无容量压力 |
| MySQL | 容器 `mem_limit=640m`，buffer pool 192M，max_connections=100 | **不适合承载 90 万行大文本**；只放维度表与小清单 |
| 既有 CH 表 | `ods.market_bar`、`ods.market_bar_reject`、`dwd.bar_daily`、`dwd.macro_indicator`、`dws.daily_features`、`ods.data_quality_metric`、`ads.regime_verdict` | 新表命名需避让；详见 §4.8 对账说明 |
| 既有 MySQL 表 | `field_lineage`、`feature_registry`、`audit_log`、`dataset_contract` | 新数据集需向 `dataset_contract` 登记（UDM 契约一致性） |
| 初始化脚本机制 | `docker-entrypoint-initdb.d` / 卷挂载 SQL **只在数据卷为空时执行一次** | 栈已在运行、卷非空：**DDL 必须手动执行**，命令见 §6.1，不能依赖重启自动建表 |

### 2.3 既有工程约定（新脚本必须沿用）

- 灌库脚本为宿主机直接运行的 Python 标准库脚本（参考 `deploy/seed/backup/import_sqlite_market_bar.py`）：手工读 `.env`，ClickHouse 走 HTTP（`X-ClickHouse-User/Key`），MySQL 走 pymysql；**不引入 pandas**，SQLite 流式读取。
- 批量 INSERT 片大小 15,000–20,000 行/片；单表失败即整表回滚重跑。
- 表名英文 + 中文 COMMENT；列名英文，源中文字段名登记进数据字典/血缘，保证可追溯。
- 幂等：重跑前先按溯源列精确删除（CH 用 `DROP PARTITION`，MySQL 用 `DELETE WHERE source_file=?`），禁止重复追加。

---

## 3. 分类总原则与映射总表

### 3.1 三岔分流原则

1. **进 ClickHouse（ods 层）**：数值时序、事件流、大规模文本语料。判定标准——行数 ≥ 万级、查询模式为「按时间范围/维度聚合分析」、或单表文本体积大需要 LZ4 压缩。ods 层定义「贴源不加工」，源库自带的溯源列（来源文件/源行号）原样保留，天然契合。
2. **进 MySQL**：行数 ≤ 万级的维度表/业务清单，查询模式为「点查/清单展示/联表标注」，且需要与既有 MySQL 元数据（血缘、契约）联动。
3. **进 MinIO**：非结构化文件原文（md 研报），库内只存解析元数据索引。对齐既有 `research_doc.parsed` 的 RESTRICTED 分级先例。

### 3.2 映射总表（核心结论）

| # | 源表 | 行数 | 目标引擎 | 目标库表 | 分流理由 | 体积估算 |
|---|---|---|---|---|---|---|
| 1 | 目标资产价格 | 314,318 | ClickHouse | `ods.target_asset_price` | 数值时序，按标的+日期范围聚合 | ~15 MB |
| 2 | 指标集1_数据 | 292,949 | ClickHouse | `ods.indicator_set1` | 数值时序长表 | ~10 MB |
| 3 | 宏观经济日历 | 185,753 | ClickHouse | `ods.macro_event_calendar` | 事件流，按发生日期窗口扫描；三值为 TEXT 不可分割 | ~50 MB |
| 4 | 财经新闻 | 900,704 | ClickHouse | `ods.news_corpus` | 大规模语料，LZ4 压缩后约为源 1/2–1/3；MySQL 192M buffer pool 装不下 | 0.5–0.9 GB |
| 5 | 科技_海外社媒推文 | 41,413 | ClickHouse | `ods.social_tweet_tech` | 半结构化文本 + 计数聚合；19 位 ID 在 CH 存 String 无损 | ~15 MB |
| 6 | 公众号文章 | 7,218 | MySQL | `wechat_article` | 万以下业务清单，点查/展示型 | <2 MB |
| 7 | 商品期货日成交额 | 1,924 | ClickHouse | `ods.fut_daily_turnover` | 日频时序，与行情同源同层 | KB 级 |
| 8 | 资产代码对照 | 40 | MySQL | `dim_asset_code` | 维度表，供 CH 侧中文标注与血缘联动 | KB 级 |

> 合计：ClickHouse 6 张新表（约 0.6–1.0 GB 增量），MySQL 2 张新表 + 1 张批次日志表。

---

## 4. 目标表 DDL 草案

> 命名约定：表名/列名英文（与既有表风格一致），中文含义写入 COMMENT；溯源列三件套统一为 `source_file` / `source_sheet` / `source_row`。引擎均为 `MergeTree` 家族，按月分区，与既有表一致。所有 CH 表写入后按 §6.3 跑 `OPTIMIZE TABLE ... FINAL`（可选）与行数校验。

### 4.1 ClickHouse `ods.target_asset_price`（源：目标资产价格）

```sql
CREATE TABLE IF NOT EXISTS ods.target_asset_price
(
    asset_name   LowCardinality(String) COMMENT '标的名称，如 沪深300/WTI原油（对应 dim_asset_code.名称）',
    trade_date   Date    COMMENT '日期',
    value_kind   LowCardinality(String) COMMENT '数值列名：close=价格，yield=收益率（禁止混用）',
    value        Float64 COMMENT '数值',
    source_file  String  COMMENT '来源文件',
    source_row   UInt32  COMMENT '源行号',
    ingested_at  DateTime64(3, 'Asia/Shanghai') DEFAULT now64(3)
)
ENGINE = MergeTree
PARTITION BY toYYYYMM(trade_date)
ORDER BY (asset_name, trade_date, value_kind)
SETTINGS index_granularity = 8192
COMMENT 'ODS：39 个目标资产价格/收益率时序（长表）';
```

> 语义红线：源库 31 个 `close`（价格）与 8 个 `yield`（收益率）两类口径必须在 `value_kind` 上可区分，与数据字典 §4.5 一致。

### 4.2 ClickHouse `ods.indicator_set1`（源：指标集1_数据）

```sql
CREATE TABLE IF NOT EXISTS ods.indicator_set1
(
    indicator_code LowCardinality(String) COMMENT '指标编号 X01..X31（源 sheet 名）',
    stat_date      Date    COMMENT '日期',
    series_no      LowCardinality(String) COMMENT '序列序号：序列1..序列6（保留原列名）',
    value          Nullable(Float64) COMMENT '单元格值；源空单元格保留为 NULL（实测 11,783/292,949 行）',
    source_file    String,
    source_sheet   String  COMMENT '来源工作表',
    source_row     UInt32,
    ingested_at    DateTime64(3, 'Asia/Shanghai') DEFAULT now64(3)
)
ENGINE = MergeTree
PARTITION BY toYYYYMM(stat_date)
ORDER BY (indicator_code, series_no, stat_date)
SETTINGS index_granularity = 8192
COMMENT 'ODS：指标集1 多序列时序长表（X01..X31 × 序列1..6）';
```

> NULL 保真：源库空单元格以 `数值 IS NULL` 行存在（实测 11,783 行，占 4.0%），必须沿用 `Nullable(Float64)` 原样迁移——R1 约定空串与 NULL 语义不同，禁止合并。全库实测仅本表与宏观经济日历三值列存在 NULL（见 §4.3），其余 6 表无 NULL。

### 4.3 ClickHouse `ods.macro_event_calendar`（源：宏观经济日历）

```sql
CREATE TABLE IF NOT EXISTS ods.macro_event_calendar
(
    indicator_name  String COMMENT '指标名称（源 IndicatorName）',
    occur_at        DateTime COMMENT '发生日期+时间（源发生日期 datetime_text）',
    occur_time_text String COMMENT '发生时间原样文本，如 6:30',
    country_code    UInt8 COMMENT '国家编码（源 HomeCountry，40 个取值）',
    former_value    Nullable(String) COMMENT '前值，保留「36.3(初值35.9)」等非纯数字写法；NULL 1,372 行原样',
    forecast_value  Nullable(String) COMMENT '预测值；NULL 109,221 行原样',
    fact_value      Nullable(String) COMMENT '实际值；NULL 122 行原样',
    source_file     String,
    source_sheet    String,
    source_row      UInt32,
    ingested_at     DateTime64(3, 'Asia/Shanghai') DEFAULT now64(3)
)
ENGINE = MergeTree
PARTITION BY toYYYYMM(occur_at)
ORDER BY (occur_at, country_code, indicator_name)
SETTINGS index_granularity = 8192
COMMENT 'ODS：全球宏观经济指标日历（前值/预测/实际，文本保真）';
```

> 三值必须 String：强转 Float64 会丢「初值」注解（数据字典 §4.2 已论证）。数值分析走派生视图，不动原表。

### 4.4 ClickHouse `ods.news_corpus`（源：财经新闻，最大表）

```sql
CREATE TABLE IF NOT EXISTS ods.news_corpus
(
    news_id         UInt32 COMMENT '新闻编号（源 col0，业务主键）',
    title           String COMMENT '标题',
    body_html       String COMMENT '正文内容，完整 HTML 原样保留',
    source_media    LowCardinality(String) COMMENT '信息来源，1,530 个取值',
    flag            UInt8 COMMENT '标记位（源推断，采样全 0，语义待确认）',
    extra_data      String COMMENT '扩展数据，空串或 []',
    related_stocks  String COMMENT '关联个股 JSON，如 [{"stocks_code":"sh603383"}]',
    published_at    UInt32 COMMENT '发布时间戳（unix 秒，源原样）',
    updated_at      UInt32 COMMENT '更新时间戳（unix 秒）',
    pub_date        Date COMMENT '日期（源 col9 文本）',
    category_no     UInt16 COMMENT '分类编号（1..N）',
    orig_row_no     UInt32 COMMENT '原始行序号（无表头源 CSV 物理行号，溯源用）',
    source_file     String,
    ingested_at     DateTime64(3, 'Asia/Shanghai') DEFAULT now64(3)
)
ENGINE = MergeTree
PARTITION BY toYYYYMM(pub_date)
ORDER BY (pub_date, source_media, news_id)
SETTINGS index_granularity = 8192
COMMENT 'ODS：财经新闻语料（900,704 行，正文 HTML 全保留）';
```

> `body_html` 上不加跳数索引（§9 风险 R2 论证）；正文检索走 LIKE/后续接 ES 类引擎，不在本阶段范围。

### 4.5 ClickHouse `ods.social_tweet_tech`（源：科技_海外社媒推文）

```sql
CREATE TABLE IF NOT EXISTS ods.social_tweet_tech
(
    record_id        UInt32 COMMENT '记录编号（源 id，业务唯一键）',
    tweet_id         String COMMENT '推文编号，19 位大整数存 String 防精度丢失',
    user_id          String COMMENT '用户平台编号',
    user_name        String,
    author_display_name String,
    url              String,
    text             String COMMENT '正文',
    tweet_type       LowCardinality(String),
    source           LowCardinality(String) COMMENT '采集来源',
    lang             LowCardinality(String),
    is_reply         UInt8, is_retweet UInt8, is_quote UInt8,
    conversation_id  String,
    in_reply_to_tweet_id String,
    in_reply_to_user_id  String,
    retweeted_raw    String COMMENT '转推原文',
    quoted_raw       String COMMENT '引用原文',
    created_twitter  String COMMENT '平台创建时间原样文本',
    like_count UInt32, reply_count UInt32, retweet_count UInt32,
    quote_count UInt32, view_count UInt32, bookmark_count UInt32,
    origin           LowCardinality(String),
    history_job_id   String,
    first_collected_at String,
    last_snapshot_at   String,
    last_snapshot_job_id String,
    created_at       String COMMENT '记录创建时间',
    updated_at_rec   String COMMENT '记录更新时间',
    source_file      String,
    source_row       UInt32,
    ingested_at      DateTime64(3, 'Asia/Shanghai') DEFAULT now64(3)
)
ENGINE = MergeTree
PARTITION BY toYYYYMM(toDate(created_at))
ORDER BY (tweet_id, record_id)
SETTINGS index_granularity = 8192
COMMENT 'ODS：海外科技社媒推文（41,413 × 32 列）';
```

> 若 `created_at` 存在非法日期导致 `toDate` 失败，降级为 `PARTITION BY tuple()` + `ORDER BY (record_id)`，由阶段 3 出口校验决定（写入前抽样 1,000 行验证）。

### 4.6 ClickHouse `ods.fut_daily_turnover`（源：商品期货日成交额）

```sql
CREATE TABLE IF NOT EXISTS ods.fut_daily_turnover
(
    trade_date      Date,
    turnover_trillion Float64 COMMENT '成交额（万亿元）',
    source_file     String,
    source_sheet    String,
    source_row      UInt32,
    ingested_at     DateTime64(3, 'Asia/Shanghai') DEFAULT now64(3)
)
ENGINE = MergeTree
PARTITION BY toYYYYMM(trade_date)
ORDER BY trade_date
COMMENT 'ODS：商品期货每日成交额（万亿元）';
```

### 4.7 MySQL 两张业务表（源：资产代码对照 / 公众号文章）

```sql
-- deploy/mysql/init/05_quartdb_dim.sql（手动执行，机制见 §2.2）
USE regime;

CREATE TABLE IF NOT EXISTS dim_asset_code (
    id           BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    category     VARCHAR(32)  NOT NULL COMMENT '大类',
    asset_name   VARCHAR(64)  NOT NULL COMMENT '名称（对应 ods.target_asset_price.asset_name）',
    wind_code    VARCHAR(32)  NOT NULL COMMENT 'Wind代码',
    field_name   VARCHAR(32)  COMMENT '字段',
    trade_calendar VARCHAR(32) COMMENT '交易日历',
    date_start   VARCHAR(16) COMMENT '起始（源为文本，原样保留）',
    date_end     VARCHAR(16) COMMENT '结束',
    row_count    INT COMMENT '条数',
    status       VARCHAR(32) COMMENT '状态',
    remark       VARCHAR(255) COMMENT '备注',
    source_file  VARCHAR(128) COMMENT '来源文件',
    source_row   INT COMMENT '源行号',
    created_at   DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uk_name_code (asset_name, wind_code),
    KEY idx_category (category)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
  COMMENT='维度：目标资产代码对照（40 行）';

CREATE TABLE IF NOT EXISTS wechat_article (
    id           BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    pub_date     DATE NULL COMMENT '日期',
    url          VARCHAR(1024) COMMENT '链接：微信原文 URL',
    title        VARCHAR(512) COMMENT '文章标题',
    account      VARCHAR(128) COMMENT '相关方：公众号名称',
    source_file  VARCHAR(128),
    source_sheet VARCHAR(128),
    source_row   INT,
    created_at   DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    KEY idx_pub_date (pub_date),
    KEY idx_account (account)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 DEFAULT COLLATE=utf8mb4_0900_ai_ci
  COMMENT='业务清单：公众号文章（7,218 行）';

-- 本次入库的批次日志（对齐 SQLite 侧「导入日志」语义，跨引擎统一记录）
CREATE TABLE IF NOT EXISTS quartdb_import_log (
    id           BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    batch_no     VARCHAR(16)  NOT NULL COMMENT '批次，如 M1/C1/C2',
    source_table VARCHAR(64)  NOT NULL COMMENT '源 SQLite 表名',
    target_table VARCHAR(64)  NOT NULL COMMENT '目标库.表名',
    source_rows  BIGINT UNSIGNED NOT NULL,
    loaded_rows  BIGINT UNSIGNED NOT NULL,
    status       ENUM('running','done','failed') NOT NULL,
    checks       VARCHAR(255) COMMENT 'C1~C9 通过情况摘要',
    remark       VARCHAR(512),
    started_at   DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    finished_at  DATETIME(3) NULL,
    PRIMARY KEY (id),
    KEY idx_target (target_table, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='quartDB 分类入库批次日志';
```

> `dim_asset_code` 与 `ods.target_asset_price` 通过 `asset_name` ⇄ `名称` 关联（源库 39/40 命中率已验证）。

### 4.8 与既有表的边界（避免重复建设）

- **不停用也不合并** `ods.market_bar` / `dwd.bar_daily`：那是行情 OHLCV 通道（股票为主）；`ods.target_asset_price` 是 39 个跨资产标的的**单值**（价格或收益率）长表，schema 不同源不同，独立成表。
- **不并入** `dwd.macro_indicator`：那是已数值化、去重后的宏观指标；`ods.macro_event_calendar` 是含预测/实际文本的日历事件流，属贴源层。
- 阶段 4 出口校验加一项**维度对账**：`ods.target_asset_price` 的 distinct asset_name 与 `dim_asset_code` 覆盖率差异 = 0（复用源库阶段 4.4 结论）。

---

## 5. P0 决策项（阻塞阶段 1，需用户确认）

| 编号 | 决策点 | 建议方案 | 备选 | 影响 |
|---|---|---|---|---|
| **P0-1** | `财经新闻` 正文 HTML 在 CH 中是否全保留 | **全保留**（LZ4 后约 0.5–0.9 GB，磁盘 1TB 无压力） | 只存纯文本（体积再降约一半，但不可逆） | 900,704 行正文完整性 |
| **P0-2** | `宏观经济日历` 进 CH 还是 MySQL | **CH `ods.macro_event_calendar`**（事件流，时间窗扫描） | MySQL（若只做点查） | 18.6 万行 + 文本三值的存放引擎 |
| **P0-3** | `公众号文章` 进 MySQL 还是 CH | **MySQL `wechat_article`**（万以下业务清单，与维度表同层便于联查） | CH（若后续做全文检索） | 7,218 行清单的引擎归属 |
| **P0-4** | 1,000 个 `全球资金信息摘要.md` 是否本次入库 | **本次不动**，列为可选阶段 5（MinIO 原文 + CH 元数据索引） | 本次一并入 | 范围 |
| **P0-5** | 新表命名/列名语言 | **英文表名列名 + 中文 COMMENT**（与既有表一致），中英映射登记 `dataset_contract` 与血缘 | 沿用源库中文表名列名 | 全栈命名一致性 vs 与数据字典直读一致性 |
| **P0-6** | 灌库执行位置 | **宿主机 Python 脚本**（沿用 `import_sqlite_market_bar.py` 模式，手动跑） | 塞进 ingestion-worker 容器调度 | 运维边界；worker 容器注释已限定「全量重建走本机脚本」 |

> **默认执行策略**：阶段 1 开始前未获答复的项，按「建议方案」执行，并在 `quartdb_import_log.remark` 标注 `按默认方案执行`；所有阶段可无损重跑。

---

## 6. 分阶段执行 TODO（全部待确认后执行）

### 阶段 0 — 决策与 DDL 落地（等待 P0 确认）

- [ ] P0-1 ~ P0-6 逐项确认
- [ ] CH DDL 落文件：`deploy/clickhouse/init/02_quartdb.sql`（§4.1–4.6 汇总）
- [ ] MySQL DDL 落文件：`deploy/mysql/init/05_quartdb_dim.sql`（§4.7）
- [ ] `dataset_contract` 登记 8 条新数据集记录（含 data_class 分级：语料类 INTERNAL、维度 PUBLIC）
- [ ] 出口校验：文件就绪，未对运行库执行任何变更

### 阶段 1 — 手动建表（栈在运行，卷非空，必须手动）

- [ ] CH 建表（§6.1 命令），`SHOW TABLES FROM ods` 见 6 张新表
- [ ] MySQL 建表（§6.1 命令），`SHOW TABLES` 见 3 张新表
- [ ] 写入前 `SYSTEM DROP MARK CACHE`、`SYSTEM DROP UNCOMPRESSED CACHE`（大表灌库前置，沿用 lowmem 三件套）
- [ ] 出口校验：`system.tables` 行数 = 6；`information_schema` 行数 = 3

### 阶段 2 — MySQL 小表（2 张，万行级，分钟级）

- [ ] M1 `资产代码对照` → `dim_asset_code`，40/40
- [ ] M2 `公众号文章` → `wechat_article`，7,218/7,218
- [ ] 出口校验：C1/C3/C5(50 行抽样)/C7 全通过

### 阶段 3 — CH 数值时序 + 事件流（4 张，按体量从小到大）

- [ ] C1 `商品期货日成交额` → `ods.fut_daily_turnover`，1,924/1,924
- [ ] C2 `指标集1_数据` → `ods.indicator_set1`，292,949/292,949
- [ ] C3 `目标资产价格` → `ods.target_asset_price`，314,318/314,318
      - 子校验：distinct asset_name=39；与 `dim_asset_code` 覆盖率差异 = 0
- [ ] C4 `宏观经济日历` → `ods.macro_event_calendar`，185,753/185,753
- [ ] 出口校验：四表 C1/C3/C5(200 行抽样)/C6(数值 SUM/MAX/MIN 与源一致)/C7 全通过；`occur_at` 解析失败行数 = 0

### 阶段 4 — CH 文本语料（2 张，重点防内存顶穿）

- [ ] C5 `科技_海外社媒推文` → `ods.social_tweet_tech`，41,413/41,413
      - 大整数无损：推文编号等 7 列 `str(int(x))==x` 抽样 3,000 行 0 丢失（C8）
- [ ] C6 `财经新闻` → `ods.news_corpus`，900,704/900,704（2 万行/片，灌前 drop cache，观察容器内存水位）
- [ ] 出口校验：两表 C1/C3/C5(200 行)/C7 全通过；正文 U+FFFD 乱码 13 处**原样保留**并专项标注（源固有，非导入损失）

### 阶段 5（可选，需 P0-4 确认）— 研报 md 入库

- [ ] MinIO 建 bucket（如 `research-flow-md`），1,000 个 md 原文上传，对象键 = 相对路径
- [ ] CH 建 `ods.research_flow_md_meta`（date/机构/标题/对象键/字数），1,000/1,000
- [ ] `dataset_contract` 登记 `research_doc.flow_md`，分级 RESTRICTED（合同限制二次分发先例）

### 阶段 6 — 全局校验与汇总报告

- [ ] 8 表行数与源库逐一对齐（合计 1,744,319）
- [ ] 校验矩阵 C1–C9 汇总 0 不通过，结果写入批次日志
- [ ] 输出 `quartDB_分类入库汇总报告.md`
- [ ] 出口校验：CH `system.tables` 6 新表行数核对 + MySQL 3 新表行数核对 + 报告发布

---

## 6.1 手动建表命令（阶段 1 用，勿依赖容器初始化机制）

```bash
# ClickHouse（Windows Git Bash，仓库根目录）
source .env 2>/dev/null || true
docker exec -i ch-regime clickhouse-client --user "$CH_USER" --password "$CH_PASSWORD" \
    < deploy/clickhouse/init/02_quartdb.sql

# MySQL
docker exec -i mysql-regime mysql -uroot -p"$MYSQL_ROOT_PASSWORD" regime \
    < deploy/mysql/init/05_quartdb_dim.sql
```

---

## 7. ETL 通道与脚本规划（待阶段 0 后编写）

| 脚本（拟放 `quartDB/_etl/`） | 职责 | 关键点 |
|---|---|---|
| `mig_common.py` | 读 `.env`、SQLite 流式游标、CH HTTP 客户端、MySQL pymysql 连接、批次日志写 `quartdb_import_log` | 复用既有脚本模式；`sqlite3` 按 `rowid` 分片游标，内存常数 |
| `mig_mysql_dim.py` | 阶段 2（M1/M2） | executemany 5,000/批 |
| `mig_ch_series.py` | 阶段 3（C1–C4） | TSV 批量 INSERT，20,000 行/片；日期文本预校验（非法日期计数先行上报） |
| `mig_ch_corpus.py` | 阶段 4（C5/C6） | 同上 + 每片后检查容器内存；`\n \t \\` 反斜杠转义 |
| `mig_verify.py` | 各阶段出口校验 | 实现 C1–C9，结果写批次日志 |

- **迁移顺序**：目标表先建空表 → 脚本幂等重跑（重跑前 CH `DROP PARTITION`/MySQL `DELETE` 按 source_file 精确清）→ 全部完成后统一校验。
- **NULL 语义**：源 NULL 原样；空串不转 NULL（R1 保真约定沿用）。
- **大整数**：一律 String 通道，过 `str(int(x))==x` 校验（C8）。

---

## 8. 校验矩阵（沿用阶段一 C1–C9，跨引擎适配）

| 校验项 | 跨引擎方法 | 通过标准 |
|---|---|---|
| C1 行数一致 | 源 `SELECT count(*)` vs 目标 count | 相等 |
| C2 列数一致 | 源字段数 vs 目标列数（扣除溯源/技术列） | 相等 |
| C3 主键/唯一键唯一 | MySQL 唯一索引；CH `count() = uniqExact(业务键)` | 相等 |
| C4 NULL 一致 | 源逐列 NULL 计数 vs 目标（CH 侧仅 4.2/4.3 共 4 列含 NULL，须用 Nullable） | 相等 |
| C5 抽样值比对 | 随机 50 行（大表 200 行）逐字段比对 | 0 不一致 |
| C6 聚合比对 | 数值列 SUM/MAX/MIN、日期区间 | 一致 |
| C7 编码无损 | 往返含中文/emoji 字段，禁 U+FFFD（新闻 13 处源固有除外，标注） | 0 替换 |
| C8 大整数无损 | `str(int(v))==源串`（推文 7 列） | 0 不一致 |
| C9 完整性 | CH `CHECK TABLE`；MySQL `CHECKSUM TABLE` | 通过 |

---

## 9. 风险与应对

| 风险 | 影响 | 应对 |
|---|---|---|
| R1 新闻灌库顶穿 CH 1000MB 硬上限 | INSERT 被拒，容器抖动 | 2 万行/片 + 灌前 drop cache + 每片间隔观察 `system.metrics` 内存；超限则降至 5,000 行/片 |
| R2 新闻正文含换行/制表符 | TSV 解析串行 | 反斜杠转义三字符；导入后用 C5 抽样 200 行逐字段比对兜底 |
| R3 `occur_at`/`created_at` 文本存在非法日期 | CH `toDateTime` 抛错 | 加载脚本先 `SELECT` 采样全量扫描非法格式计数（只读不上锁），超标则按 §4.5 降级方案改 DDL |
| R4 重跑产生重复数据 | 行数翻倍 | 幂等三件套：按 source_file 精确清 + DROP PARTITION + 批次日志状态机 |
| R5 MySQL 容器内存（640m） | 灌 7,218 行小表无压力；**严禁**把新闻/推文塞 MySQL | 分类总表 §3.2 已分流，评审时重点确认 |
| R6 卷非空导致重启不执行新 DDL | 误以为表已建，灌库报错 | §6.1 手动执行并设阶段 1 出口校验 |
| R7 ingestion-worker 挂载 `.:/workspace` 可整库写 | 误触发线上变更 | 灌库脚本只跑宿主机；worker 的调度范围不动 quartDB.db |

## 10. 回滚方案

- **单表回滚**：CH `DROP TABLE ods.<t>` 或 `ALTER TABLE ... DROP PARTITION`；MySQL `DROP TABLE` 或按 `source_file` DELETE；重跑对应脚本即恢复。
- **整体回滚**：8 张新表全部 DROP + `dataset_contract` 删登记，源 `quartDB.db` 不动，零损失。
- **SQLite 源库保护**：迁移全程只读打开（`mode=ro` URI），任何脚本不得对 `quartDB.db` 写。
