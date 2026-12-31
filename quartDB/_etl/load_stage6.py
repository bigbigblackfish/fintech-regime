# -*- coding: utf-8 -*-
"""阶段6：科技_海外社媒推文（科技.csv，41,413 行 × 32 列）"""
import os, csv
from common import conn, load_table, verify_count, verify_pk, verify_nulls, verify_agg, verify_encoding, verify_sample_csv, verify_bigint, log_check, set_stage, reset_table, create_tables
from schema import SCHEMA

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(BASE, '科技.csv')
TABLE = '科技_海外社媒推文'
cols = SCHEMA[TABLE]

def gen():
    with open(PATH, 'r', encoding='utf-8-sig', errors='strict', newline='') as f:
        rd = csv.reader(f)
        header = next(rd)
        hidx = {h: i for i, h in enumerate(header)}
        ri = 0
        for row in rd:
            ri += 1
            out = []
            for x in cols:
                if x['name'] == '行序号':
                    out.append(None)
                elif x['name'] == '来源文件':
                    out.append(os.path.basename(PATH))
                elif x['name'] == '源行号':
                    out.append(ri)
                else:
                    s = x['src']
                    out.append(row[hidx[s]] if (s in hidx and hidx[s] < len(row)) else None)
            yield out

set_stage('阶段6导入中：科技_海外社媒推文')
# 重建表 DDL（确保 行序号 为自增主键，与 schema 顺序无关）
c0 = conn(False); c0.execute(f'DROP TABLE IF EXISTS "{TABLE}"'); c0.commit(); c0.close()
create_tables({TABLE: cols})
reset_table('B6', TABLE)
c = conn()
cnt, src_null, agg = load_table(c, TABLE, cols, gen())
c.close()
print(f'[{TABLE}] 入库 {cnt} 行（期望 41413）')
verify_count('B6', TABLE, 41413)
verify_pk('B6', TABLE, '行序号')
verify_nulls('B6', TABLE, cols, src_null)
verify_agg('B6', TABLE, cols, agg)
verify_encoding('B6', TABLE, ['用户名', '作者显示名', '推文链接', '正文', '推文类型', '采集来源', '语言', '转推原文', '引用原文', '平台创建时间', '来源标识', '首次采集时间', '最后快照时间', '记录创建时间', '记录更新时间'])

# C5 抽样
hidx = {}
with open(PATH, 'r', encoding='utf-8-sig', errors='strict', newline='') as f:
    hidx = {h: i for i, h in enumerate(next(csv.reader(f)))}
col_map = [(x['name'], hidx[x['src']]) for x in cols
           if x['name'] not in ('行序号', '来源文件', '源行号') and x['src'] in hidx]
verify_sample_csv('B6', TABLE, PATH, cols, col_map, n=50)

# C8 大整数无损
bigint = [x['name'] for x in cols if x['kind'] == 'bigint']
verify_bigint('B6', TABLE, bigint, n=3000)

set_stage('阶段6完成：科技入库+校验；进入阶段7新闻')
print('阶段6 完成')
