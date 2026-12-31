"""演示视频宿主机 agent。

职责：在宿主机调度 demo-video 脚本链（Node/Playwright/FFmpeg/edge-tts 均在宿主机），
对外提供配置管理、连通测试、一键生成、进度查询、产物下载与 3 版归档。

启动（用项目 .venv-test，含 fastapi/uvicorn/cryptography）：
    cd C:/ShTech/量化/demo-video/agent
     ../../.venv-test/Scripts/python.exe -m uvicorn agent:app --host 0.0.0.0 --port 8099

监听 0.0.0.0（容器经 host.docker.internal 访问），用 X-DV-Token 校验；
前端经 Vite /dvapi 代理访问，不直接暴露给浏览器。
密钥加密：config.json 的 api_key_enc 用 Fernet 加密，密钥取自 .env 的 LLM_CONFIG_SECRET。
"""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parents[2]          # C:/ShTech/量化
DEMO = ROOT / "demo-video"                           # 脚本链工作目录
AGENT = DEMO / "agent"
CONFIG_PATH = AGENT / "config.json"
AUDIT_PATH = AGENT / "audit.log"
RUNS_DIR = DEMO / "runs"
CURRENT_MP4 = DEMO / "regime-demo-pro.mp4"
KEEP_VERSIONS = 3
_META_CACHE: dict = {}

NODE = "node"
FF = ROOT.parent / "Users/MR/AppData/Local/com.minimax.hub/current/resources/ffmpeg/ffmpeg.exe"
# 上面路径在 Windows 下等价于 C:/Users/MR/...；用绝对路径更稳
FF = Path("C:/Users/MR/AppData/Local/com.minimax.hub/current/resources/ffmpeg/ffmpeg.exe")
FF_PROBE = FF.with_name("ffprobe.exe")
PY_VENV = ROOT / ".venv-test/Scripts/python.exe"
PY_SYS = ROOT / ".venv-test/Scripts/python.exe"      # 两个 python 脚本都用 venv（含 edge-tts? 见下注）
# Windows 下 "bash" 会被解析到 WSL 的 bash.exe（可能不可用）；显式用 Git Bash。
BASH = "C:/Program Files/Git/bin/bash.exe"
if not Path(BASH).exists():
    BASH = "bash"

app = FastAPI(title="demo-video-agent", version="0.1.0")


def _env_value(name: str) -> str:
    val = os.getenv(name, "")
    if val:
        return val
    env_file = ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if line.startswith(name + "="):
                return line.split("=", 1)[1].strip()
    return ""


DV_AGENT_TOKEN = _env_value("DV_AGENT_TOKEN")


@app.middleware("http")
async def _token_guard(request: Request, call_next):
    if DV_AGENT_TOKEN and request.headers.get("x-dv-token") != DV_AGENT_TOKEN:
        return JSONResponse({"detail": "invalid agent token"}, status_code=401)
    return await call_next(request)


# edge-tts 装在系统 python；generate-tts.py 用系统 python 跑，make-audio.py 用 venv（numpy）
PY_EDGE = None  # 启动时探测，见 _detect_pythons()


def _detect_pythons() -> None:
    global PY_EDGE
    # edge-tts 装在系统 python（PATH 里的 python），不在 .venv-test；动态解析更稳。
    candidates = ["python", "python3", str(ROOT / ".venv-test/Scripts/python.exe")]
    for p in candidates:
        try:
            r = subprocess.run([p, "-c", "import edge_tts"], capture_output=True, timeout=15)
            if r.returncode == 0:
                if p in ("python", "python3"):
                    resolved = subprocess.run(
                        [p, "-c", "import sys; print(sys.executable)"], capture_output=True, text=True, timeout=15
                    ).stdout.strip()
                    PY_EDGE = Path(resolved) if resolved else Path(p)
                else:
                    PY_EDGE = Path(p)
                break
        except Exception:
            pass


def _fernet() -> Fernet:
    secret = _env_value("LLM_CONFIG_SECRET")
    if not secret:
        raise RuntimeError("缺少 LLM_CONFIG_SECRET，无法加解密密钥")
    key = base64.urlsafe_b64encode(secret.encode("utf-8")[:32].ljust(32, b"0"))
    return Fernet(key)


DEFAULT_PROFILE = "默认配置"


