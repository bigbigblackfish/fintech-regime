# -*- coding: utf-8 -*-
"""quartDB 表结构定义（中文表名/字段名 + 数据字典来源映射）"""
from common import conn, now, col_def

SCHEMA = {
    '公众号文章': [
        col_def('行序号', 'int', src='（自增）', desc='技术主键'),
        col_def('日期', 'date', src='日期', desc='YYYY-MM-DD'),
        col_def('链接', 'text', src='链接', desc='微信原文URL'),
        col_def('文章标题', 'text', src='文章标题'),
        col_def('相关方', 'text', src='相关方', desc='公众号名称'),
        col_def('来源文件', 'text'),
        col_def('来源工作表', 'text'),
        col_def('源行号', 'int'),
    ],
    '商品期货日成交额': [
        col_def('行序号', 'int', src='（自增）'),
        col_def('日期', 'date', src='日期'),
        col_def('成交额万亿元', 'real', src='成交额（万亿元）'),
        col_def('来源文件', 'text'),
        col_def('来源工作表', 'text'),
        col_def('源行号', 'int'),
    ],
    '资产代码对照': [
        col_def('行序号', 'int', src='（自增）'),
        col_def('大类', 'text', src='大类'),
        col_def('名称', 'text', src='名称'),
        col_def('Wind代码', 'text', src='Wind代码'),
        col_def('字段', 'text', src='字段'),
        col_def('交易日历', 'text', src='交易日历'),
        col_def('起始', 'text', src='起始'),
        col_def('结束', 'text', src='结束'),
        col_def('条数', 'int', src='条数'),
        col_def('状态', 'text', src='状态'),
        col_def('备注', 'text', src='备注'),
        col_def('来源文件', 'text'),
        col_def('源行号', 'int'),
    ],
    '宏观经济日历': [
        col_def('行序号', 'int', src='（自增）'),
        col_def('指标名称', 'text', src='IndicatorName'),
        col_def('发生日期', 'datetime_text', src='OccurDate', desc='原样 YYYY-MM-DD HH:MM:SS'),
        col_def('发生时间', 'text', src='OccurTime', desc='如 6:30'),
        col_def('国家编码', 'int', src='HomeCountry', desc='40个整数编码'),
        col_def('前值', 'text', src='IndicatorFormer', desc='保留「36.3(初值35.9)」等非纯数字写法'),
        col_def('预测值', 'text', src='IndicatorForecast'),
        col_def('实际值', 'text', src='IndicatorFact'),
        col_def('来源文件', 'text'),
        col_def('来源工作表', 'text'),
        col_def('源行号', 'int'),
    ],
    '目标资产价格': [
        col_def('行序号', 'int', src='（自增）'),
        col_def('标的名称', 'text', src='文件名(去.csv)', desc='如 沪深300/WTI原油'),
        col_def('日期', 'date', src='date'),
        col_def('数值列名', 'text', src='close/yield', desc='区分价格与收益率'),
        col_def('数值', 'real', src='close/yield的值'),
        col_def('来源文件', 'text'),
        col_def('源行号', 'int'),
    ],
    '指标集1_数据': [
        col_def('行序号', 'int', src='（自增）'),
        col_def('指标编号', 'text', src='sheet名 X01..X31'),
        col_def('日期', 'date', src='日期'),
        col_def('序列序号', 'text', src='序列1..序列6', desc='保留原列名'),
        col_def('数值', 'real', src='单元格值'),
        col_def('来源文件', 'text'),
        col_def('来源工作表', 'text'),
        col_def('源行号', 'int'),
    ],
    '科技_海外社媒推文': [
        col_def('行序号', 'int', src='（自增）', desc='技术主键'),
        col_def('记录编号', 'int', src='id', desc='业务主键(唯一)'),
        col_def('推文编号', 'bigint', src='tweet_id'),
        col_def('用户平台编号', 'bigint', src='twitter_user_id'),
        col_def('用户名', 'text', src='user_name'),
        col_def('作者显示名', 'text', src='author_display_name'),
        col_def('推文链接', 'text', src='url'),
        col_def('正文', 'text', src='text'),
        col_def('推文类型', 'text', src='tweet_type'),
        col_def('采集来源', 'text', src='source'),
        col_def('语言', 'text', src='lang'),
        col_def('是否回复', 'int', src='is_reply'),
        col_def('是否转推', 'int', src='is_retweet'),
        col_def('是否引用', 'int', src='is_quote'),
        col_def('会话编号', 'bigint', src='conversation_id'),
        col_def('回复目标推文编号', 'bigint', src='in_reply_to_tweet_id'),
        col_def('回复目标用户编号', 'bigint', src='in_reply_to_user_id'),
        col_def('转推原文', 'text', src='retweeted_tweet_raw'),
        col_def('引用原文', 'text', src='quoted_tweet_raw'),
        col_def('平台创建时间', 'text', src='created_at_twitter'),
        col_def('点赞数', 'int', src='like_count'),
        col_def('回复数', 'int', src='reply_count'),
        col_def('转推数', 'int', src='retweet_count'),
        col_def('引用数', 'int', src='quote_count'),
        col_def('浏览数', 'int', src='view_count'),
        col_def('收藏数', 'int', src='bookmark_count'),
        col_def('来源标识', 'text', src='origin'),
        col_def('历史任务编号', 'bigint', src='history_job_id'),
        col_def('首次采集时间', 'text', src='first_collected_at'),
        col_def('最后快照时间', 'text', src='last_snapshot_at'),
        col_def('最后快照任务编号', 'bigint', src='last_snapshot_job_id'),
        col_def('记录创建时间', 'text', src='created_at'),
        col_def('记录更新时间', 'text', src='updated_at'),
        col_def('来源文件', 'text'),
        col_def('源行号', 'int'),
    ],
    '财经新闻': [
        col_def('行序号', 'int', src='（自增）'),
        col_def('新闻编号', 'int', src='col0', desc='推断'),
        col_def('标题', 'text', src='col1', desc='推断'),
        col_def('正文内容', 'text', src='col2', desc='推断，HTML'),
        col_def('信息来源', 'text', src='col3', desc='推断'),
        col_def('标记位', 'int', src='col4', desc='推断，采样全0'),
        col_def('扩展数据', 'text', src='col5', desc='推断，空或[]'),
        col_def('关联个股', 'text', src='col6', desc='推断，JSON'),
        col_def('发布时间戳', 'int', src='col7', desc='推断，unix秒'),
        col_def('更新时间戳', 'int', src='col8', desc='推断，unix秒'),
        col_def('日期', 'text', src='col9', desc='推断'),
        col_def('分类编号', 'int', src='col10', desc='推断'),
        col_def('原始行序号', 'int', src='源物理记录号', desc='溯源用'),
        col_def('来源文件', 'text'),
    ],
}

