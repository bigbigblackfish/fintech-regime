"""每个模型由哪类数据更新带动，以及计算日和数据日怎么比较。

这里只放目录和纯比较。线上截止日由 feature-svc 填进 facts 后再调用 build_drive。
"""
from __future__ import annotations

from datetime import datetime

# 宏观四个指标。因子和切换都用它们的共同截止，不把月频当成日频。
_MACRO = (
    {"name": "制造业 PMI", "kind": "macro", "code": "110166523", "required": 1},
    {"name": "CPI", "kind": "macro", "code": "110255493", "required": 1},
    {"name": "M2", "kind": "macro", "code": "110111411", "required": 1},
    {"name": "SHIBOR", "kind": "macro", "code": "601280005", "required": 1},
)
_USDCNY = {"name": "美元兑人民币中间价", "kind": "bar", "symbol": "JY:110253785", "required": 1}
_Y1 = {"name": "1 年国债收益率", "kind": "bar", "symbol": "JY:600020005", "required": 1}
_Y5 = {"name": "5 年国债收益率", "kind": "bar", "symbol": "JY:600020009", "required": 1}
_GOLD = {"name": "伦敦金", "kind": "bar", "symbol": "JY:1330025173", "required": 1}
_COPPER = {"name": "LME 铜", "kind": "bar", "symbol": "JY:1030120001", "required": 1}
_HS300 = {"name": "沪深 300", "kind": "bar", "symbol": "000300.SH", "required": 1}
_CSI1000 = {"name": "中证 1000", "kind": "bar", "symbol": "000852.SH", "required": 1}
_SSE50 = {"name": "上证 50", "kind": "bar", "symbol": "000016.SH", "required": 1}
_BREADTH = {"name": "市场宽度", "kind": "breadth", "required": 1}
_EQUITY_BARS = (_HS300, _CSI1000, _SSE50, _BREADTH)

_ON_READ = "打开模型时按已入库序列现算，没有单独的计算作业。"
_EQUITY_JOB = (
    "计算挂在行情流水线末尾，流水线是 INCREMENTAL、FULL、ETL_LOAD、MCP_UNIVERSE、MCP_SW_INDEX。"
    "参数保持冻结，只追加新交易日。不单独排点。"
)


def _spec(mode, schedule, inputs, result=None, watch=(), triggers=False, schedule_effect=""):
    return {
        "mode": mode,
        "schedule": schedule,
        "inputs": inputs,
        "result": result,
        "watch_schedules": watch,
        "triggers": triggers,
        "schedule_effect": schedule_effect,
    }