def _read_store() -> dict:
    """读 v2 多方案存储 {version, active, profiles:{name:{...}}}；v1 扁平配置迁移为「默认配置」方案。"""
    empty = {"version": 2, "active": "", "profiles": {}}
    if not CONFIG_PATH.exists():
        return empty
    try:
        raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return empty
    if not isinstance(raw, dict) or not raw:
        return empty
    if isinstance(raw.get("profiles"), dict):
        profiles = raw["profiles"]
        active = raw.get("active", "")
        if active not in profiles:
            active = next(iter(profiles), "")
        return {"version": 2, "active": active, "profiles": profiles}
    return {"version": 2, "active": DEFAULT_PROFILE, "profiles": {DEFAULT_PROFILE: raw}}


def _write_store(store: dict) -> None:
    CONFIG_PATH.write_text(json.dumps(store, ensure_ascii=False, indent=2), encoding="utf-8")


def _read_config() -> dict:
    """返回「当前使用」（active）的方案，供生成链路与连通测试直接取字段。"""
    store = _read_store()
    return store["profiles"].get(store["active"], {})


def _decrypt_key(cfg: dict) -> str:
    enc = cfg.get("api_key_enc", "")
    if not enc:
        return ""
    try:
        return _fernet().decrypt(enc.encode("utf-8")).decode("utf-8")
    except (InvalidToken, RuntimeError):
        return ""


def _mask(cfg: dict) -> dict:
    key = _decrypt_key(cfg)
    return {
        "base_url": cfg.get("base_url", ""),
        "model": cfg.get("model", ""),
        "temperature": cfg.get("temperature", 0.3),
        "max_tokens": cfg.get("max_tokens", 3000),
        "configured": bool(key),
        "key_tail": key[-4:] if key else "",
        "updated_at": cfg.get("updated_at", ""),
        "last_test": cfg.get("last_test", ""),
    }


def _config_view(store: dict) -> dict:
    """前端可见的完整配置视图：active 方案字段（兼容旧结构）+ 方案列表。"""
    out = _mask(store["profiles"].get(store["active"], {}))
    out["active"] = store["active"]
    out["profiles"] = [{"name": n, **_mask(p)} for n, p in store["profiles"].items()]
    return out


def _audit(action: str, detail: str = "") -> None:
    line = f"{datetime.now().isoformat(timespec='seconds')}\t{action}\t{detail}\n"
    with AUDIT_PATH.open("a", encoding="utf-8") as f:
        f.write(line)


def _video_meta() -> dict:
    """读当前成片的时长与分辨率；按文件 mtime 缓存，避免轮询反复起 ffprobe。"""
    meta = {"duration": "", "resolution": ""}
    if not CURRENT_MP4.exists():
        return meta
    mtime = CURRENT_MP4.stat().st_mtime
    if _META_CACHE.get("mtime") == mtime:
        return {"duration": _META_CACHE.get("duration", ""), "resolution": _META_CACHE.get("resolution", "")}
    if FF_PROBE.exists():
        try:
            r = subprocess.run(
                [str(FF_PROBE), "-v", "error", "-show_entries", "stream=width,height:format=duration",
                 "-of", "json", str(CURRENT_MP4)],
                capture_output=True, text=True, timeout=20,
            )
            data = json.loads(r.stdout)
            stream = (data.get("streams") or [{}])[0]
            width, height = stream.get("width"), stream.get("height")
            if width and height:
                meta["resolution"] = f"{width}x{height}"
            duration = (data.get("format") or {}).get("duration")
            if duration:
                seconds = int(float(duration))
                meta["duration"] = f"{seconds // 60}:{seconds % 60:02d}"
        except Exception:
            pass
    _META_CACHE.update({"mtime": mtime, "duration": meta["duration"], "resolution": meta["resolution"]})
    return meta


def _classify_error(ex: Exception) -> str:
    """把连通测试的异常映射为前端可展示的错误分类。"""
    text = f"{type(ex).__name__}: {ex}"
    low = text.lower()
    if isinstance(ex, urllib.error.HTTPError):
        if ex.code in (401, 403) or "auth" in low or "api key" in low or "unauthorized" in low:
            return "鉴权失败"
        if ex.code in (400, 404) and ("model" in low or "模型" in text):
            return "模型不存在"
        if ex.code == 429:
            return "请求限流"
    if isinstance(ex, (urllib.error.URLError, TimeoutError, ConnectionError, OSError)):
        return "端点不可达"
    if "json" in low or "decode" in low or isinstance(ex, KeyError):
        return "返回非 JSON"
    if "auth" in low or "api key" in low or "unauthorized" in low:
        return "鉴权失败"
    return "请求失败"


def _write_log(job: dict, run_dir: Path) -> None:
    (run_dir / "job.log").write_text(job.get("log", ""), encoding="utf-8")


