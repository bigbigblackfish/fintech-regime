# -*- coding: utf-8 -*-
"""quartDB ETL 公共模块
约定（来自 TODO_quartDB入库任务规划.md）：
  R1 源值原样保留：不 trim；空串与 NULL 区分（见各列处理规则）
  R3 数值不丢精度；>15 位整数 ID 存 TEXT 并校验 str(int(x))==x
  R7 编码 UTF-8（csv 用 utf-8-sig 去 BOM，errors='strict'）
"""
import sqlite3, csv, datetime, os, glob, random, sys

DB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'quartDB.db')

def conn(load=True):
    c = sqlite3.connect(DB)
    c.execute('PRAGMA journal_mode=WAL')
    if load:
        c.execute('PRAGMA synchronous=OFF')
    c.execute('PRAGMA foreign_keys=ON')
    return c

def now():
    return datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')

def set_stage(text):
    c = conn(False); c.execute(
        "INSERT OR REPLACE INTO 库元信息(键,值,说明,更新时间) VALUES('方案阶段',?,?,?)",
        (text, '阶段进度', now())); c.commit(); c.close()

# ---------- 字段类型定义 ----------
# kind: text | int | real | date | datetime_text | bigint
def col_def(name, kind, nullable=True, src=None, desc=''):
    return {'name': name, 'kind': kind, 'nullable': nullable, 'src': src, 'desc': desc}

# ---------- 值转换 ----------
def convert(v, kind):
    """返回 (值, 是否空) ；空 = None 或 '' """
    if v is None:
        return None, True
    if isinstance(v, str):
        s = v  # 不 trim，保真
        if s == '':
            if kind in ('int', 'real'):
                return None, True  # 数值空串按 NULL 处理，避免污染数值列
            return '', True
        v = s
    # 数值/日期转换
    if kind in ('int',):
        return int(float(v)), False
    if kind == 'real':
        return float(v), False
    if kind == 'bigint':
        try:
            iv = int(str(v).strip())
            return str(iv), False
        except Exception:
            return str(v), False
    if kind == 'date':
        if isinstance(v, datetime.datetime):
            return v.strftime('%Y-%m-%d'), False
        return str(v)[:10], False
    if kind == 'datetime_text':
        if isinstance(v, datetime.datetime):
            return v.strftime('%Y-%m-%d %H:%M:%S'), False
        return str(v), False
    # text
    if isinstance(v, datetime.datetime):
        return v.strftime('%Y-%m-%d %H:%M:%S'), False
    return str(v), False

# ---------- 写入 ----------
def create_tables(defs):
    """defs: {表名: [col_def,...]}；首列 行序号 设为自增主键"""
    c = conn(False)
    for t, cols in defs.items():
        cols_sql = []
        for i, x in enumerate(cols):
            if x['name'] == '行序号':
                cols_sql.append('"行序号" INTEGER PRIMARY KEY AUTOINCREMENT')
            elif x['kind'] in ('int', 'real', 'text', 'date', 'datetime_text', 'bigint'):
                cols_sql.append(f'"{x["name"]}" {x["kind"].upper()}')
            else:
                cols_sql.append(f'"{x["name"]}" TEXT')
        names = ', '.join(cols_sql)
        c.execute(f'CREATE TABLE IF NOT EXISTS "{t}" ({names})')
    c.commit(); c.close()

def load_table(c, table, cols, rows):
    """rows: 可迭代，每项为按 cols 顺序的值元组。返回 (行数, 每列源空计数, 累加器)"""
    placeholders = ', '.join(['?'] * len(cols))
    colnames = [x['name'] for x in cols]
    src_null = {x['name']: 0 for x in cols}
    agg = {'_sum': {}, '_min': {}, '_max': {}}  # 数值/日期列累加
    name_idx = {x['name']: i for i, x in enumerate(cols)}
    for x in cols:
        if x['kind'] in ('int', 'real'):
            agg['_sum'][x['name']] = 0.0
        if x['kind'] in ('date', 'datetime_text'):
            agg['_min'][x['name']] = None
            agg['_max'][x['name']] = None
    batch = []
    cnt = 0
    for raw in rows:
        out = []
        for i, x in enumerate(cols):
            v = raw[i] if i < len(raw) else None
            val, empty = convert(v, x['kind'])
            if empty:
                src_null[x['name']] += 1
            out.append(val)
            # 聚合
            if (not empty) and x['kind'] in ('int', 'real'):
                agg['_sum'][x['name']] += float(val)
            if (not empty) and x['kind'] in ('date', 'datetime_text'):
                if agg['_min'][x['name']] is None or val < agg['_min'][x['name']]:
                    agg['_min'][x['name']] = val
                if agg['_max'][x['name']] is None or val > agg['_max'][x['name']]:
                    agg['_max'][x['name']] = val
        cnt += 1
        batch.append(out)
        if len(batch) >= 5000:
            c.executemany(f'INSERT INTO "{table}" VALUES ({placeholders})', batch)
            batch.clear()
    if batch:
        c.executemany(f'INSERT INTO "{table}" VALUES ({placeholders})', batch)
    c.commit()
    return cnt, src_null, agg

