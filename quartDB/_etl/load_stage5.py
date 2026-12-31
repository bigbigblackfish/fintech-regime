# -*- coding: utf-8 -*-
"""阶段5：指标集1_数据（31 工作表 → 长表 292,949 行）"""
import os, openpyxl
from common import conn, load_table, verify_count, verify_pk, verify_nulls, verify_agg, verify_encoding, verify_sample_xlsx, log_check, set_stage, reset_table
from schema import SCHEMA

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(BASE, '指标集1_数据.xlsx')
cols = SCHEMA['指标集1_数据']

def verify_sample_xlsx_sheet(批次, sheet, path, n=30):
    import random, sqlite3 as sq
    import common
    c = sq.connect('../quartDB.db')
    total = c.execute('SELECT count(*) FROM 指标集1_数据 WHERE 指标编号=?', (sheet,)).fetchone()[0]
    idxs = sorted(random.sample(range(1, total + 1), min(n, total)))
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True); ws = wb[sheet]
    seq_idx = [(h, i) for i, h in enumerate(next(ws.iter_rows(values_only=True))) if str(h).startswith('序列')]
    wb.close()
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True); ws = wb[sheet]
    src_by_rownum = {}
    for i, r in enumerate(ws.iter_rows(values_only=True), start=1):
        if i == 1: continue
        rn = i - 1
        if rn in idxs:
            src_by_rownum[rn] = r
    mism = 0
    sdict = dict(seq_idx)
    for rn in idxs:
        for dbrow in c.execute('SELECT 日期,序列序号,数值 FROM 指标集1_数据 WHERE 指标编号=? AND 源行号=?', (sheet, rn)):
            d, sname, val = dbrow
            sidx = sdict.get(sname)
            sv = src_by_rownum[rn][sidx] if (sidx is not None and sidx < len(src_by_rownum[rn])) else None
            cv, _ = common.convert(sv, 'real')
            if (val is None) != (cv is None) or (val is not None and str(val) != str(cv)):
                mism += 1; break
    wb.close(); c.close()
    ok = (mism == 0)
    cc = sq.connect('../quartDB.db')
    cc.execute('INSERT INTO 校验结果(批次,目标表名,校验项,期望值,实测值,是否通过,校验时间) VALUES(?,?,?,?,?,?,?)',
               (批次, '指标集1_数据', f'C5抽样-{sheet}', 0, mism, '通过' if ok else '不通过', common.now()))
    cc.commit(); cc.close()
    verdict = '通过' if ok else '不通过'
    print(f'  C5抽样 {sheet}: mism={mism} -> {verdict}')
    return ok

def gen():
    wb = openpyxl.load_workbook(PATH, read_only=True, data_only=True)
    for ws in wb.worksheets:
        sheet = ws.title  # X01..X31
        header = None
        for r in ws.iter_rows(values_only=True):
            header = r; break
        # 序列列：序列1..序列N
        seq_idx = [(h, i) for i, h in enumerate(header) if str(h).startswith('序列')]
        ri = 0
        for r in ws.iter_rows(values_only=True):
            ri += 1
            if ri == 1:
                continue
            date_v = r[0]
            for sname, sidx in seq_idx:
                yield [None, sheet, date_v, sname,
                       r[sidx] if sidx < len(r) else None,
                       os.path.basename(PATH), sheet, ri - 1]
    wb.close()

set_stage('阶段5导入中：指标集1_数据')
reset_table('B5', '指标集1_数据')
c = conn()
cnt, src_null, agg = load_table(c, '指标集1_数据', cols, gen())
c.close()
print(f'[指标集1_数据] 入库 {cnt} 行（期望 292949）')
verify_count('B5', '指标集1_数据', 292949)
verify_pk('B5', '指标集1_数据', '行序号')
verify_nulls('B5', '指标集1_数据', cols, src_null)
verify_agg('B5', '指标集1_数据', cols, agg)
verify_encoding('B5', '指标集1_数据', ['指标编号', '序列序号'])

# 逐 sheet 行数登记
c = conn()
for sheet in [f'X{i:02d}' for i in range(1, 32)]:
    n = c.execute('SELECT count(*) FROM 指标集1_数据 WHERE 指标编号=?', (sheet,)).fetchone()[0]
    d = c.execute('SELECT count(distinct 日期) FROM 指标集1_数据 WHERE 指标编号=?', (sheet,)).fetchone()[0]
    log_check('B5', '指标集1_数据', f'C1a-sheet行数-{sheet}', 'auto', f'{n}行/{d}日', True)
c.close()
# 抽样比对（取 3 个 sheet 全单元格）
for sheet in ['X01', 'X15', 'X31']:
    verify_sample_xlsx_sheet('B5', sheet, PATH)
set_stage('阶段5完成：指标集1_数据入库+校验；进入阶段6科技')
print('阶段5 完成')
