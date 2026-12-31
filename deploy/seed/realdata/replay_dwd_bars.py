#!/usr/bin/env python3
"""把明细层日 K 按标的、交易日顺序写入 Kafka，供日频特征作业回放。

作业必须已经在跑，并且从最新位移开始读。本脚本在那之后发送。
同一标的用同一个消息键，保证分区内顺序。
"""
from __future__ import annotations

import base64
import json
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[3]
ENV = {}
for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        ENV[k.strip()] = v.strip().strip('"').strip("'")


def ch(sql: str) -> str:
    token = base64.b64encode(f"{ENV['CH_USER']}:{ENV['CH_PASSWORD']}".encode()).decode()
    req = Request(f"http://127.0.0.1:{ENV.get('CH_HTTP_PORT', '8123')}/", data=sql.encode(), method="POST")
    req.add_header("Authorization", f"Basic {token}")
    with urlopen(req, timeout=180) as resp:
        text = resp.read().decode()
    if text.startswith("Code:"):
        raise RuntimeError(text[:800])
    return text


def main() -> None:
    raw = ch(
        "SELECT symbol, toString(trade_date), toString(close), "
        "toString(high), toString(low), toString(amount) "
        "FROM dwd.bar_daily WHERE is_real = 1 "
        "ORDER BY symbol, trade_date FORMAT TSV"
    )
    lines = []
    for line in raw.splitlines():
        if not line.strip():
            continue
        symbol, day, close, high, low, amount = line.split("\t")
        body = {"symbol": symbol, "trade_date": day, "close": float(close)}
        if high not in ("", "\\N"):
            body["high"] = float(high)
        if low not in ("", "\\N"):
            body["low"] = float(low)
        if amount not in ("", "\\N") and float(amount) > 0:
            body["amount"] = float(amount)
        lines.append(symbol + "\t" + json.dumps(body, ensure_ascii=False))
    payload = ("\n".join(lines) + "\n").encode()
    cmd = [
        "docker", "exec", "-i", "kafka-regime",
        "/opt/kafka/bin/kafka-console-producer.sh",
        "--bootstrap-server", "localhost:9092",
        "--topic", "market.bar.raw",
        "--property", "parse.key=true",
        "--property", "key.separator=\t",
    ]
    started = time.perf_counter()
    proc = subprocess.run(cmd, input=payload, check=False)
    elapsed = time.perf_counter() - started
    if proc.returncode != 0:
        raise SystemExit(proc.returncode)
    print(json.dumps({
        "rows": len(lines),
        "produce_seconds": round(elapsed, 3),
        "produce_rows_per_sec": round(len(lines) / elapsed, 1) if elapsed else None,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