def _save_job(job: dict) -> None:
    job_path = RUNS_DIR / job["id"] / "job.json"
    job_path.parent.mkdir(parents=True, exist_ok=True)
    job_path.write_text(json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8")


def _load_job(job_id: str) -> dict | None:
    path = RUNS_DIR / job_id / "job.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _all_jobs() -> list[dict]:
    jobs = []
    if not RUNS_DIR.exists():
        return jobs
    for p in sorted(RUNS_DIR.glob("*/job.json"), key=lambda x: x.stat().st_mtime, reverse=True):
        try:
            jobs.append(json.loads(p.read_text(encoding="utf-8")))
        except Exception:
            pass
    return jobs


class ConfigIn(BaseModel):
    profile: str = ""            # 保存到的方案名；空 = 当前使用方案（无则「默认配置」）
    base_url: str = ""
    model: str = ""
    api_key: str = ""            # 空字符串 = 不更新现有 key
    temperature: float = 0.3
    max_tokens: int = 3000


class ProfileIn(BaseModel):
    profile: str = ""            # 方案名；空 = 当前使用方案


class GenerateIn(BaseModel):
    voice: str = "zh-CN-YunyangNeural"
    rate: str = "-4%"
    rewrite: bool = False        # 是否调用 LLM 改写文案


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "service": "demo-video-agent", "root": str(DEMO)}


@app.get("/config")
def get_config() -> dict:
    return _config_view(_read_store())


@app.put("/config")
def put_config(body: ConfigIn) -> dict:
    store = _read_store()
    name = (body.profile or "").strip() or store["active"] or DEFAULT_PROFILE
    if not name or len(name) > 30:
        raise HTTPException(400, "方案名称需为 1~30 个字符")
    p = dict(store["profiles"].get(name, {}))
    p.update({
        "base_url": body.base_url.strip(),
        "model": body.model.strip(),
        "temperature": body.temperature,
        "max_tokens": body.max_tokens,
        "updated_at": datetime.now().isoformat(timespec="seconds"),
    })
    if body.api_key:
        p["api_key_enc"] = _fernet().encrypt(body.api_key.encode("utf-8")).decode("utf-8")
    store["profiles"][name] = p
    if not store["active"]:
        store["active"] = name          # 首个保存的方案自动设为当前使用
    _write_store(store)
    _audit("config.save", f"profile={name} base_url={p['base_url']} model={p['model']}")
    return _config_view(store)


@app.post("/config/activate")
def activate_config(body: ProfileIn) -> dict:
    store = _read_store()
    name = (body.profile or "").strip()
    if name not in store["profiles"]:
        raise HTTPException(404, "配置方案不存在")
    store["active"] = name
    _write_store(store)
    _audit("config.activate", name)
    return _config_view(store)


@app.post("/config/profiles/delete")
def delete_profile(body: ProfileIn) -> dict:
    store = _read_store()
    name = (body.profile or "").strip()
    if name not in store["profiles"]:
        raise HTTPException(404, "配置方案不存在")
    if name == store["active"]:
        raise HTTPException(409, "该方案正在使用中，请先切换到其他方案再删除")
    del store["profiles"][name]
    _write_store(store)
    _audit("config.delete", name)
    return _config_view(store)


@app.post("/config/clear")
def clear_config(body: ProfileIn | None = None) -> dict:
    store = _read_store()
    name = ((body.profile if body else "") or "").strip() or store["active"]
    if name not in store["profiles"]:
        raise HTTPException(404, "配置方案不存在")
    store["profiles"][name].pop("api_key_enc", None)
    store["profiles"][name]["updated_at"] = datetime.now().isoformat(timespec="seconds")
    _write_store(store)
    _audit("config.clear", f"profile={name}")
    return _config_view(store)


@app.post("/config/test")
def test_config(body: ProfileIn | None = None) -> dict:
    store = _read_store()
    name = ((body.profile if body else "") or "").strip() or store["active"]
    cfg = store["profiles"].get(name)
    if cfg is None:
        raise HTTPException(404, "配置方案不存在")
    key = _decrypt_key(cfg)
    if not cfg.get("base_url") or not cfg.get("model") or not key:
        raise HTTPException(400, "该方案缺少 URL、模型名或 KEY，无法测试")
    url = cfg["base_url"].rstrip("/") + "/chat/completions"
    payload = {
        "model": cfg["model"],
        "messages": [{"role": "user", "content": "只回复 pong 两个字"}],
        "temperature": 0,
        "max_tokens": 16,
    }
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    started = time.time()
    try:
        # 绕过系统代理，直连外部 API（避免 HTTP_PROXY 导致 502 Tunnel failed）
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        req = urllib.request.Request(
            url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST"
        )
        with opener.open(req, timeout=30) as res:
            body = json.loads(res.read().decode("utf-8"))
        text = body["choices"][0]["message"]["content"][:40]
        result = {"ok": True, "reply": text, "kind": "", "ms": int((time.time() - started) * 1000)}
    except Exception as ex:
        result = {
            "ok": False,
            "kind": _classify_error(ex),
            "error": f"{type(ex).__name__}: {ex}"[:300],
            "ms": int((time.time() - started) * 1000),
        }
    cfg["last_test"] = datetime.now().isoformat(timespec="seconds") + (" OK" if result["ok"] else " FAIL")
    _write_store(store)
    _audit("config.test", f"profile={name} {'OK' if result['ok'] else 'FAIL'}")
    return result


