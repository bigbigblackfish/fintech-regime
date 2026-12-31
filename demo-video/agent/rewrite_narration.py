"""用外部 LLM 改写演示视频解说词，输出新的 NARRATION.json。

设计原则（对齐赛题「AI 协作规范」）：
- LLM 只生成 text / subtitle 两个字段；id / visual 由程序锁定为原样，杜绝画面错配。
- 段数、字段结构、visual 映射严格校验；不合法则拒绝写入，保留原文件。
- 数字真实性靠 prompt 硬约束（不得编造性能数字、不得改动已有数字）；原文案由 agent 备份可回滚。
- OpenAI 兼容 /chat/completions；URL/KEY/MODEL 从 agent/config.json 读取（KEY 解密）。

用法：python rewrite_narration.py --out <输出路径>
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

from cryptography.fernet import Fernet

ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "demo-video"
AGENT = DEMO / "agent"
CONFIG = AGENT / "config.json"
SOURCE = DEMO / "NARRATION.json"

SYSTEM_PROMPT = """你是金融科技竞赛项目「金融市场状态识别与智能投研平台」的演示视频解说词撰写专家。
任务：根据提供的最新增量材料，改写解说词，使其准确反映当前应用状态。

硬性规则（违反即失败）：
1. 必须输出严格的 JSON，结构为 {"segments":[{"id":"00","text":"...","subtitle":"..."}, ...]}。
2. segments 数量与输入完全一致，id 与输入的每一段一一对应、顺序不变、值不变。
3. 只输出 id / text / subtitle 三个字段，不要输出 visual、target_dur 等其它字段。
4. subtitle 控制在 24 字以内的一行中文；text 为 40~100 字的口语化解说。
5. 每段 text 必须与其 visual 对应：card:intro=开场、arch:*=架构说明、shot:xxx=对应功能页。
6. 数字真实性：只能使用材料中明确出现的数字；不得编造、不得夸大性能（如准确率、延迟、吞吐）；
   若材料没有数字支撑，就用定性表述，绝不臆造百分比或指标。
7. 语言为中文，风格专业、简洁、有信息量，面向竞赛评委。
8. 只输出 JSON，不要任何解释文字、不要 markdown 代码围栏。
9. shot:05-news 对应画面为「公司公告 + PDF 预览」，解说勿引导观众打开「研究报告」或展示主办方脱敏研报正文；国元镜头可说明研报已入库备查但演示不展开。"""

USER_TEMPLATE = """以下是增量材料（README 摘要、架构要点、当前数据快照）：
---
{context}
---

以下是当前解说词（作为风格与结构样例，你只需按最新材料改写 text 与 subtitle）：
---
{narration}
---

