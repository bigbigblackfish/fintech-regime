#!/usr/bin/env python3
"""按仓库里的行情重算 dws.daily_features。

覆盖股票、指数、债券、商品、汇率。窗口不足写空值。
只删除并重灌特征表的月分区，不动 ods.market_bar。
演示用的 v1.0.0-seed 若与真实键不重叠，删分区后按原行放回。
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "packages"))

from etl_transform import build_breadth, build_features, feature_load_frame, log, ts  # noqa: E402

STAGE = HERE / "stage"
STAGE.mkdir(exist_ok=True)
FEATURE_FILE = STAGE / "ch_daily_features.tsv"
SEED_FILE = STAGE / "ch_daily_features_seed_keep.tsv"


def _env() -> dict[str, str]:
    env = {}
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        env[key.strip()] = val.strip().strip('"').strip("'")
    return env


ENV = _env()


def ch_download(sql: str, path: Path) -> None:
    proc = subprocess.run(
        ["curl", "-sS", "-u", f"{ENV['CH_USER']}:{ENV['CH_PASSWORD']}",
         "--data-binary", sql, f"http://localhost:{ENV.get('CH_HTTP_PORT', '8123')}/"],
        check=False, capture_output=True,
    )
    if proc.returncode != 0 or proc.stdout.startswith(b"Code:"):
        raise RuntimeError(proc.stdout.decode()[:500] or proc.stderr.decode()[:500])
    path.write_bytes(proc.stdout)


def ch_exec(sql: str) -> None:
    proc = subprocess.run(
        ["docker", "exec", "ch-regime", "clickhouse-client",
         "--user", ENV["CH_USER"], "--password", ENV["CH_PASSWORD"],
         "--query", sql],
        check=False, capture_output=True, text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or proc.stdout.strip())


def mysql_exec(sql: str) -> None:
    proc = subprocess.run(
        ["docker", "exec", "-i", "mysql-regime", "mysql",
         "--default-character-set=utf8mb4",
         "-uroot", f"-p{ENV['MYSQL_ROOT_PASSWORD']}", "regime", "-e", sql],
        check=False, capture_output=True, text=True,
    )
    err = "\n".join(line for line in proc.stderr.splitlines() if "Warning" not in line)
    if proc.returncode != 0:
        raise RuntimeError(err.strip())


def load_inputs() -> tuple[pd.DataFrame, pd.DataFrame]:
    bar_path = STAGE / "_bars_for_features.tsv"
    macro_path = STAGE / "_macro_for_features.tsv"
    ch_download(
        "SELECT symbol, toString(trade_date) AS date, open, high, low, close, "
        "amount, asset_type FROM dwd.bar_daily "
        "WHERE is_real = 1 AND asset_type IN "
        "('EQUITY','INDEX','BOND','COMMODITY','FX') "
        "FORMAT TSVWithNames",
        bar_path,
    )
    ch_download(
        "SELECT indicator_code, indicator_name, toString(period_end) AS period_end, "
        "toString(release_date) AS release_date, value, "
        "toString(available_at) AS available_at "
        "FROM dwd.macro_indicator FORMAT TSVWithNames",
        macro_path,
    )
    bars = pd.read_csv(bar_path, sep="\t")
    bars["date"] = pd.to_datetime(bars["date"])
    macro = pd.read_csv(macro_path, sep="\t")
    macro["period_end"] = pd.to_datetime(macro["period_end"])
    macro["release_date"] = pd.to_datetime(macro["release_date"])
    macro["available_at"] = pd.to_datetime(macro["available_at"])
    log(f"warehouse bars: {len(bars)} rows / {bars.symbol.nunique()} symbols")
    return bars, macro


def export_seed() -> pd.DataFrame:
    ch_download(
        "SELECT * FROM dws.daily_features "
        "WHERE feature_version = 'v1.0.0-seed' FORMAT TSVWithNames",
        SEED_FILE,
    )
    seed = pd.read_csv(SEED_FILE, sep="\t", keep_default_na=False)
    log(f"seed rows exported: {len(seed)}")
    return seed


def drop_feature_partitions(dates: pd.Series) -> None:
    months = pd.period_range(dates.min(), dates.max(), freq="M")
    dropped = 0
    for period in months:
        ym = period.strftime("%Y%m")
        proc = subprocess.run(
            ["docker", "exec", "ch-regime", "clickhouse-client",
             "--user", ENV["CH_USER"], "--password", ENV["CH_PASSWORD"],
             "--query", f"ALTER TABLE dws.daily_features DROP PARTITION '{ym}'"],
            check=False, capture_output=True, text=True,
        )
        if proc.returncode == 0:
            dropped += 1
    log(f"dropped feature partitions: {dropped}")


def insert_tsv(path: Path, chunk: int = 20000) -> None:
    header = path.read_text(encoding="utf-8").splitlines()[0]
    body = path.read_text(encoding="utf-8").splitlines()[1:]
    tmp = STAGE / "_feature_chunk.tsv"
    for start in range(0, len(body), chunk):
        part = body[start:start + chunk]
        tmp.write_text(header + "\n" + "\n".join(part) + "\n", encoding="utf-8")
        proc = subprocess.run(
            ["docker", "exec", "-i", "ch-regime", "clickhouse-client",
             "--user", ENV["CH_USER"], "--password", ENV["CH_PASSWORD"],
             "--max_insert_block_size", "10000",
             "--max_memory_usage", "250000000",
             "--max_insert_threads", "1",
             "--query", "INSERT INTO dws.daily_features FORMAT TSVWithNames"],
            check=False, capture_output=True, input=tmp.read_bytes(),
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.decode()[:800])
        log(f"inserted feature rows {start + len(part)}/{len(body)}")
    tmp.unlink(missing_ok=True)


def restore_seed(seed: pd.DataFrame, real: pd.DataFrame) -> None:
    del seed
    text = SEED_FILE.read_text(encoding="utf-8")
    lines = text.splitlines()
    if len(lines) <= 1:
        log("no seed rows to restore")
        return
    header = lines[0].split("\t")
    sym_i = header.index("symbol")
    date_i = header.index("trade_date")
    keys = set(zip(real["symbol"], real["trade_date"]))
    kept = [lines[0]]
    for line in lines[1:]:
        if not line.strip():
            continue
        cols = line.split("\t")
        if (cols[sym_i], cols[date_i][:10]) not in keys:
            kept.append(line)
    if len(kept) == 1:
        log("seed rows all overlap real keys, none restored")
        return
    out = STAGE / "_seed_restore.tsv"
    out.write_text("\n".join(kept) + "\n", encoding="utf-8")
    insert_tsv(out)
    log(f"restored non-overlapping seed rows: {len(kept) - 1}")


def main() -> None:
    seed = export_seed()
    bars, macro = load_inputs()
    breadth = build_breadth(bars)
    feat = build_features(bars, macro, breadth)
    frame = feature_load_frame(feat)
    if frame[["symbol", "trade_date"]].duplicated().any():
        raise SystemExit("特征主键重复，拒绝灌库")
    ordered = frame.sort_values(["symbol", "trade_date"])
    if ordered.groupby("symbol", sort=False).head(1)["ret_1d"].notna().any():
        raise SystemExit("有标的首日收益不是空值")
    ts(frame, str(FEATURE_FILE))
    drop_feature_partitions(pd.to_datetime(frame["trade_date"]))
    insert_tsv(FEATURE_FILE)
    restore_seed(seed, frame)
    end = frame["trade_date"].max()
    mysql_exec(
        "UPDATE ingestion_watermark SET "
        f"last_period_end='{end}', row_count={len(frame)}, last_run_at=NOW(), "
        "status='OK', note='股票指数债券商品汇率；窗口不足为空值' "
        "WHERE dataset='dws.daily_features' AND target='real-feat-v1'"
    )
    log(f"done: {len(frame)} rows, last {end}")


if __name__ == "__main__":
    main()