@app.get("/status")
def status() -> dict:
    jobs = _all_jobs()
    current = None
    for j in jobs:
        if j.get("status") == "SUCCEEDED":
            current = j
            break
    size = CURRENT_MP4.stat().st_size if CURRENT_MP4.exists() else 0
    mtime = datetime.fromtimestamp(CURRENT_MP4.stat().st_mtime).isoformat(timespec="seconds") if size else ""
    meta = _video_meta()
    return {
        "current": {
            "file": CURRENT_MP4.name,
            "size_mb": round(size / 1024 / 1024, 1) if size else 0,
            "duration": meta["duration"],
            "resolution": meta["resolution"],
            "updated_at": mtime,
            "job_id": current.get("id") if current else "",
        },
        "history": [
            {k: j.get(k) for k in (
                "id", "status", "stage", "created_at", "finished_at", "triggered_by", "artifacts",
            )}
            for j in jobs[:KEEP_VERSIONS]
        ],
        "running": [j["id"] for j in jobs if j.get("status") in {"QUEUED", "RUNNING"}],
    }


@app.post("/generate")
def generate(body: GenerateIn) -> dict:
    running = [j for j in _all_jobs() if j.get("status") in {"QUEUED", "RUNNING"}]
    if running:
        raise HTTPException(409, f"已有生成任务进行中: {running[0]['id']}")
    job = {
        "id": datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6],
        "status": "QUEUED",
        "stage": "准备中",
        "progress": 0,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "finished_at": "",
        "triggered_by": "admin",
        "voice": body.voice,
        "rate": body.rate,
        "rewrite": body.rewrite,
        "message": "",
        "log": "",
        "artifacts": [],
    }
    run_dir = RUNS_DIR / job["id"]
    run_dir.mkdir(parents=True, exist_ok=True)
    _save_job(job)
    _audit("generate.start", job["id"])
    threading.Thread(target=_run_pipeline, args=(job,), daemon=True, name=f"video-{job['id']}").start()
    return {"job_id": job["id"]}


@app.get("/jobs/{job_id}")
def get_job(job_id: str) -> dict:
    job = _load_job(job_id)
    if not job:
        raise HTTPException(404, "任务不存在")
    return job


@app.get("/artifacts/{job_id}/{name}")
def download(job_id: str, name: str) -> FileResponse:
    if not re.fullmatch(r"[A-Za-z0-9_.\-]+", job_id) or not re.fullmatch(r"[A-Za-z0-9_.\-]+", name):
        raise HTTPException(400, "非法文件名")
    path = RUNS_DIR / job_id / name
    if not path.is_file() or RUNS_DIR not in path.resolve().parents:
        raise HTTPException(404, "文件不存在")
    return FileResponse(path, filename=name)


@app.delete("/runs/{job_id}")
def delete_run(job_id: str) -> dict:
    if not re.fullmatch(r"[A-Za-z0-9_.\-]+", job_id):
        raise HTTPException(400, "非法任务 ID")
    job = _load_job(job_id)
    if not job:
        raise HTTPException(404, "任务不存在")
    if job.get("status") in {"QUEUED", "RUNNING"}:
        raise HTTPException(409, "任务进行中，不能删除")
    run_dir = RUNS_DIR / job_id
    if run_dir.exists() and RUNS_DIR in run_dir.resolve().parents:
        shutil.rmtree(run_dir, ignore_errors=True)
    _audit("run.delete", job_id)
    return {"deleted": job_id}


def _set(job: dict, status: str | None, stage: str, progress: int, message: str = "") -> None:
    job["status"] = status or job["status"]
    job["stage"] = stage
    job["progress"] = progress
    if message:
        job["message"] = message
    _save_job(job)


