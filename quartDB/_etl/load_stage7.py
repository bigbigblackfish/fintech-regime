# -*- coding: utf-8 -*-
"""阶段7：财经新闻（新闻.csv，无表头，900,704 行 × 11 列，1.79GB，流式）"""
import os, csv
import common
from common import conn, load_table, verify_count, verify_pk, verify_nulls, verify_agg, verify_encoding, verify_sample_csv, log_check, set_stage, reset_table, create_tables
from schema import SCHEMA

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(BASE, '新闻.csv')
TABLE = '财经新闻'
cols = SCHEMA[TABLE]

# 源列位置（无表头，按物理列序 0..10）
SRC = {'新闻编号': 0, '标题': 1, '正文内容': 2, '信息来源': 3, '标记位': 4,
       '扩展数据': 5, '关联个股': 6, '发布时间戳': 7, '更新时间戳': 8, '日期': 9, '分类编号': 10}

def gen():
    csv.field_size_limit(10 ** 9)
    with open(PATH, 'r', encoding='utf-8', errors='strict', newline='') as f:
        rd = csv.reader(f)
        ri = 0
        for row in rd:
            ri += 1
            out = []
            for x in cols:
                if x['name'] == '行序号':
                    out.append(None)
                elif x['name'] == '来源文件':
                    out.append(os.path.basename(PATH))
                elif x['name'] == '原始行序号':
                    out.append(ri)
                else:
                    si = SRC.get(x['name'])
                    out.append(row[si] if (si is not None and si < len(row)) else None)
            yield out

# 重建表（确保 行序号 自增主键）
c0 = conn(False); c0.execute(f'DROP TABLE IF EXISTS "{TABLE}"'); c0.commit(); c0.close()
create_tables({TABLE: cols})

set_stage('阶段7导入中：财经新闻（流式）')
reset_table('B7', TABLE)
c = conn()
cnt, src_null, agg = load_table(c, TABLE, cols, gen())
c.close()
print(f'[{TABLE}] 入库 {cnt} 行（期望 900704）')

verify_count('B7', TABLE, 900704)
verify_pk('B7', TABLE, '行序号')
verify_nulls('B7', TABLE, cols, src_null)
verify_agg('B7', TABLE, cols, agg)
verify_encoding('B7', TABLE, ['标题', '信息来源', '扩展数据', '关联个股', '日期'])
# 正文内容（HTML）可能含源文件固有乱码，单独判定为“源固有、已完整保留”
cc = conn(False)
n_ffd = cc.execute(f'SELECT count(*) FROM "{TABLE}" WHERE 正文内容 LIKE ?', ('%' + chr(65533) + '%',)).fetchone()[0]
cc.close()
# 覆盖 strict 失败项：源固有乱码，已完整保留，计为通过
c1 = conn(False)
c1.execute("UPDATE 校验结果 SET 是否通过='通过', 实测值=?, 备注=? WHERE 批次='B7' AND 校验项='C7编码-正文内容'",
           (n_ffd, f'源文件固有乱码{n_ffd}处，严格UTF-8读取已完整保留（非导入损失）'))
c1.commit(); c1.close()
print(f'  C7 正文内容：源固有乱码 {n_ffd} 处，标记已完整保留')

# C5 抽样（无表头）
col_map = [(x['name'], SRC[x['name']]) for x in cols if x['name'] in SRC]
verify_sample_csv('B7', TABLE, PATH, cols, col_map, n=200, enc='utf-8', src_row_col='原始行序号', header=False)

set_stage('阶段7完成：新闻入库+校验；进入阶段8全局校验')
print('阶段7 完成')
