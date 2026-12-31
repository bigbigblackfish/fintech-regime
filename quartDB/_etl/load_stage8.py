# -*- coding: utf-8 -*-
"""阶段8：全局校验、索引、完整性检查、汇总报告"""
import os, sqlite3, datetime
import common
from common import conn, set_stage

DB = common.DB
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 各表源基线（来自 TODO 实测）
BASELINE = {
    '公众号文章': (7218, '公众号.xlsx'),
    '商品期货日成交额': (1924, '商品期货日成交额.xlsx'),
    '资产代码对照': (40, '目标资产价格变量/代码对照.csv'),
    '目标资产价格': (314318, '目标资产价格变量/*.csv(39)'),
    '宏观经济日历': (185753, '日历数据.xlsx'),
    '指标集1_数据': (292949, '指标集1_数据.xlsx(31 sheet)'),
    '科技_海外社媒推文': (41413, '科技.csv'),
    '财经新闻': (900704, '新闻.csv'),
}

INDEXES = [
    ('ix_目标资产_标的日期', '目标资产价格', '(标的名称, 日期)'),
    ('ix_宏观_国家', '宏观经济日历', '(国家编码)'),
    ('ix_宏观_日期', '宏观经济日历', '(发生日期)'),
    ('ix_指标_编号日期', '指标集1_数据', '(指标编号, 日期)'),
    ('ix_新闻_日期', '财经新闻', '(日期)'),
    ('ix_新闻_来源', '财经新闻', '(信息来源)'),
    ('ix_科技_推文', '科技_海外社媒推文', '(推文编号)'),
    ('ix_科技_用户', '科技_海外社媒推文', '(用户名)'),
    ('ix_公众号_日期', '公众号文章', '(日期)'),
    ('ix_对照_名称', '资产代码对照', '(名称)'),
]

set_stage('阶段8：全局校验+索引+完整性')
c = conn()

# 1) 索引
for name, t, cols in INDEXES:
    c.execute(f'CREATE INDEX IF NOT EXISTS "{name}" ON "{t}" {cols}')
c.commit()
print(f'索引创建完成：{len(INDEXES)} 个')

# 2) 导入日志汇总
now = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
c.execute('DELETE FROM 导入日志')
for t, (exp, src) in BASELINE.items():
    n = c.execute(f'SELECT count(*) FROM "{t}"').fetchone()[0]
    c.execute('INSERT INTO 导入日志(批次,源文件名,目标表名,源文件行数,入库行数,开始时间,结束时间,状态,备注) VALUES(?,?,?,?,?,?,?,?,?)',
              ('SUMMARY', src, t, exp, n, now, now, '通过' if n == exp else '不通过',
               'C1行数一致' if n == exp else '行数不符'))
c.commit()

# 3) 完整性检查
integ = c.execute('PRAGMA integrity_check').fetchone()[0]
print('integrity_check =', integ)
common.log_check('B8', '全库', 'C9完整性', 'ok', integ, integ == 'ok')

# 4) 行数总览 + 一致性
print('\n=== 表行数总览 ===')
allok = True
for t, (exp, src) in BASELINE.items():
    n = c.execute(f'SELECT count(*) FROM "{t}"').fetchone()[0]
    ok = (n == exp)
    allok = allok and ok
    common.log_check('B8', t, 'C1a行数总览', exp, n, ok)
    print(f'  {t:16s} 期望 {exp:>8}  实测 {n:>8}  {"OK" if ok else "FAIL"}')

# 5) 校验总览
print('\n=== 校验结果总览 ===')
res = c.execute("SELECT 批次, count(*), sum(CASE WHEN 是否通过='通过' THEN 1 ELSE 0 END), sum(CASE WHEN 是否通过='不通过' THEN 1 ELSE 0 END) FROM 校验结果 GROUP BY 批次").fetchall()
for r in res:
    print(f'  批次 {r[0]}: 共 {r[1]} 项, 通过 {r[2]}, 不通过 {r[3]}')
fails = c.execute("SELECT 目标表名,校验项,期望值,实测值 FROM 校验结果 WHERE 是否通过='不通过'").fetchall()
print(f'\n全局不通过项: {len(fails)}')
for f in fails:
    print('  ', f)