DRIVES: dict[str, dict] = {
    "model.macro_pmi_rule": _spec(
        "on_read",
        _ON_READ + "只用已发布制造业 PMI。",
        ({"name": "制造业 PMI", "kind": "macro", "code": "110166523", "required": 1},),
        watch=("sch_macro",),
    ),
    "model.macro_factor": _spec(
        "on_read",
        _ON_READ + "四个指标都有的月份才出因子。",
        _MACRO,
        watch=("sch_macro",),
    ),
    "model.macro_ms": _spec(
        "on_read",
        _ON_READ + "观测是月频因子得分，共同月份不足 24 个则不拟合。",
        _MACRO,
        watch=("sch_macro",),
    ),
    "model.fx_ms": _spec("on_read", _ON_READ, (_USDCNY,), watch=("sch_crossasset",)),
    "model.fx_slope": _spec("on_read", _ON_READ, (_USDCNY,), watch=("sch_crossasset",)),
    "model.bond_spread": _spec("on_read", _ON_READ, (_Y1, _Y5), watch=("sch_crossasset",)),
    "model.bond_ms": _spec("on_read", _ON_READ, (_Y1, _Y5), watch=("sch_crossasset",)),
    "model.cmd_ratio": _spec(
        "on_read",
        _ON_READ + "布伦特只作旁证，不卡住截止日。",
        (_COPPER, _GOLD, {"name": "布伦特", "kind": "bar", "symbol": "JY:1085340045", "required": 0}),
        watch=("sch_crossasset",),
    ),
    "model.cmd_ms": _spec("on_read", _ON_READ, (_GOLD,), watch=("sch_crossasset",)),
    "model.eq_hmm": _spec(
        "stored",
        _EQUITY_JOB,
        _EQUITY_BARS,
        result={"kind": "hmm", "version": "hmm-gauss-diag-v2"},
        watch=("sch_market_bar",),
        triggers=True,
    ),
    "model.eq_pelt": _spec(
        "stored",
        "变点检测挂在行情流水线末尾（与股票状态同一入口），penalty 冻结，只对开放尾段重检测。",
        (_HS300,),
        result={"kind": "pelt", "version": "pelt-l2-v1"},
        watch=("sch_market_bar",),
        triggers=True,
    ),
    "model.eq_baseline": _spec(
        "stored",
        "随股票 HMM 在行情流水线末尾补算，实际写版本 regime-rule-v1。",
        (_HS300,),
        result={"kind": "verdict", "version": "regime-rule-v1"},
        watch=("sch_market_bar",),
        triggers=True,
    ),
    "model.eq_factor": _spec(
        "stored",
        "等权横截面，逐日标准化，不重估 IC，也不改已有打分。行情流水线末尾只追加 real-feat-v1 里晚于现有结果的交易日。",
        ({"name": "日频特征 real-feat-v1", "kind": "features", "required": 1},),
        result={"kind": "factor", "version": "xs-factor-v1"},
        watch=("sch_market_bar", "sch_daily_features"),
        schedule_effect="这条定时把日频特征推进后，流水线结束时会补打尚未写入的交易日。",
    ),
    "model.allocation_rule": _spec(
        "stored",
        "不单独计算，也不单独排点。读取股票 HMM 最新一行映射权益和防御权重。",
        ({"name": "股票 HMM 最新一行", "kind": "hmm", "version": "hmm-gauss-diag-v2", "required": 1},),
        result={"kind": "hmm", "version": "hmm-gauss-diag-v2"},
        watch=("sch_market_bar",),
        triggers=True,
    ),
    "model.cross_align": _spec(
        "on_read",
        _ON_READ + "五层各自的截止日可以不同，对齐用其中最早的一个。",
        (
            {"name": "制造业 PMI", "kind": "macro", "code": "110166523", "required": 1},
            _USDCNY,
            _Y5,
            _GOLD,
            {"name": "股票 HMM", "kind": "hmm", "version": "hmm-gauss-diag-v2", "required": 1},
        ),
        watch=("sch_macro", "sch_crossasset", "sch_market_bar"),
    ),
    "model.cross_hmm": _spec(
        "stored",
        "跨资产增量入库后自动解码新的共同日。标签不映射成牛熊，也不进入配置权重。",
        (
            _HS300,
            _USDCNY,
            _Y1,
            _Y5,
            _COPPER,
            _GOLD,
        ),
        result={"kind": "hmm", "version": "hmm-cross-diag-v1"},
        watch=("sch_crossasset", "sch_market_bar"),
        triggers=True,
    ),
}


def _stamp(value) -> str:
    if value is None:
        return ""
    text = str(value).replace("T", " ").strip()
    if text.endswith("+00:00") or text.endswith("+08:00"):
        text = text[:-6]
    return text[:19]


def _day(value):
    text = _stamp(value)[:10]
    if len(text) < 10:
        return None
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None