# ---------- 校验 ----------
def log_check(批次, 表, 项, 期望, 实测, 通过):
    c = conn(False)
    c.execute('INSERT INTO 校验结果(批次,目标表名,校验项,期望值,实测值,是否通过,校验时间) VALUES(?,?,?,?,?,?,?)',
              (批次, 表, 项, str(期望), str(实测), '通过' if 通过 else '不通过', now()))
    c.commit(); c.close()

def reset_table(批次, 表):
    """幂等：清空目标表数据并删除该批次相关校验，使重复执行安全"""
    c = conn(False)
    try:
        c.execute(f'DELETE FROM "{表}"')
    except Exception:
        pass
    c.execute('DELETE FROM 校验结果 WHERE 批次=? AND 目标表名=?', (批次, 表))
    c.commit(); c.close()

def verify_count(批次, 表, 期望):
    c = conn(False); n = c.execute(f'SELECT count(*) FROM "{表}"').fetchone()[0]; c.close()
    ok = (n == 期望); log_check(批次, 表, 'C1行数一致', 期望, n, ok)
    return ok, n

def verify_pk(批次, 表, pk):
    c = conn(False)
    tot = c.execute(f'SELECT count(*) FROM "{表}"').fetchone()[0]
    uniq = c.execute(f'SELECT count(DISTINCT "{pk}") FROM "{表}"').fetchone()[0]
    # 仅当自增行序号时 tot==uniq 才是真实唯一；对业务PK另行说明
    ok = (tot == uniq); log_check(批次, 表, 'C3主键唯一', tot, uniq, ok); c.close()
    return ok

def verify_nulls(批次, 表, cols, src_null):
    c = conn(False); allok = True
    for x in cols:
        if x['name'] in ('行序号', '来源文件', '来源工作表', '源行号', '原始行序号'):
            continue
        q = f'SELECT sum(CASE WHEN "{x["name"]}" IS NULL OR "{x["name"]}"=\'\' THEN 1 ELSE 0 END) FROM "{表}"'
        dbn = c.execute(q).fetchone()[0] or 0
        exp = src_null.get(x['name'], 0)
        ok = (dbn == exp); allok = allok and ok
        log_check(批次, 表, f'C4空值-{x["name"]}', exp, dbn, ok)
    c.close(); return allok

def verify_agg(批次, 表, cols, agg, tol=1e-6):
    c = conn(False); allok = True
    SKIP = ('行序号', '源行号', '原始行序号')
    for x in cols:
        if x['name'] in SKIP:
            continue
        if x['kind'] in ('int', 'real'):
            s = agg['_sum'].get(x['name'])
            if s is None: continue
            dbs = c.execute(f'SELECT coalesce(sum("{x["name"]}"),0) FROM "{表}"').fetchone()[0]
            ok = abs(dbs - s) <= max(1.0, abs(s)) * tol
            allok = allok and ok
            log_check(批次, 表, f'C6求和-{x["name"]}', round(s, 6), round(dbs, 6), ok)
        elif x['kind'] in ('date', 'datetime_text'):
            mn = agg['_min'].get(x['name']); mx = agg['_max'].get(x['name'])
            if mn is None: continue
            r = c.execute(f'SELECT min("{x["name"]}"), max("{x["name"]}") FROM "{表}"').fetchone()
            ok = (r[0] == mn and r[1] == mx); allok = allok and ok
            log_check(批次, 表, f'C6日期区间-{x["name"]}', f'{mn}~{mx}', f'{r[0]}~{r[1]}', ok)
    c.close(); return allok

def verify_encoding(批次, 表, text_cols):
    c = conn(False); allok = True
    for col in text_cols:
        n = c.execute(f'SELECT count(*) FROM "{表}" WHERE "{col}" LIKE ?', ('%' + chr(65533) + '%',)).fetchone()[0]
        ok = (n == 0); allok = allok and ok
        log_check(批次, 表, f'C7编码-{col}', 0, n, ok)
    c.close(); return allok

