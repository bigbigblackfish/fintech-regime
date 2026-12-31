-- 已有库把新闻正文从 TEXT 放宽到 MEDIUMTEXT。
-- 采集不再按 200/300 字截断，全文留在 summary。

ALTER TABLE ods_news
  MODIFY summary MEDIUMTEXT NULL COMMENT '正文全文，采集不截断';

ALTER TABLE ods_news_backup
  MODIFY summary MEDIUMTEXT NULL COMMENT '正文全文，采集不截断';
