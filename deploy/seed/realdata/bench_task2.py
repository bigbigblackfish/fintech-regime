#!/usr/bin/env python3
"""本机实测任务二四项性能。结果只描述这次测量，不代表赛题达标。

端到端：向 Kafka 发一条日 K，直到 dws.daily_features_flink 能查到该标的。
含作业当前的 5 秒刷写间隔。
特征计算：批处理公式对单标的重算，以及流式公式在本机 JVM 里的计时。
状态识别：预警服务读取已算好的 HMM 并评估规则。另计特征服务读取最新状态。
吞吐：批处理公式每秒能算多少行。Kafka 与 Flink 落库吞吐由回放脚本另记。
"""
from __future__ import annotations

import base64
import json
import platform
import subprocess
import time
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
import sys
sys.path.insert(0, str(ROOT / "packages"))
from core.features import compute_features  # noqa: E402

ENV = {}
for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        ENV[k.strip()] = v.strip().strip('"').strip("'")


def pct(samples: list[float], q: float) -> float:
    if not samples:
        return float("nan")
    ordered = sorted(samples)
    idx = min(len(ordered) - 1, max(0, int(round(q * (len(ordered) - 1)))))
    return ordered[idx]


def ch(sql: str) -> str:
    token = base64.b64encode(f"{ENV['CH_USER']}:{ENV['CH_PASSWORD']}".encode()).decode()
    req = urllib.request.Request(f"http://127.0.0.1:{ENV.get('CH_HTTP_PORT', '8123')}/", data=sql.encode(), method="POST")
    req.add_header("Authorization", f"Basic {token}")
    with urllib.request.urlopen(req, timeout=60) as resp:
        text = resp.read().decode()
    if text.startswith("Code:"):
        raise RuntimeError(text[:500])
    return text.strip()


def login() -> str:
    body = json.dumps({"username": "analyst", "password": ENV["ANALYST_PASSWORD"]}).encode()
    req = urllib.request.Request(
        "http://127.0.0.1:8002/api/v1/auth/login", data=body, method="POST")
    req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode())["access_token"]


def http_ms(method: str, url: str, token: str) -> tuple[float, dict]:
    req = urllib.request.Request(url, data=b"" if method == "POST" else None, method=method)
    req.add_header("Authorization", f"Bearer {token}")
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=20) as resp:
        body = json.loads(resp.read().decode())
    return (time.perf_counter() - t0) * 1000, body


def feature_latency() -> dict:
    n = 80
    dates = pd.bdate_range("2024-01-02", periods=n)
    rng = np.random.default_rng(7)
    close = 100 * np.cumprod(1 + rng.normal(0.0005, 0.01, n))
    bars = pd.DataFrame({
        "symbol": "BENCH",
        "trade_date": dates,
        "high": close * 1.01,
        "low": close * 0.99,
        "close": close,
        "amount": np.full(n, 1_000_000.0),
    })
    samples = []
    for _ in range(200):
        t0 = time.perf_counter()
        compute_features(bars)
        samples.append((time.perf_counter() - t0) * 1000)
    return {
        "method": "compute_features 单标的 80 根，重复 200 次",
        "p50_ms": round(pct(samples, 0.50), 3),
        "p99_ms": round(pct(samples, 0.99), 3),
    }


def feature_throughput() -> dict:
    symbols = 40
    n = 250
    dates = pd.bdate_range("2023-01-02", periods=n)
    rng = np.random.default_rng(8)
    frames = []
    for i in range(symbols):
        close = 50 * np.cumprod(1 + rng.normal(0.0004, 0.012, n))
        frames.append(pd.DataFrame({
            "symbol": f"S{i:03d}",
            "trade_date": dates,
            "high": close * 1.01,
            "low": close * 0.99,
            "close": close,
            "amount": np.full(n, 2_000_000.0),
        }))
    bars = pd.concat(frames, ignore_index=True)
    t0 = time.perf_counter()
    out = compute_features(bars)
    elapsed = time.perf_counter() - t0
    rows = int(len(out))
    return {
        "method": f"{symbols} 个标的、各 {n} 个交易日，一次算完",
        "rows": rows,
        "seconds": round(elapsed, 3),
        "rows_per_sec": round(rows / elapsed, 1),
    }


