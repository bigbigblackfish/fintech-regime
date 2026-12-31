# tools/probe_public_sources.py
import json, re, ssl, certifi, subprocess, time, urllib.request

CTX = ssl.create_default_context(cafile=certifi.where())
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 Chrome/140.0 Safari/537.36"}
DC = "https://datacenter-web.eastmoney.com/api/data/v1/get"
SLEEP = 2          # 东财有限流（见文档 §1.4），串行 + 间隔，勿并发

def raw(url, headers=None, gbk=False):
    req = urllib.request.Request(url, headers={**UA, **(headers or {})})
    b = urllib.request.urlopen(req, timeout=25, context=CTX).read()
    return b.decode("gbk" if gbk else "utf-8", "ignore")

def check(name, fn):
    try:
        r = fn()
        print(f"✅ {name:<26} {r}")
    except Exception as e:
        print(f"❌ {name:<26} {type(e).__name__}: {str(e)[:55]}")
    time.sleep(SLEEP)

# D1 行情
check("腾讯快照", lambda: raw("https://qt.gtimg.cn/q=sh000001,sz000001", gbk=True)[:40])
check("腾讯K线", lambda: len(json.loads(raw(
    "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=sh600519,day,,,5,qfq"
))["data"]["sh600519"]["qfqday"]))
check("新浪快照", lambda: raw("https://hq.sinajs.cn/list=sh600519",
                              {"Referer": "https://finance.sina.com.cn"}, gbk=True)[:40])
check("新浪K线", lambda: len(json.loads(raw(
    "https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData"
    "?symbol=sh600519&scale=240&ma=no&datalen=5",
    {"Referer": "https://finance.sina.com.cn"}))))
# D2 宏观
for rn in ["GDP", "CPI", "PPI", "PMI"]:
    check(f"东财宏观 {rn}", lambda rn=rn: json.loads(raw(
        f"{DC}?reportName=RPT_ECONOMY_{rn}&columns=ALL&pageNumber=1&pageSize=1"
        "&sortColumns=REPORT_DATE&sortTypes=-1"))["result"]["data"][0]["TIME"])
# D3 舆情
check("东财 股东户数", lambda: json.loads(raw(
    f"{DC}?reportName=RPT_HOLDERNUMLATEST&columns=ALL&pageNumber=1&pageSize=1"
    "&sortColumns=END_DATE&sortTypes=-1&filter=(SECURITY_CODE%3D%22600519%22)"
))["result"]["data"][0]["HOLDER_NUM"])
check("东财 机构调研", lambda: json.loads(raw(
    f"{DC}?reportName=RPT_ORG_SURVEYNEW&columns=ALL&pageNumber=1&pageSize=1"
    "&sortColumns=RECEIVE_START_DATE&sortTypes=-1"))["result"]["pages"])
# D4 新闻/公告
check("东财 快讯", lambda: len(json.loads(re.search(
    r"var ajaxResult=(\{.*\})", raw(
        "https://newsapi.eastmoney.com/kuaixun/v1/getlist_102_ajaxResult_5_1_.html",
        {"Referer": "https://kuaixun.eastmoney.com/"}), re.S).group(1))["LivesList"]))
check("东财 公告全文", lambda: len(json.loads(raw(
    "https://np-cnotice-stock.eastmoney.com/api/content/ann"
    "?art_code=AN202608141827994407&client_source=web&page_index=1",
    {"Referer": "https://data.eastmoney.com/"}))["data"]["notice_content"]))
check("新浪 财经新闻", lambda: json.loads(raw(
    "https://feed.mix.sina.com.cn/api/roll/get?pageid=155&lid=1686&num=5&page=1"
))["result"]["total"])
# D5 研报 —— 必须用 code，并断言返回归属
def _reports():
    d = json.loads(raw("https://reportapi.eastmoney.com/report/list?industryCode=*"
                       "&pageSize=10&beginTime=2026-01-01&endTime=2026-10-08"
                       "&pageNo=1&qType=0&code=600519"))
    assert all(r["stockCode"] == "600519" for r in d["data"]), "研报归属串档！"
    return f"hits={d['hits']} 归属校验通过"
check("东财 研报(code过滤)", _reports)
check("东财 研报PDF(curl)", lambda: (
    lambda b: f"{len(b)/1024/1024:.1f}MB" if b.startswith(b"%PDF") else "Bot挑战!")(
    subprocess.run(["curl", "-s", "-m", "60",
                    "https://pdf.dfcfw.com/pdf/H3_AP202610081830214653_1.pdf"],
                   capture_output=True).stdout))
# D7 日历
check("深交所 交易日历", lambda: (lambda d: f"{len(d)}天, 交易日"
    f"{sum(1 for x in d if x['jybz']=='1')}天")(
    json.loads(raw("https://www.szse.cn/api/report/exchange/onepersistenthour"
                   "/monthList?month=2026-10&random=0.5"))["data"]))
