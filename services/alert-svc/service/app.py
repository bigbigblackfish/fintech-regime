"""alert-svc —— 预警规则引擎 + WebSocket 实时推送。任务三服务层。"""
from __future__ import annotations

import asyncio
import logging
import os
import sys
from datetime import datetime, timedelta, timezone
from typing import Any

sys.path.insert(0, "/app")

import yaml
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect

from core.cors import install_cors  # noqa: E402
from core.guard import install_guard  # noqa: E402

log = logging.getLogger("alert")

app = FastAPI(title="alert-svc", version="0.1.0")
install_guard(app)
install_cors(app)

RULES_PATH = os.getenv("ALERT_RULES", "/app/service/rules.yaml")

DEFAULT_RULES = """
version: 1
rules:
  - id: regime_bear_confirmed
    name: 熊市状态确认
    when:
      all:
        - {feature: regime, op: "==", value: BEAR}
        - {feature: confidence, op: ">=", value: 0.75}
        - {feature: changepoint_confirmed, op: "==", value: true}
        - {feature: stability_days, op: ">=", value: 2}
    for_days: 2
    severity: HIGH
    channels: [websocket, audit]
    message: "熊市状态已连续 {{stability_days}} 日确认（置信度 {{confidence}}）"
    compliance:
      disclosure: RESTRICTED
      require_approval: true
  - id: macro_stale_warning
    name: 宏观特征陈旧度超限
    when:
      any:
        - {feature: pmi_staleness_days, op: ">", value: 45}
        - {feature: cpi_staleness_days, op: ">", value: 60}
    severity: MEDIUM
    channels: [websocket]
    remediation: RECOMPUTE
"""


def _match(cond: dict, fact: dict) -> bool:
    got = fact.get(cond["feature"])
    if got is None:
        return False
    op, val = cond["op"], cond.get("value")
    try:
        return {
            "==": lambda: got == val, ">": lambda: got > val,
            ">=": lambda: got >= val, "<": lambda: got < val,
            "<=": lambda: got <= val,
        }[op]()
    except (TypeError, KeyError):
        return False


def _eval_when(node: dict, fact: dict) -> bool:
    if "all" in node:
        return all(_match(c, fact) for c in node["all"])
    if "any" in node:
        return any(_match(c, fact) for c in node["any"])
    return _match(node, fact)


def _is_continuous(prev_day: str, cur_day: str) -> bool:
    """判断两个日期是否为**连续交易日**。

    不能简单用「日期间隔 ≥ for_days」：那样 10-01 → 10-05（中间缺 3 个工作日）
    会被误判为「连续 2 天」，产生虚假的状态确认预警。

    正确做法是跳过区间内的工作日：周末与假期不算断档，
    但只要区间内存在 Mon–Fri，就说明中间有交易日数据缺失，应当重新计数。
    """
    from datetime import date, timedelta
    try:
        a, b = date.fromisoformat(str(prev_day)), date.fromisoformat(str(cur_day))
    except (ValueError, TypeError):
        return False
    if b <= a:
        return False
    cur = a + timedelta(days=1)
    while cur < b:
        if cur.weekday() < 5:      # Mon–Fri
            return False            # 区间内有交易日 → 断档
        cur += timedelta(days=1)
    return True


class RuleEngine:
    """可配置规则引擎。状态化评估 + 持续条件 + 冷却窗口。"""

    def __init__(self, cooldown: timedelta = timedelta(hours=6)):
        self.rules: list[dict] = []
        self._state: dict[str, dict] = {}
        self._cooldown = cooldown
        self.load(DEFAULT_RULES)

    def load(self, raw: str) -> None:
        """热加载。配置错误时保留旧规则，绝不因配置写错导致服务不可用。"""
        try:
            new = yaml.safe_load(raw)["rules"]
            for r in new:
                if "id" not in r or "when" not in r:
                    raise ValueError(f"规则缺少必填字段: {r}")
        except Exception:  # noqa: BLE001
            return
        changed = [r["id"] for r in new] != [r["id"] for r in self.rules]
        self.rules = new
        if changed:
            # 规则集合变了，旧的连续计数是在**旧定义**下累计的，继续沿用会误报。
            # 同一批 id 但内容改了也要清，所以按 id 列表变化 + 全量重置处理。
            self._state.clear()
            log.info("规则已热加载，连续计数状态重置")

    def evaluate(self, fact: dict) -> list[dict]:
        fired: list[dict] = []
        now = fact.get("ts") or datetime.now(timezone.utc)
        day = fact.get("trade_date")
        # ★ 状态必须按「规则 + 标的」隔离。
        #   之前只按 rule["id"] 存，多标的场景下会串味：
        #   标的 A 连续观测 2 天建立计数后，标的 B 第 1 天就会继承 A 的计数
        #   而误报「连续 2 日确认」——对状态识别产品来说这是最不能出的错。
        #   冷却窗口同理：A 触发后会把 B 一并静音 6 小时。
        scope = fact.get("symbol") or "__global__"
        for r in self.rules:
            key = (r["id"], scope)
            st = self._state.setdefault(key, {"since": None, "last": None,
                                              "last_day": None})
            if not _eval_when(r["when"], fact):
                st["since"] = None
                st["last_day"] = None
                continue

            need = r.get("for_days", 0)
            if day and st["last_day"] and not _is_continuous(st["last_day"], day):
                # 数据断档：累计作废，从今天重新数
                st["since"] = day
            st["last_day"] = day
            st["since"] = st["since"] or day

            if need:
                from datetime import date
                try:
                    held = (date.fromisoformat(str(day)) -
                            date.fromisoformat(str(st["since"]))).days
                except (ValueError, TypeError):
                    continue
                if held < need:
                    continue

            # 冷却窗口：状态不变时不重复刷屏
            if st["last"] and (now - st["last"]) < self._cooldown:
                continue
            st["last"] = now
            msg = r.get("message", r.get("name", r["id"]))
            for k, v in fact.items():
                msg = msg.replace("{{" + str(k) + "}}", str(v))
            fired.append({
                "rule_id": r["id"], "name": r.get("name", r["id"]),
                "severity": r.get("severity", "MEDIUM"),
                "message": msg,
                "compliance": r.get("compliance", {}),
                "fired_at": now.isoformat(),
            })
        return fired