TABLE_DESC = {
    '公众号文章': '公众号文章清单（公众号.xlsx）',
    '商品期货日成交额': '商品期货每日成交额（商品期货日成交额.xlsx）',
    '资产代码对照': '目标资产代码对照维度表（代码对照.csv）',
    '宏观经济日历': '全球宏观经济指标日历（日历数据.xlsx）',
    '目标资产价格': '目标资产价格/收益率时序（目标资产价格变量/*.csv）',
    '指标集1_数据': '指标集1 多序列时序（指标集1_数据.xlsx，长表）',
    '科技_海外社媒推文': '海外科技社媒推文（科技.csv）',
    '财经新闻': '财经新闻（新闻.csv，无表头）',
}

def build():
    from common import create_tables
    create_tables(SCHEMA)
    c = conn(False)
    for t, cols in SCHEMA.items():
        for i, x in enumerate(cols, start=1):
            c.execute('INSERT OR REPLACE INTO 数据字典(表名,字段序号,字段名,字段类型,来源文件,源表或源列,可否为空,说明) '
                      'VALUES(?,?,?,?,?,?,?,?)',
                      (t, i, x['name'], x['kind'], TABLE_DESC.get(t, ''), x['src'] or '',
                       '可空' if x['nullable'] else '非空', x['desc'] or ''))
    c.commit(); c.close()

if __name__ == '__main__':
    build()
    print('schema built, tables=', len(SCHEMA))