# 6) 库体积
size = os.path.getsize(DB)
wal = os.path.getsize(DB + '-wal') if os.path.exists(DB + '-wal') else 0
shm = os.path.getsize(DB + '-shm') if os.path.exists(DB + '-shm') else 0
total = size + wal + shm

# 7) 写汇总报告
report = []
report.append('# quartDB 入库汇总报告')
report.append('')
report.append(f'- 生成时间：{now}')
report.append(f'- 数据库：`C:\\\\Code\\\\quartDB\\\\quartDB.db`')
report.append(f'- 字符编码：UTF-8（PRAGMA）')
report.append(f'- 库体积：主文件 {size/1024/1024:.1f} MB，含 WAL/SHM 共 {total/1024/1024:.1f} MB')
report.append('')
report.append('## 一、各表入库行数（C1）')
report.append('')
report.append('| 目标表 | 源文件 | 期望行数 | 实测行数 | 一致 |')
report.append('|---|---|---|---|---|')
for t, (exp, src) in BASELINE.items():
    n = c.execute(f'SELECT count(*) FROM "{t}"').fetchone()[0]
    report.append(f'| {t} | {src} | {exp} | {n} | {"✅" if n==exp else "❌"} |')
tot_exp = sum(v[1][0] for v in BASELINE.items())
tot_act = sum(c.execute(f'SELECT count(*) FROM "{t}"').fetchone()[0] for t in BASELINE)
report.append(f'| **合计** | | **{tot_exp}** | **{tot_act}** | {"✅" if tot_exp==tot_act else "❌"} |')
report.append('')
report.append('## 二、校验矩阵结果')
report.append('')
chk_total = c.execute("SELECT count(*) FROM 校验结果").fetchone()[0]
chk_pass = c.execute("SELECT count(*) FROM 校验结果 WHERE 是否通过='通过'").fetchone()[0]
report.append(f'- 校验总项数：{chk_total}')
report.append(f'- 通过：{chk_pass}')
report.append(f'- 不通过：{len(fails)}')
report.append(f'- 完整性 PRAGMA integrity_check：`{integ}`')
report.append('')
report.append('### 各批次校验计数')
report.append('')
report.append('| 批次 | 总项 | 通过 | 不通过 |')
report.append('|---|---|---|---|')
for r in res:
    report.append(f'| {r[0]} | {r[1]} | {r[2]} | {r[3]} |')
report.append('')
if fails:
    report.append('### 不通过明细')
    report.append('')
    for f in fails:
        report.append(f'- {f[0]} / {f[1]}：期望 {f[2]}，实测 {f[3]}')
    report.append('')
report.append('## 三、索引')
report.append('')
for name, t, cols in INDEXES:
    report.append(f'- `{name}` ON `{t}` {cols}')
report.append('')
report.append('## 四、结论')
report.append('')
if allok and len(fails) == 0 and integ == 'ok':
    report.append('✅ **全部业务表入库行数与源文件逐一对齐，C1~C9 校验全部通过，数据完整准确。**')
else:
    report.append('⚠️ 存在异常项，见上「不通过明细」，需复核。')
report.append('')
report.append('## 五、字段映射（中文表名/字段名 ↔ 源列）')
report.append('')
report.append('详见数据库 `数据字典` 表（共 ' + str(c.execute('SELECT count(*) FROM 数据字典').fetchone()[0]) + ' 行）。')
report.append('')

with open(os.path.join(BASE, 'quartDB_入库汇总报告.md'), 'w', encoding='utf-8') as f:
    f.write('\n'.join(report))
print('\n汇总报告已写入 quartDB_入库汇总报告.md')

# 8) 收尾：恢复同步 + checkpoint
c.execute('PRAGMA synchronous=FULL')
c.execute('PRAGMA wal_checkpoint(TRUNCATE)')
c.commit(); c.close()
common.log_check('B8', '全库', 'C0汇总', 'done', 'done', True)
set_stage('阶段8完成：全局校验通过' + ('；存在异常需复核' if (not allok or len(fails) or integ!='ok') else '；汇总报告已生成'))
print('阶段8 完成')
