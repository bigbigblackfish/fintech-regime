"""容器/服务时钟状态：供运维页展示漂移与校时建议。

比较一律用 UTC epoch；业务日历仍按 Asia/Shanghai 展示，避免把时区差误判成漂移。
本模块只做检测与文案，不在应用内改系统时钟（Windows 校时见 deploy/windows/sync-docker-clock.ps1）。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

try:
    from zoneinfo import ZoneInfo

    SHANGHAI = ZoneInfo("Asia/Shanghai")
except Exception:  # noqa: BLE001 — 无 tzdata 时退回固定东八区
    SHANGHAI = timezone(timedelta(hours=8))

# 浏览器 ↔ 数据服务：网络 RTT 噪声约数百毫秒，30s 起告警。
WARN_DRIFT_SEC = 30.0
# 休眠后 WSL/Docker 常见数分钟～数小时落后。
CRIT_DRIFT_SEC = 300.0

SYNC_CMD = (
    "powershell -ExecutionPolicy Bypass -File .\\deploy\\windows\\sync-docker-clock.ps1"
)


def classify_drift(drift_sec: float | None, *, warn: float = WARN_DRIFT_SEC, crit: float = CRIT_DRIFT_SEC) -> str:
    if drift_sec is None:
        return "unknown"
    mag = abs(float(drift_sec))
    # 阈值「起」生效：30s 起算 warn、300s 起算 critical，故用 < 而非 <=。
    if mag < warn:
        return "ok"
    if mag < crit:
        return "warn"
    return "critical"


def _fmt_iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def actions_for(level: str, *, browser_vs_svc: float | None, mysql_vs_svc: float | None) -> list[str]:
    """按严重程度给出可执行建议（中文，给前端直接展示）。"""
    if level == "ok":
        tips = [
            "浏览器与数据服务 UTC 一致，无需校时。",
            "库内 DATETIME 多为 UTC 墙上时间；业务日按 Asia/Shanghai，勿把 +8 小时显示差当成漂移。",
        ]
        if mysql_vs_svc is not None and abs(mysql_vs_svc) >= WARN_DRIFT_SEC:
            tips.append(
                f"注意：MySQL 与 data-svc 仍差 {mysql_vs_svc:+.0f}s，请检查 mysql 容器是否与 Docker VM 时钟脱节。"
            )
        return tips

    tips: list[str] = []
    if browser_vs_svc is not None:
        direction = "快于" if browser_vs_svc > 0 else "慢于"
        tips.append(
            f"浏览器 UTC {direction} 数据服务约 {abs(browser_vs_svc):.0f}s。"
            "若本机时间正确，多半是 Docker Desktop（WSL2）休眠后落后。"
        )
    tips.append(f"在仓库根目录执行：{SYNC_CMD}")
    tips.append("或重新运行 start-windows.ps1（拉栈前会自动校时）。")
    if level == "critical":
        tips.append("若仍偏离：以管理员执行 w32tm /resync，或重启 Docker Desktop 后再跑校时脚本。")
        tips.append("校时后无需重建镜像；已在跑的作业若按错误墙钟入队，请在数据接入里核对计划与水位。")
    tips.append("也可先核对本机（Windows）时间是否开启「自动设置时间」；浏览器跟错本机时也会显示漂移。")
    return tips


def snapshot(
    *,
    client_epoch: float | None = None,
    mysql_epoch: float | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """组装 API 载荷。now 仅用于单测注入。"""
    now_utc = now.astimezone(timezone.utc) if now else datetime.now(timezone.utc)
    server_epoch = now_utc.timestamp()
    sh = now_utc.astimezone(SHANGHAI)

    browser_vs_svc: float | None = None
    if client_epoch is not None:
        browser_vs_svc = float(client_epoch) - server_epoch

    mysql_vs_svc: float | None = None
    if mysql_epoch is not None:
        mysql_vs_svc = float(mysql_epoch) - server_epoch

    # 展示用主漂移：优先浏览器 vs 服务；无客户端参数时退回 mysql vs 服务。
    primary = browser_vs_svc if browser_vs_svc is not None else mysql_vs_svc
    level = classify_drift(primary)
    # 浏览器正常但 MySQL 脱节时仍要抬升告警。
    mysql_level = classify_drift(mysql_vs_svc)
    if mysql_level == "critical" or (mysql_level == "warn" and level == "ok"):
        level = mysql_level if level == "ok" else (
            "critical" if "critical" in (level, mysql_level) else level
        )

    return {
        "status": level,
        "server_utc_epoch": round(server_epoch, 3),
        "server_utc": _fmt_iso(now_utc.replace(tzinfo=timezone.utc)),
        "server_shanghai": _fmt_iso(sh),
        "business_tz": "Asia/Shanghai",
        "client_epoch": round(float(client_epoch), 3) if client_epoch is not None else None,
        "mysql_utc_epoch": round(float(mysql_epoch), 3) if mysql_epoch is not None else None,
        "drift": {
            "browser_minus_svc_sec": (
                round(browser_vs_svc, 3) if browser_vs_svc is not None else None
            ),
            "mysql_minus_svc_sec": (
                round(mysql_vs_svc, 3) if mysql_vs_svc is not None else None
            ),
        },
        "thresholds": {"warn_sec": WARN_DRIFT_SEC, "critical_sec": CRIT_DRIFT_SEC},
        "actions": actions_for(level, browser_vs_svc=browser_vs_svc, mysql_vs_svc=mysql_vs_svc),
        "sync_command": SYNC_CMD,
    }