def _run(job: dict, args: list[str], stage: str, progress: int, timeout: int = 600) -> None:
    _set(job, "RUNNING", stage, progress)
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    r = subprocess.run(args, cwd=str(DEMO), capture_output=True, text=True, timeout=timeout, env=env)
    out = (r.stdout or "")[-1500:]
    err = (r.stderr or "")[-800:]
    job["log"] += f"\n$ {' '.join(args)}\n{out}\n{err}\n"
    if r.returncode != 0:
        raise RuntimeError(f"{stage} 失败(exit={r.returncode}): {err[-300:] or out[-300:]}")
    _save_job(job)


def _run_pipeline(job: dict) -> None:
    run_dir = RUNS_DIR / job["id"]
    try:
        if not PY_EDGE:
            raise RuntimeError("未找到含 edge-tts 的 Python")
        # 0) 备份当前文案，便于回滚
        narr = DEMO / "NARRATION.json"
        if narr.exists():
            shutil.copy2(narr, run_dir / "narration-original.json")

        # 1) 采集真实页面
        _run(job, [NODE, "capture.mjs"], "采集页面", 10, timeout=300)

        # 2) LLM 改写文案（可选）
        if job.get("rewrite"):
            _set(job, "RUNNING", "LLM 改写文案", 25)
            r = subprocess.run(
                [str(PY_VENV), str(AGENT / "rewrite_narration.py"), "--out", str(run_dir / "NARRATION.json")],
                cwd=str(DEMO), capture_output=True, text=True, timeout=180,
            )
            job["log"] += f"\n$ rewrite_narration.py\n{(r.stdout or '')[-800:]}\n{(r.stderr or '')[-500:]}\n"
            if r.returncode != 0:
                raise RuntimeError(f"文案改写失败: {(r.stderr or r.stdout or '')[-300:]}")
            shutil.copy2(run_dir / "NARRATION.json", narr)
            shutil.copy2(narr, run_dir / "narration-generated.json")

        # 3) 配音 + 时长（edge-tts 逐段联网合成，约 1-2 分钟）
        _run(job, [str(PY_EDGE), "generate-tts.py"], "生成配音", 30, timeout=400)
        _set(job, "RUNNING", "配音完成", 45)

        # 4) 音轨
        _run(job, [str(PY_VENV), "make-audio.py"], "合成音轨", 58, timeout=180)

        # 5) 架构图
        _run(job, [NODE, "render-arch.mjs"], "绘制架构图", 70, timeout=180)

        # 6) 合成成片
        _run(job, [BASH, "build-final.sh"], "合成成片", 85, timeout=900)

        # 7) 校验
        _set(job, "RUNNING", "校验成片", 94)
        r = subprocess.run(
            [str(FF), "-hide_banner", "-v", "error", "-i", str(CURRENT_MP4), "-f", "null", "-"],
            capture_output=True, text=True, timeout=180,
        )
        if r.returncode != 0 or r.stderr.strip():
            raise RuntimeError(f"成片解码校验失败: {r.stderr[-300:]}")

        # 8) 归档产物 + 复制文案/时长
        for name in ("regime-demo-pro.mp4", "NARRATION.json", "timing.json"):
            src = DEMO / name
            if src.exists():
                shutil.copy2(src, run_dir / name)
        _write_log(job, run_dir)
        _set(job, "SUCCEEDED", "完成", 100, "成片已生成并通过解码校验")
        job["finished_at"] = datetime.now().isoformat(timespec="seconds")
        job["artifacts"] = [n for n in (
            "regime-demo-pro.mp4", "NARRATION.json", "timing.json", "narration-original.json", "job.log",
        ) if (run_dir / n).exists()]
        _save_job(job)
        _audit("generate.success", job["id"])

        # 9) 仅保留最近 3 版成功任务
        succeeded = [j for j in _all_jobs() if j.get("status") == "SUCCEEDED"]
        for old in succeeded[KEEP_VERSIONS:]:
            old_dir = RUNS_DIR / old["id"]
            if old_dir.exists():
                shutil.rmtree(old_dir, ignore_errors=True)
    except Exception as ex:
        job["message"] = str(ex)[:500]
        _write_log(job, run_dir)
        _set(job, "FAILED", "失败", job.get("progress", 0), job["message"])
        job["finished_at"] = datetime.now().isoformat(timespec="seconds")
        job["artifacts"] = [n for n in ("job.log", "narration-original.json") if (run_dir / n).exists()]
        _save_job(job)
        _audit("generate.fail", f"{job['id']} {job['message'][:120]}")


@app.on_event("startup")
def _startup() -> None:
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    _detect_pythons()
    _audit("agent.start", f"py_edge={PY_EDGE}")