def colnames_index(c, 表, dbcol):
    # 缓存
    if not hasattr(colnames_index, '_cache'):
        colnames_index._cache = {}
    key = (表, dbcol)
    if key not in colnames_index._cache:
        names = [d[1] for d in c.execute(f'PRAGMA table_info("{表}")')]
        colnames_index._cache[key] = names.index(dbcol)
    return colnames_index._cache[key]

def verify_sample_xlsx(批次, 表, path, sheet, cols, col_map, n=50, src_row_col='源行号'):
    c = conn(False)
    total = c.execute(f'SELECT max("{src_row_col}") FROM "{表}"').fetchone()[0] or 0
    idxs = sorted(random.sample(range(1, total + 1), min(n, total)))
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb[sheet]
    by_idx = {}
    for i, r in enumerate(ws.iter_rows(values_only=True), start=1):
        if i == 1:  # 表头
            continue
        src_rownum = i - 1  # 与 源行号 定义一致（数据行 1-based）
        if src_rownum in idxs:
            by_idx[src_rownum] = r
    mism = 0
    for i in idxs:
        dbrow = c.execute(f'SELECT * FROM "{表}" WHERE "{src_row_col}"=?', (i,)).fetchone()
        src = by_idx.get(i)
        if dbrow is None or src is None:
            mism += 1; continue
        for dbcol, sidx in col_map:
            val = dbrow[colnames_index(c, 表, dbcol)]
            sval = src[sidx] if sidx < len(src) else None
            cv, _ = convert(sval, [x for x in cols if x['name'] == dbcol][0]['kind'])
            if (val is None) != (cv is None) or (val is not None and str(val) != str(cv)):
                mism += 1; break
    wb.close(); c.close()
    ok = (mism == 0); log_check(批次, 表, f'C5抽样比对({n})', 0, mism, ok); return ok

def verify_sample_csv(批次, 表, path, cols, col_map, n=50, enc='utf-8-sig', src_row_col='源行号', header=True):
    c = conn(False)
    total = c.execute(f'SELECT max("{src_row_col}") FROM "{表}"').fetchone()[0] or 0
    idxs = sorted(random.sample(range(1, total + 1), min(n, total)))
    by_idx = {}
    with open(path, 'r', encoding=enc, errors='strict', newline='') as f:
        rd = csv.reader(f)
        for i, row in enumerate(rd, start=1):
            if header and i == 1:
                continue  # 表头
            src_rownum = i if not header else i - 1
            if src_rownum in idxs:
                by_idx[src_rownum] = row
    mism = 0
    for i in idxs:
        dbrow = c.execute(f'SELECT * FROM "{表}" WHERE "{src_row_col}"=?', (i,)).fetchone()
        src = by_idx.get(i)
        if dbrow is None or src is None:
            mism += 1; continue
        for dbcol, sidx in col_map:
            val = dbrow[colnames_index(c, 表, dbcol)]
            sval = src[sidx] if sidx < len(src) else None
            cv, _ = convert(sval, [x for x in cols if x['name'] == dbcol][0]['kind'])
            if (val is None) != (cv is None) or (val is not None and str(val) != str(cv)):
                mism += 1; break
    c.close()
    ok = (mism == 0); log_check(批次, 表, f'C5抽样比对({n})', 0, mism, ok); return ok

def verify_bigint(批次, 表, bigint_cols, n=2000):
    """C8：大整数无损抽样——随机 offset 取 N 行，校验列值可解析且 str(int(v))==v"""
    c = conn(False); allok = True
    total = c.execute(f'SELECT count(*) FROM "{表}"').fetchone()[0]
    if total == 0:
        c.close(); return True
    step = max(1, total // n)
    for col in bigint_cols:
        bad = 0; checked = 0
        for off in range(0, total, step):
            r = c.execute(f'SELECT "{col}" FROM "{表}" LIMIT 1 OFFSET ?', (off,)).fetchone()
            if r is None or r[0] is None:
                continue
            v = str(r[0])
            if v == '' or v.lower() in ('null', 'none'):
                continue  # 空值视为缺失，非大整数丢失
            checked += 1
            if not v.isdigit():
                bad += 1; continue
            if str(int(v)) != v:
                bad += 1
        ok = (bad == 0); allok = allok and ok
        log_check(批次, 表, f'C8大整数无损-{col}', 0, bad, ok)
    c.close(); return allok