def regime_latency(token: str) -> dict:
    latest = []
    caches = []
    for _ in range(30):
        ms, body = http_ms("GET", "http://127.0.0.1:8002/api/v1/model/regime/latest", token)
        latest.append(ms)
        caches.append(body.get("cache"))
    evals = []
    for _ in range(20):
        ms, body = http_ms("POST", "http://127.0.0.1:8003/api/v1/evaluate/model", token)
        evals.append(ms)
        if body.get("status") != "OK":
            raise RuntimeError(json.dumps(body, ensure_ascii=False)[:300])
    sql_samples = []
    for _ in range(30):
        t0 = time.perf_counter()
        ch(
            "SELECT trade_date, regime_label, posterior FROM ads.regime_hmm FINAL "
            "WHERE model_version = 'hmm-gauss-diag-v2' ORDER BY trade_date DESC LIMIT 1"
        )
        sql_samples.append((time.perf_counter() - t0) * 1000)
    return {
        "evaluate_model": {
            "method": "POST /api/v1/evaluate/model，读最近 HMM 并评估规则，20 次",
            "p50_ms": round(pct(evals, 0.50), 3),
            "p99_ms": round(pct(evals, 0.99), 3),
        },
        "regime_latest_http": {
            "method": "GET /api/v1/model/regime/latest，30 次",
            "p50_ms": round(pct(latest, 0.50), 3),
            "p99_ms": round(pct(latest, 0.99), 3),
            "cache_counts": {k: caches.count(k) for k in sorted(set(caches))},
        },
        "regime_latest_sql": {
            "method": "直接查 ads.regime_hmm 最新一行，30 次，不含进程缓存",
            "p50_ms": round(pct(sql_samples, 0.50), 3),
            "p99_ms": round(pct(sql_samples, 0.99), 3),
        },
    }


def e2e_once(i: int) -> dict:
    symbol = f"BENCH.E2E.{i}"
    body = json.dumps({
        "symbol": symbol,
        "trade_date": "2026-10-08",
        "close": 10.0 + i,
        "high": 10.2 + i,
        "low": 9.8 + i,
        "amount": 1000000,
    }, ensure_ascii=False)
    line = (symbol + "\t" + body + "\n").encode()
    cmd = [
        "docker", "exec", "-i", "kafka-regime",
        "/opt/kafka/bin/kafka-console-producer.sh",
        "--bootstrap-server", "localhost:9092",
        "--topic", "market.bar.raw",
        "--property", "parse.key=true",
        "--property", "key.separator=\t",
    ]
    t0 = time.perf_counter()
    proc = subprocess.run(cmd, input=line, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"produce exit {proc.returncode}")
    deadline = time.perf_counter() + 30
    while time.perf_counter() < deadline:
        n = ch(
            "SELECT count() FROM dws.daily_features_flink "
            f"WHERE symbol = '{symbol}' AND feature_version = 'flink-1d-v2'"
        )
        if n and int(n) > 0:
            return {"symbol": symbol, "ms": round((time.perf_counter() - t0) * 1000, 1)}
        time.sleep(0.2)
    return {"symbol": symbol, "ms": None, "error": "30 秒内未落库"}


def main() -> None:
    token = login()
    java = subprocess.run(
        ["java", "-cp",
         "deploy/flink/jobs/target/market-bar-job.jar:deploy/flink/build/flink-dist-1.18.1.jar:"
         + ":".join(str(p) for p in (ROOT / "deploy/flink/lib").glob("*.jar")),
         "com.fintech.regime.flink.FormulaCheck", "bench"],
        cwd=ROOT, check=False, capture_output=True, text=True,
    )
    report = {
        "measured_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "host": {
            "system": platform.platform(),
            "machine": platform.machine(),
            "python": platform.python_version(),
            "note": "本机 Docker 栈。不是赛题里要声明的云主机环境。",
        },
        "feature_compute_python": feature_latency(),
        "feature_compute_java": (java.stdout or java.stderr).strip(),
        "feature_throughput_python": feature_throughput(),
        "regime": regime_latency(token),
        "e2e": [e2e_once(i) for i in range(1, 4)],
    }
    e2e_ms = [row["ms"] for row in report["e2e"] if row.get("ms") is not None]
    report["e2e_summary"] = {
        "method": "Kafka 写入到 ClickHouse 可查到，含 5 秒刷写，3 次",
        "p50_ms": round(pct(e2e_ms, 0.50), 1) if e2e_ms else None,
        "max_ms": round(max(e2e_ms), 1) if e2e_ms else None,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
