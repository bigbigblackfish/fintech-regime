-- 子菜单权限。幂等。初始勾选不写在本文件里：
-- 重复执行 mysql_apply 时不能把管理员取消过的授权加回去。
-- 首次勾选由 packages/core/iam.py 在 iam_seed 尚无标记时写入。

CREATE TABLE IF NOT EXISTS iam_role
(
    role_code    VARCHAR(32)  NOT NULL,
    display_name VARCHAR(64)  NOT NULL,
    enabled      TINYINT(1)   NOT NULL DEFAULT 1,
    protected    TINYINT(1)   NOT NULL DEFAULT 0,
    created_at   DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (role_code)
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4
  COLLATE = utf8mb4_0900_ai_ci
  COMMENT = '角色。protected=1 的角色不可停用';

CREATE TABLE IF NOT EXISTS iam_user
(
    username      VARCHAR(64)  NOT NULL,
    display_name  VARCHAR(64)  NOT NULL,
    password_hash CHAR(64)     NOT NULL,
    password_salt CHAR(32)     NOT NULL,
    enabled       TINYINT(1)   NOT NULL DEFAULT 1,
    created_at    DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (username)
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4
  COLLATE = utf8mb4_0900_ai_ci
  COMMENT = '登录账号。只存口令哈希';

CREATE TABLE IF NOT EXISTS iam_user_role
(
    username  VARCHAR(64) NOT NULL,
    role_code VARCHAR(32) NOT NULL,
    PRIMARY KEY (username, role_code),
    CONSTRAINT fk_iam_user_role_user FOREIGN KEY (username) REFERENCES iam_user (username),
    CONSTRAINT fk_iam_user_role_role FOREIGN KEY (role_code) REFERENCES iam_role (role_code)
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4
  COLLATE = utf8mb4_0900_ai_ci
  COMMENT = '账号拥有的角色';

CREATE TABLE IF NOT EXISTS iam_menu
(
    menu_code    VARCHAR(64)  NOT NULL,
    group_code   VARCHAR(32)  NOT NULL,
    group_name   VARCHAR(64)  NOT NULL,
    label        VARCHAR(64)  NOT NULL,
    short_label  VARCHAR(16)  NOT NULL,
    sort_no      INT          NOT NULL DEFAULT 0,
    placement    ENUM('side', 'footer') NOT NULL DEFAULT 'side',
    enabled      TINYINT(1)   NOT NULL DEFAULT 1,
    implemented  TINYINT(1)   NOT NULL DEFAULT 1,
    created_at   DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (menu_code)
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4
  COLLATE = utf8mb4_0900_ai_ci
  COMMENT = '子菜单目录。同步不覆盖已有行的名称、分组、排序和启用';

CREATE TABLE IF NOT EXISTS iam_role_menu
(
    role_code VARCHAR(32) NOT NULL,
    menu_code VARCHAR(64) NOT NULL,
    PRIMARY KEY (role_code, menu_code),
    CONSTRAINT fk_iam_grant_role FOREIGN KEY (role_code) REFERENCES iam_role (role_code),
    CONSTRAINT fk_iam_grant_menu FOREIGN KEY (menu_code) REFERENCES iam_menu (menu_code)
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4
  COLLATE = utf8mb4_0900_ai_ci
  COMMENT = '角色可见的子菜单，可见性的唯一来源';

CREATE TABLE IF NOT EXISTS iam_seed
(
    seed_id    VARCHAR(64) NOT NULL,
    applied_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (seed_id)
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4
  COLLATE = utf8mb4_0900_ai_ci
  COMMENT = '一次性种子标记';

INSERT IGNORE INTO iam_role (role_code, display_name, enabled, protected) VALUES
    ('admin', '系统管理员', 1, 1),
    ('analyst', '分析师', 1, 0),
    ('intern', '实习生', 1, 0);

INSERT IGNORE INTO iam_menu
    (menu_code, group_code, group_name, label, short_label, sort_no, placement, enabled, implemented)
VALUES
    -- 2026-12-31 菜单优化：改名+动线排序（见 iam_catalog 注释）
    ('dashboard', 'desk', '投研', '市场特征', '特征', 10, 'side', 1, 1),
    ('lite', 'desk', '投研', '市场概况', '概况', 20, 'side', 1, 1),
    ('invest', 'desk', '投研', '跨资产读数', '读数', 30, 'side', 1, 1),
    ('heatmap', 'desk', '投研', '状态热力图', '热力', 40, 'side', 1, 1),
    -- 2026-12-31：invest-plus 并入 invest 页内视图切换（菜单 8→7）
    ('news', 'desk', '投研', '新闻研报', '资讯', 50, 'side', 1, 1),
    ('browser', 'desk', '投研', '数据浏览器', '浏览', 60, 'side', 1, 1),
    ('gyzq-board', 'desk', '投研', '国元数据', '国元', 70, 'side', 1, 1),
    ('research-macro', 'lab', '研究', '宏观研究', '宏观', 10, 'side', 1, 1),
    ('research-fx', 'lab', '研究', '汇率研究', '汇率', 20, 'side', 1, 1),
    ('research-bond', 'lab', '研究', '债券研究', '债券', 30, 'side', 1, 1),
    ('research-commodity', 'lab', '研究', '商品研究', '商品', 40, 'side', 1, 1),
    ('research-equity', 'lab', '研究', '股票研究', '股票', 50, 'side', 1, 1),
    ('research-models', 'lab', '研究', '模型库', '模型', 60, 'side', 1, 1),
    ('research-cross', 'lab', '研究', '交叉研究', '交叉', 70, 'side', 1, 1),
    ('prepare', 'admin', '系统管理', '演示准备', '准备', 10, 'side', 1, 1),
    ('ingest', 'admin', '系统管理', '数据接入', '接入', 20, 'side', 1, 1),
    ('run-logs', 'admin', '系统管理', '运行日志', '日志', 30, 'side', 1, 1),
    ('api-docs', 'admin', '系统管理', '接口文档', '文档', 40, 'footer', 1, 1),
    ('iam-roles', 'admin', '系统管理', '角色管理', '角色', 50, 'side', 1, 1),
    ('iam-users', 'admin', '系统管理', '账号管理', '账号', 60, 'side', 1, 1),
    ('iam', 'admin', '系统管理', '权限管理', '权限', 70, 'side', 1, 1),
    ('llm-config', 'admin', '系统管理', 'LLM 配置', '模型', 80, 'side', 1, 1),
    ('demo-video', 'admin', '系统管理', '演示视频', '视频', 90, 'side', 1, 1);
