# -*- coding: utf-8 -*-
"""阶段4：中小数据量文件入库 + 校验
 公众号文章 / 商品期货日成交额 / 资产代码对照 / 目标资产价格(39) / 宏观经济日历
"""
import os, csv, glob
import openpyxl
from common import conn, load_table, verify_count, verify_pk, verify_nulls, verify_agg, verify_encoding, verify_sample_xlsx, log_check, set_stage
from schema import SCHEMA

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def gen_xlsx(path, sheet, cols):
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb[sheet]
    header = None
    for r in ws.iter_rows(values_only=True):
        header = r; break
    idx = {name: i for i, name in enumerate(header)}
    ri = 0
    for r in ws.iter_rows(values_only=True):
        ri += 1
        if ri == 1:
            continue
        out = []
        for x in cols:
            if x['name'] == '行序号':
                out.append(None)
            elif x['name'] == '来源文件':
                out.append(os.path.basename(path))
            elif x['name'] == '来源工作表':
                out.append(sheet)
            elif x['name'] == '源行号':
                out.append(ri - 1)
            else:
                s = x['src']
                out.append(r[idx[s]] if (s in idx and idx[s] < len(r)) else None)
        yield out
    wb.close()

def gen_csv(path, cols, has_header=True, enc='utf-8-sig'):
    with open(path, 'r', encoding=enc, errors='strict', newline='') as f:
        rd = csv.reader(f)
        header = next(rd) if has_header else None
        idx = {name: i for i, name in enumerate(header)} if header else None
        ri = 0
        for row in rd:
            ri += 1
            out = []
            for x in cols:
                if x['name'] == '行序号':
                    out.append(None)
                elif x['name'] == '来源文件':
                    out.append(os.path.basename(path))
                elif x['name'] == '源行号':
                    out.append(ri)
                else:
                    s = x['src']
                    if idx is not None and s in idx:
                        out.append(row[idx[s]] if idx[s] < len(row) else None)
                    else:
                        out.append(None)
            yield out

def gen_price():
    d = os.path.join(BASE, '目标资产价格变量')
    for path in sorted(glob.glob(os.path.join(d, '*.csv'))):
        b = os.path.basename(path)
        if b == '代码对照.csv':
            continue
        name = b[:-4]
        with open(path, 'r', encoding='utf-8-sig', errors='strict', newline='') as f:
            rd = csv.reader(f); hdr = next(rd); valcol = hdr[1]
            ri = 0
            for row in rd:
                ri += 1
                yield [None, name, row[0] if len(row) > 0 else None, valcol,
                       row[1] if len(row) > 1 else None, b, ri]

def run(name, table, gen, expect, file_label=None, text_cols=None, sample_sheet=None, pk='行序号'):
    set_stage(f'阶段4导入中：{table}')
    cols = SCHEMA[table]
    c = conn()
    cnt, src_null, agg = load_table(c, table, cols, gen)
    c.close()
    print(f'[{table}] 入库 {cnt} 行（期望 {expect}）')
    ok1, n = verify_count('B4', table, expect)
    verify_pk('B4', table, pk)
    verify_nulls('B4', table, cols, src_null)
    verify_agg('B4', table, cols, agg)
    if text_cols:
        verify_encoding('B4', table, text_cols)
    # 抽样比对：按源表头映射回查
    if sample_sheet and file_label:
        wb = openpyxl.load_workbook(file_label, read_only=True, data_only=True)
        header = next(wb[sample_sheet].iter_rows(values_only=True))
        wb.close()
        hidx = {h: i for i, h in enumerate(header)}
        col_map = [(x['name'], hidx[x['src']]) for x in cols
                   if x['name'] not in ('行序号', '来源文件', '来源工作表', '源行号')
                   and x['src'] in hidx]
        verify_sample_xlsx('B4', table, file_label, sample_sheet, cols, col_map, n=50)
    log_check('B4', table, 'C0导入完成', expect, cnt, ok1)
    return cnt

# 1) 公众号文章
run('公众号', '公众号文章',
    gen_xlsx(os.path.join(BASE, '公众号.xlsx'), '公众号', SCHEMA['公众号文章']),
    expect=7218, file_label=os.path.join(BASE, '公众号.xlsx'),
    text_cols=['链接', '文章标题', '相关方'],
    sample_sheet='公众号')

# 2) 商品期货日成交额
run('商品期货', '商品期货日成交额',
    gen_xlsx(os.path.join(BASE, '商品期货日成交额.xlsx'), 'Sheet1', SCHEMA['商品期货日成交额']),
    expect=1924, file_label=os.path.join(BASE, '商品期货日成交额.xlsx'),
    text_cols=[], sample_sheet='Sheet1')

# 3) 资产代码对照
run('代码对照', '资产代码对照',
    gen_csv(os.path.join(BASE, '目标资产价格变量', '代码对照.csv'), SCHEMA['资产代码对照'], has_header=True),
    expect=40, text_cols=['大类', '名称', 'Wind代码', '字段', '交易日历', '起始', '结束', '状态', '备注'])

# 4) 目标资产价格（39 文件）
c = conn()
cnt, src_null, agg = load_table(c, '目标资产价格', SCHEMA['目标资产价格'], gen_price())
c.close()
print(f'[目标资产价格] 入库 {cnt} 行（期望 314318）')
verify_count('B4', '目标资产价格', 314318)
verify_nulls('B4', '目标资产价格', SCHEMA['目标资产价格'], src_null)
verify_agg('B4', '目标资产价格', SCHEMA['目标资产价格'], agg)
# 覆盖率校验：标的名称 vs 资产代码对照.名称
c = conn()
facts = set(r[0] for r in c.execute('SELECT DISTINCT 标的名称 FROM 目标资产价格'))
dims = set(r[0] for r in c.execute('SELECT DISTINCT 名称 FROM 资产代码对照'))
miss = facts - dims; extra = dims - facts
c.close()
log_check('B4', '目标资产价格', 'C4a维度覆盖-fact\\dim', len(facts), len(dims), len(miss) == 0)
log_check('B4', '目标资产价格', 'C4a维度覆盖-缺失fact', 0, len(miss), len(miss) == 0)
if miss:
    print('  资产代码对照中缺失的标的:', sorted(miss))
print(f'[目标资产价格] 标的种类={len(facts)}, 维度表={len(dims)}, 缺失={sorted(miss)}')

# 5) 宏观经济日历
run('日历', '宏观经济日历',
    gen_xlsx(os.path.join(BASE, '日历数据.xlsx'), 'Sheet1', SCHEMA['宏观经济日历']),
    expect=185753, file_label=os.path.join(BASE, '日历数据.xlsx'),
    text_cols=['指标名称', '发生时间', '前值', '预测值', '实际值'],
    sample_sheet='Sheet1')

set_stage('阶段4完成：中小文件全部入库+校验；进入阶段5指标集')
print('阶段4 完成')