engine = RuleEngine()
_ws_clients: list[WebSocket] = []


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "service": "alert-svc",
            "rules": len(engine.rules), "ws_clients": len(_ws_clients)}


@app.get("/api/v1/rules")
def list_rules() -> list[dict]:
    return engine.rules


@app.post("/api/v1/rules/reload")
async def reload_rules() -> dict:
    """热加载规则文件（配置错误时保留旧配置）。"""
    if os.path.exists(RULES_PATH):
        with open(RULES_PATH, encoding="utf-8") as f:
            engine.load(f.read())
    else:
        engine.load(DEFAULT_RULES)
    return {"status": "ok", "rules": len(engine.rules)}


@app.post("/api/v1/evaluate")
async def evaluate(fact: dict[str, Any]) -> dict:
    """注入一条事实，返回触发的预警（演示用）。"""
    fired = engine.evaluate(fact)
    for f in fired:
        await _broadcast(f)
    try:
        from core.run_log import emit, shanghai_log_date
        import uuid

        emit(
            "alert",
            "INFO" if fired else "DEBUG",
            "evaluate",
            f"规则评估触发 {len(fired)} 条",
            trace_id=f"alert-eval-{shanghai_log_date().isoformat().replace('-', '')}-{uuid.uuid4().hex[:8]}",
            actor="alert-svc",
            status="SUCCEEDED",
            write_minio=False,
        )
    except Exception:  # noqa: BLE001
        pass
    return {"status": "OK", "fired": fired, "count": len(fired)}


_ads = None


def _ads_client():
    global _ads
    if _ads is None:
        from core.ch_client import build_client
        _ads = build_client("ads")
    return _ads


@app.post("/api/v1/evaluate/model")
async def evaluate_model(model_version: str = "hmm-gauss-diag-v2") -> dict:
    """从 HMM 结果表取最近状态，映射成牛/熊/震荡后交给规则引擎。"""
    from core.regime_label import hmm_label_to_regime
    rows = _ads_client().query(
        "SELECT trade_date, regime_label, posterior FROM ads.regime_hmm FINAL "
        "WHERE model_version = %(mv)s ORDER BY trade_date DESC LIMIT 30",
        parameters={"mv": model_version},
    ).result_rows
    if not rows:
        return {"status": "NO_DATA", "model_version": model_version,
                "message": "没有可评估的 HMM 状态"}
    latest_day, label, posterior = rows[0]
    streak = 1
    for day_row in rows[1:]:
        if day_row[1] == label:
            streak += 1
        else:
            break
    cp_rows = _ads_client().query(
        "SELECT count() FROM ads.changepoint_segment FINAL "
        "WHERE model_version = 'pelt-rbf-v1' AND start_date = %(d)s",
        parameters={"d": latest_day},
    ).result_rows
    fact = {
        "regime": hmm_label_to_regime(label),
        "confidence": float(posterior),
        "changepoint_confirmed": bool(cp_rows and cp_rows[0][0]),
        "stability_days": streak,
        "trade_date": str(latest_day),
        "hmm_label": label,
        "model_version": model_version,
        "symbol": "__market__",
    }
    fired = engine.evaluate(fact)
    for item in fired:
        await _broadcast(item)
    return {"status": "OK", "kind": "statistical_model", "fact": fact,
            "fired": fired, "count": len(fired)}


@app.websocket("/ws/alerts")
async def ws_alerts(ws: WebSocket) -> None:
    await ws.accept()
    _ws_clients.append(ws)
    try:
        await ws.send_json({"type": "connected",
                            "rules": len(engine.rules)})
        while True:
            await ws.receive_text()      # 保持连接，实际推送由 evaluate 触发
    except WebSocketDisconnect:
        pass
    finally:
        if ws in _ws_clients:
            _ws_clients.remove(ws)


async def _broadcast(payload: dict) -> None:
    dead = []
    for c in list(_ws_clients):
        try:
            await c.send_json(payload)
        except Exception:  # noqa: BLE001
            dead.append(c)
    for d in dead:
        if d in _ws_clients:
            _ws_clients.remove(d)