def _clock(value):
    text = _stamp(value)
    if len(text) < 19:
        return None
    try:
        return datetime.strptime(text, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def _gap_days(result_day: str, data_day: str) -> int | None:
    left = _day(result_day)
    right = _day(data_day)
    if left is None or right is None:
        return None
    return (right - left).days


def _human_delta(seconds: float) -> str:
    minutes = int(abs(seconds) // 60)
    if minutes < 60:
        return f"{max(minutes, 1)} 分钟"
    hours = minutes // 60
    if hours < 48:
        return f"{hours} 小时"
    return f"{hours // 24} 天"


def _clock_sentence(computed_at: str, data_updated_at: str) -> str:
    left = _clock(computed_at)
    right = _clock(data_updated_at)
    if left and right:
        delta = (right - left).total_seconds()
        if delta > 60:
            return (
                f"结果写入于 {_stamp(computed_at)}，数据最近更新于 {_stamp(data_updated_at)}，"
                f"数据更新晚于这次计算 {_human_delta(delta)}。"
            )
        if delta < -60:
            return (
                f"结果写入于 {_stamp(computed_at)}，数据最近更新于 {_stamp(data_updated_at)}，"
                f"计算晚于数据更新 {_human_delta(delta)}。"
            )
        return f"结果写入于 {_stamp(computed_at)}，数据最近更新于 {_stamp(data_updated_at)}。"
    if left:
        return f"结果写入于 {_stamp(computed_at)}。数据更新时间没有记在水位上。"
    if right:
        return f"数据最近更新于 {_stamp(data_updated_at)}。结果没有写入时间。"
    return ""


def data_status(mode: str, result_day: str, data_day: str) -> str:
    if mode == "on_read":
        return "缺数据" if not data_day else "现算"
    if not result_day:
        return "缺结果"
    if not data_day:
        return "缺数据"
    gap = _gap_days(result_day, data_day)
    if gap is None:
        return "已对齐" if result_day == data_day else "数据新于计算"
    if gap == 0:
        return "已对齐"
    if gap > 0:
        return "数据新于计算"
    return "计算新于数据"


def lag_note(
    mode: str,
    result_day: str,
    data_day: str,
    computed_at: str = "",
    data_updated_at: str = "",
    binding_name: str = "",
) -> str:
    clocks = _clock_sentence(computed_at, data_updated_at)
    if mode == "on_read":
        if not data_day:
            return "所需序列还没有截止日，打开时也无法现算。"
        return (
            f"打开时现算，没有单独的计算落库时间。结论截止日就是所需数据截止日 {data_day}，"
            f"不存在批处理时间差。{clocks}"
        )
    if not result_day and not data_day:
        return "计算结果和所需数据都还没有读到。"
    if not result_day:
        return f"所需数据已到 {data_day}，这个模型还没有计算结果。{clocks}"
    if not data_day:
        return f"结果停在 {result_day}，所需数据的截止日没有读到。{clocks}"
    gap = _gap_days(result_day, data_day)
    who = f"（卡在{binding_name}）" if binding_name else ""
    if gap == 0:
        head = f"计算所用日期与所需数据截止日相同，都是 {result_day}。"
    elif gap is None:
        head = f"计算所用日期是 {result_day}，所需数据截止日是 {data_day}。"
    elif gap > 0:
        head = (
            f"所需数据已到 {data_day}{who}，计算停在 {result_day}，"
            f"数据比计算所用日期晚 {gap} 天。入库之后这次计算没有补到数据截止日。"
        )
    else:
        head = f"计算所用日期 {result_day} 比读到的数据截止日 {data_day} 晚 {-gap} 天。"
    return head + clocks


def _point(facts: dict, item: dict) -> dict:
    kind = item["kind"]
    name = item["name"]
    if kind == "bar":
        found = (facts.get("bars") or {}).get(item["symbol"]) or {}
        return {"name": name, "as_of": found.get("as_of") or "", "updated_at": found.get("updated_at") or ""}
    if kind == "macro":
        found = (facts.get("macro") or {}).get(item["code"]) or {}
        return {"name": name, "as_of": found.get("as_of") or "", "updated_at": found.get("updated_at") or ""}
    if kind == "breadth":
        found = facts.get("breadth") or {}
        return {"name": name, "as_of": found.get("as_of") or "", "updated_at": found.get("updated_at") or ""}
    if kind == "features":
        found = facts.get("features") or {}
        return {"name": name, "as_of": found.get("as_of") or "", "updated_at": found.get("updated_at") or ""}
    if kind == "hmm":
        found = (facts.get("hmm") or {}).get(item["version"]) or {}
        return {"name": name, "as_of": found.get("as_of") or "", "updated_at": found.get("computed_at") or ""}
    if kind == "verdict":
        found = (facts.get("verdict") or {}).get(item["version"]) or {}
        return {"name": name, "as_of": found.get("as_of") or "", "updated_at": found.get("computed_at") or ""}
    return {"name": name, "as_of": "", "updated_at": ""}


def _result_point(facts: dict, result: dict | None) -> dict:
    if not result:
        return {"as_of": "", "computed_at": ""}
    kind = result["kind"]
    version = result["version"]
    if kind == "hmm":
        return (facts.get("hmm") or {}).get(version) or {"as_of": "", "computed_at": ""}
    if kind == "verdict":
        return (facts.get("verdict") or {}).get(version) or {"as_of": "", "computed_at": ""}
    if kind == "pelt":
        return facts.get("pelt") or {"as_of": "", "computed_at": ""}
    if kind == "factor":
        return facts.get("factor") or {"as_of": "", "computed_at": ""}
    return {"as_of": "", "computed_at": ""}


def _later(left: str, right: str) -> str:
    if not left:
        return right or ""
    if not right:
        return left
    return left if _stamp(left) >= _stamp(right) else right


def _schedule_text(spec: dict, schedules: list[dict]) -> str:
    parts = [spec["schedule"]]
    by_id = {str(row.get("schedule_id")): row for row in schedules}
    for schedule_id in spec.get("watch_schedules") or ():
        row = by_id.get(schedule_id)
        if row is None:
            parts.append(f"{schedule_id} 不在当前调度表。")
            continue
        state = "启用" if int(row.get("enabled") or 0) else "未启用"
        when = f"{row.get('freq') or ''} {row.get('run_at') or ''}".strip()
        if state == "未启用":
            effect = "当前未启用。"
        elif spec.get("schedule_effect"):
            effect = spec["schedule_effect"]
        elif spec.get("triggers"):
            effect = "启用时会拉起数据更新，流水线结束时计算这个模型。"
        else:
            effect = "启用时只更新输入，不会因此自动计算这个模型。"
        note = str(row.get("note") or "").strip()
        sentence = f"{schedule_id} {when}，{state}。{effect}"
        if note:
            sentence += note if note.endswith("。") else note + "。"
        parts.append(sentence)
    return "".join(parts)


def _watermark_sentence(facts: dict, spec: dict, data_day: str) -> tuple[str, str]:
    """返回 (数据更新时间, 水位说明)。更新时间取水位和序列自身时间里较晚的一个。"""
    updated = ""
    notes = []
    seen = set()
    for schedule_id in spec.get("watch_schedules") or ():
        dataset = {
            "sch_market_bar": "ods.market_bar",
            "sch_macro": "ods.macro_indicator",
            "sch_crossasset": "ods.market_bar",
            "sch_daily_features": "dws.daily_features",
        }.get(schedule_id)
        if not dataset or dataset in seen:
            continue
        seen.add(dataset)
        row = (facts.get("watermarks") or {}).get(dataset) or {}
        status = row.get("status") or ""
        run_at = _stamp(row.get("last_run_at"))
        period = _stamp(row.get("last_period_end"))[:10]
        watermark_fresh = not period or not data_day or (_gap_days(period, data_day) or 0) <= 0
        if run_at and watermark_fresh:
            updated = _later(updated, run_at)
        if not status and not run_at:
            continue
        piece = f"{dataset} 水位 {status or '未记状态'}"
        if period:
            piece += f"，业务日 {period}"
        if run_at:
            piece += f"，写入 {run_at}"
        gap = _gap_days(period, data_day) if period and data_day else None
        if gap is not None and gap > 0:
            piece += f"。水位早于该模型所用序列 {data_day}，模型按库内序列"
        notes.append(piece)
    return updated, "。".join(notes)


def build_drive(model_id: str, facts: dict | None = None, schedules: list[dict] | None = None) -> dict:
    spec = DRIVES.get(model_id)
    facts = facts or {}
    schedules = schedules or []
    if spec is None:
        return {
            "mode": "",
            "data_status": "缺数据",
            "result_as_of": "",
            "computed_at": "",
            "computed_text": "目录里没有这个模型的驱动说明。",
            "data_as_of": "",
            "data_updated_at": "",
            "data_text": "",
            "lag_note": "",
            "schedule": "",
            "inputs": [],
        }
    inputs = []
    for item in spec["inputs"]:
        point = _point(facts, item)
        point["required"] = int(item.get("required") or 0)
        inputs.append(point)
    required = [item for item in inputs if item["required"]]
    dated = [item for item in required if item["as_of"]]
    missing = [item["name"] for item in required if not item["as_of"]]
    dated.sort(key=lambda item: item["as_of"])
    if not missing and dated:
        data_day = dated[0]["as_of"]
        holders = [item["name"] for item in dated if item["as_of"] == data_day]
        binding_name = "、".join(holders) if any(item["as_of"] > data_day for item in dated) else ""
    else:
        data_day = ""
        binding_name = ""
    result = _result_point(facts, spec.get("result"))
    result_day = _stamp(result.get("as_of"))[:10]
    computed_at = _stamp(result.get("computed_at"))
    if spec["mode"] == "on_read":
        result_day = data_day
        computed_at = ""
    updated_at, watermark_text = _watermark_sentence(facts, spec, data_day)
    for item in inputs:
        updated_at = _later(updated_at, item.get("updated_at") or "")
    status = data_status(spec["mode"], result_day, data_day)
    if spec["mode"] == "on_read":
        computed_text = "打开时现算，没有落库时间。"
        if data_day:
            computed_text += f"结论使用的截止日是 {data_day}。"
    elif computed_at and result_day:
        computed_text = f"{computed_at} 写入，结果截止 {result_day}。"
    elif result_day:
        computed_text = f"结果截止 {result_day}，没有写入时间。"
    else:
        computed_text = "还没有计算结果。"
    pieces = []
    for item in inputs:
        mark = "必选" if item["required"] else "旁证"
        when = item["as_of"] or "没有截止日"
        pieces.append(f"{item['name']}（{mark}）{when}")
    data_text = "；".join(pieces)
    if binding_name and data_day:
        data_text = f"共同截止日 {data_day}，卡在{binding_name}。" + data_text
    if watermark_text:
        data_text = data_text + "。" + watermark_text
    note = lag_note(spec["mode"], result_day, data_day, computed_at, updated_at, binding_name)
    if missing:
        note += "缺少" + "、".join(missing) + "的截止日。"
    return {
        "mode": spec["mode"],
        "data_status": status,
        "result_as_of": result_day,
        "computed_at": computed_at,
        "computed_text": computed_text,
        "data_as_of": data_day,
        "data_updated_at": updated_at,
        "data_text": data_text,
        "lag_note": note,
        "schedule": _schedule_text(spec, schedules),
        "inputs": inputs,
    }
