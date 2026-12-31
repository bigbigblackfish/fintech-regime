/** 关于页文案与下方技术栈表（静态展示） */

/** 五列：容器名对齐 compose container_name；运行说明含镜像、宿主机端口或挂载等非容器说明 */
export const ABOUT_TABLE_HEADERS = ['组件', '版本', '作用', '容器名', '运行说明']

export const ABOUT_INTRO = {
  title: '关于本平台',
  paragraphs: [
    '金融市场状态识别与智能投研平台，面向投资分析人员与研究人员，提供市场状态（牛/熊/震荡）、方向判断与证据链展示。',
    '支持多源数据接入与质量治理，输出可解释的状态判定与投研结论；全流程遵循数据分级、适当性披露与操作审计要求。',
    '看板、数据接入与合规能力在同一工作台呈现，便于研究团队协同研判与复盘。',
  ],
}

export const TECH_STACK_LAYERS = [
  {
    layer: '数据底座',
    components: [
      { name: 'ClickHouse', version: '24.3', role: '时序行情、特征宽表、质量探针、状态判定（ODS/DWS/ADS）', container: 'ch-regime', deploy: 'clickhouse/clickhouse-server:24.3 · HTTP 8123 / Native 9000' },
      { name: 'MySQL', version: '8.0', role: '元数据、血缘、特征注册、审计、采集调度与作业队列', container: 'mysql-regime', deploy: 'mysql:8.0 · 3306' },
      { name: 'Redis', version: '7.2', role: '特征热缓存、接口限流计数', container: 'redis-regime', deploy: 'redis:7.2-alpine · 6379' },
      { name: 'Kafka', version: '3.7', role: '流式入库消息总线（KRaft 单节点）', container: 'kafka-regime', deploy: 'apache/kafka:3.7.0 · 9092' },
      { name: 'MinIO', version: 'RELEASE.2024+', role: '对象存储（研报 PDF、报告落盘等）', container: 'minio-regime', deploy: 'minio/minio · 宿主机 API 9002 / Console 9001' },
    ],
  },
  {
    layer: '流计算',
    components: [
      { name: 'Apache Flink', version: '1.18', role: 'Kafka → ClickHouse 流式写入与 checkpoint', container: 'flink-jm · flink-tm', deploy: 'flink:1.18-scala_2.12-java17' },
    ],
  },
  {
    layer: '服务层',
    components: [
      { name: 'data-svc', version: '0.1.0 · Python 3.11', role: '行情、数据接入、质量、血缘 API（FastAPI）', container: 'data-svc', deploy: '自建镜像 · 8001' },
      { name: 'feature-svc', version: '0.1.0 · Python 3.11', role: '特征、Regime 判定、JWT 登录', container: 'feature-svc', deploy: '自建镜像 · 8002' },
      { name: 'alert-svc', version: '0.1.0 · Python 3.11', role: '预警规则与 WebSocket 推送', container: 'alert-svc', deploy: '自建镜像 · 8003' },
      { name: 'compliance-svc', version: '0.1.0 · Python 3.11', role: '数据分级、披露检查、审计查询', container: 'compliance-svc', deploy: '自建镜像 · 8004' },
    ],
  },
  {
    layer: '应用层',
    components: [
      { name: 'Web 前端', version: 'Vite 5 · React 18 · Node 20', role: '投研看板、数据接入；开发模式同源反代 API', container: 'web-regime', deploy: 'node:20-alpine · 5173' },
      { name: 'ingestion-worker', version: 'Python 3 · Alpine', role: '消费 ingestion_job，执行 MCP/ETL 流水线', container: 'ingestion-worker', deploy: 'deploy/ingestion-worker · 挂载仓库' },
    ],
  },
  {
    layer: '外部数据',
    components: [
      { name: 'MCP 网关', version: '配置驱动', role: '冈底斯行情/指数、聚源宏观与研报等（configs/mcp_servers.json）', deploy: 'ingestion-worker 进程内调用，非独立容器' },
    ],
  },
]