请按要求输出改写后的 JSON。"""


def _fernet() -> Fernet:
    secret = os.getenv("LLM_CONFIG_SECRET", "")
    if not secret:
        for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
            if line.startswith("LLM_CONFIG_SECRET="):
                secret = line.split("=", 1)[1].strip()
                break
    if not secret:
        raise RuntimeError("缺少 LLM_CONFIG_SECRET")
    key = base64.urlsafe_b64encode(secret.encode("utf-8")[:32].ljust(32, b"0"))
    return Fernet(key)


def _load_config() -> dict:
    if not CONFIG.exists():
        raise RuntimeError("未找到 agent/config.json，请先在「LLM 配置」页保存 URL/KEY")
    raw = json.loads(CONFIG.read_text(encoding="utf-8"))
    if isinstance(raw.get("profiles"), dict):          # v2 多方案：取「当前使用」方案
        profiles = raw["profiles"]
        active = raw.get("active", "")
        if active not in profiles:
            active = next(iter(profiles), "")
        raw = profiles.get(active, {})
    return raw


def _build_context() -> str:
    """拼装可追溯的增量材料：README 摘要 + 架构图要点 + 截图元数据。"""
    parts = []
    readme = ROOT / "README.md"
    if readme.exists():
        txt = readme.read_text(encoding="utf-8")
        parts.append("【README 摘要】\n" + txt[:4000])
    arch = DEMO / "render-arch.mjs"
    if arch.exists():
        txt = arch.read_text(encoding="utf-8")
        hits = re.findall(r"class=\"card\">([^<]+)<small>([^<]+)</small>", txt)
        if hits:
            parts.append("【架构组件】\n" + "\n".join(f"- {a}：{b}" for a, b in hits[:20]))
    meta = DEMO / "frames/capture-meta.json"
    if meta.exists():
        try:
            m = json.loads(meta.read_text(encoding="utf-8"))
            titles = [v.get("title", "") for v in m.get("meta", {}).values() if v.get("ok")]
            parts.append("【已采集页面】\n" + "、".join(t for t in titles if t))
        except Exception:
            pass
    return "\n\n".join(parts)[:6000]


def _call_llm(cfg: dict, messages: list[dict]) -> str:
    key = _fernet().decrypt(cfg["api_key_enc"].encode("utf-8")).decode("utf-8")
    url = cfg["base_url"].rstrip("/") + "/chat/completions"
    payload = {
        "model": cfg["model"],
        "messages": messages,
        "temperature": cfg.get("temperature", 0.3),
        "max_tokens": cfg.get("max_tokens", 3000),
        "response_format": {"type": "json_object"},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST",
    )
    # 绕过系统代理直连外部 API（避免 HTTP_PROXY 导致 502 Tunnel failed）
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=60) as res:
        body = json.loads(res.read().decode("utf-8"))
    return body["choices"][0]["message"]["content"]


def _extract_json(raw: str) -> dict:
    text = raw.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise RuntimeError("LLM 未返回 JSON 对象")
    return json.loads(text[start:end + 1])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, help="新 NARRATION.json 输出路径")
    args = ap.parse_args()

    try:
        cfg = _load_config()
        if not cfg.get("base_url") or not cfg.get("model") or not cfg.get("api_key_enc"):
            print("未配置外部 LLM：请先在「LLM 配置」页填写 URL、KEY 与模型名", file=sys.stderr)
            return 4
    except (RuntimeError, ValueError) as ex:
        print(f"读取 LLM 配置失败: {ex}", file=sys.stderr)
        return 4
    source = json.loads(SOURCE.read_text(encoding="utf-8"))
    original = source["segments"]
    id_to_visual = {s["id"]: s["visual"] for s in original}

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": USER_TEMPLATE.format(
            context=_build_context(),
            narration=json.dumps(original, ensure_ascii=False),
        )},
    ]
    try:
        raw = _call_llm(cfg, messages)
        result = _extract_json(raw)
    except (urllib.error.HTTPError, urllib.error.URLError, KeyError, ValueError) as ex:
        print(f"LLM 调用/解析失败: {ex}", file=sys.stderr)
        return 2

    new_segments = result.get("segments")
    if not isinstance(new_segments, list) or len(new_segments) != len(original):
        print("校验失败：段数不一致", file=sys.stderr)
        return 3

    fixed = []
    for orig, new in zip(original, new_segments):
        if new.get("id") != orig["id"]:
            print(f"校验失败：id 顺序错配 {orig['id']} vs {new.get('id')}", file=sys.stderr)
            return 3
        text = str(new.get("text", "")).strip()
        sub = str(new.get("subtitle", "")).strip()
        if not (20 <= len(text) <= 180 and 1 <= len(sub) <= 30):
            print(f"校验失败：{orig['id']} 文本长度越界", file=sys.stderr)
            return 3
        fixed.append({
            "id": orig["id"],
            "visual": id_to_visual[orig["id"]],   # 程序锁定，不信任 LLM 输出
            "text": text,
            "subtitle": sub,
            "target_dur": orig.get("target_dur"),
        })

    out = {
        "voice": source.get("voice", "zh-CN-YunyangNeural"),
        "rate": source.get("rate", "-4%"),
        "note": "由外部 LLM 改写；id/visual 由程序锁定，数字真实性经 prompt 约束，原文案已备份可回滚。",
        "segments": fixed,
    }
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"改写完成：{len(fixed)} 段 -> {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
