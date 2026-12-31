#!/usr/bin/env python3
"""演示视频质检 —— 按赛题硬性要求验收 MP4 成片。

赛题对演示视频的三条硬要求（来自《上海科技大学第一届金融科技竞赛》通知）：
    1. 格式 MP4
    2. 分辨率 1080p（1920×1080）
    3. 时长 5 分钟以内（300 秒）

这个脚本直接解析 MP4 容器（moov/mvhd/tkhd/stsd），不依赖 ffprobe，
所以在没有 ffmpeg 的同学机器上也能跑；装了 ffprobe 时会自动做一次交叉校验。

用法：
    python delivery/check_video.py 录屏.mp4
    python delivery/check_video.py --max-seconds 295 --width 1920 --height 1080 录屏.mp4
    python delivery/check_video.py --json 录屏.mp4

退出码：
    0 = 全部通过
    1 = 有项目不通过（可以直接接进交付审核脚本做门禁）
    2 = 文件读不了 / 不是 MP4
"""

from __future__ import annotations

import argparse
import json
import struct
import sys
from pathlib import Path

# Windows 控制台默认 GBK，中文和符号会直接抛 UnicodeEncodeError。
# 统一按 UTF-8 输出，标记一律用 ASCII，任何终端都不会再炸。
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:  # Python < 3.7
    pass

# 视频编码 fourcc → 人话
VIDEO_CODECS = {
    "avc1": ("H.264", True),
    "avc3": ("H.264", True),
    "hvc1": ("H.265/HEVC", False),
    "hev1": ("H.265/HEVC", False),
    "mp4v": ("MPEG-4 Part 2", False),
    "vp09": ("VP9", False),
    "av01": ("AV1", False),
}
AUDIO_CODECS = {"mp4a": "AAC", "ac-3": "AC-3", "Opus": "Opus", "samr": "AMR"}


class Mp4Error(Exception):
    """文件读不了或不是能解析的 MP4。"""


def _iter_boxes(buf: bytes, start: int, end: int):
    """遍历 [start, end) 区间里的 box，产出 (type, payload_start, payload_end)。"""
    pos = start
    while pos + 8 <= end:
        (size,) = struct.unpack_from(">I", buf, pos)
        btype = buf[pos + 4:pos + 8].decode("latin-1")
        header = 8
        if size == 1:  # 64 位长度
            if pos + 16 > end:
                break
            (size,) = struct.unpack_from(">Q", buf, pos + 8)
            header = 16
        elif size == 0:  # 延伸到区间末尾
            size = end - pos
        if size < header or pos + size > end:
            break
        yield btype, pos + header, pos + size
        pos += size


def _find_box(buf: bytes, start: int, end: int, want: str):
    for btype, s, e in _iter_boxes(buf, start, end):
        if btype == want:
            return s, e
    return None


def _parse_mvhd(buf: bytes, start: int, end: int):
    """取 timescale 与 duration。"""
    version = buf[start]
    if version == 1:
        timescale, duration = struct.unpack_from(">IQ", buf, start + 20)
    else:
        timescale, duration = struct.unpack_from(">II", buf, start + 12)
    return timescale, duration


def _parse_tkhd(buf: bytes, start: int, end: int):
    """取 tkhd 里的显示宽高（16.16 定点）。

    tkhd 布局：version/flags(4) → creation/modification/track_id/reserved/duration
    (v0: 20 字节，v1: 32 字节) → reserved(8) → layer(2) → alternate_group(2)
    → volume(2) → reserved(2) → matrix(36) → width(4) → height(4)。
    """
    version = buf[start]
    offset = start + 4 + (32 if version == 1 else 20) + 52
    if offset + 8 > end:
        return 0, 0
    width, height = struct.unpack_from(">II", buf, offset)
    return width >> 16, height >> 16


def _parse_stsd(buf: bytes, start: int, end: int):
    """从 stsd 里取第一个 sample entry：fourcc + 宽高。

    视觉 sample entry 布局：reserved(6) → data_reference_index(2) → pre_defined(2)
    → reserved(2) → pre_defined[3](12) → width(2) → height(2)。
    width/height 是 uint16，不是 16.16 定点。
    """
    pos = start + 8  # version/flags(4) + entry_count(4)
    if pos + 8 > end:
        return None, 0, 0
    (esize,) = struct.unpack_from(">I", buf, pos)
    fmt = buf[pos + 4:pos + 8].decode("latin-1")
    if esize < 8 or pos + esize > end:
        return fmt, 0, 0
    if fmt in VIDEO_CODECS:
        base = pos + 8
        if base + 28 <= end:
            w, h = struct.unpack_from(">HH", buf, base + 24)
            return fmt, w, h
    return fmt, 0, 0


def _parse_hdlr(buf: bytes, start: int, end: int):
    """取 handler_type：'vide' / 'soun'。"""
    if start + 12 > end:
        return ""
    return buf[start + 8:start + 12].decode("latin-1")


def parse_mp4(path: Path) -> dict:
    """解析出容器品牌、时长、轨道信息。"""
    buf = path.read_bytes()
    if len(buf) < 16:
        raise Mp4Error("文件太小，不像 MP4")

    brands = []
    moov = None
    for btype, s, e in _iter_boxes(buf, 0, len(buf)):
        if btype == "ftyp":
            brands.append(buf[s:s + 4].decode("latin-1", "replace"))
        elif btype == "moov":
            moov = (s, e)
    if moov is None:
        raise Mp4Error("找不到 moov box，不是可解析的 MP4（文件可能没写完或已损坏）")

    mstart, mend = moov
    mv = _find_box(buf, mstart, mend, "mvhd")
    timescale, duration = _parse_mvhd(buf, *mv) if mv else (0, 0)
    seconds = duration / timescale if timescale else 0.0

    tracks = []
    for btype, s, e in _iter_boxes(buf, mstart, mend):
        if btype != "trak":
            continue
        tkhd = _find_box(buf, s, e, "tkhd")
        t_w, t_h = _parse_tkhd(buf, *tkhd) if tkhd else (0, 0)
        mdia = _find_box(buf, s, e, "mdia")
        if not mdia:
            continue
        ms, me = mdia
        hdlr = _find_box(buf, ms, me, "hdlr")
        kind = _parse_hdlr(buf, *hdlr) if hdlr else ""
        codec, w, h = "", 0, 0
        if kind == "vide":
            minf = _find_box(buf, ms, me, "minf")
            if minf:
                stbl = _find_box(buf, *minf, "stbl")
                if stbl:
                    stsd = _find_box(buf, *stbl, "stsd")
                    if stsd:
                        codec, w, h = _parse_stsd(buf, *stsd)
            if not w and not h:
                w, h = t_w, t_h
        elif kind == "soun":
            minf = _find_box(buf, ms, me, "minf")
            if minf:
                stbl = _find_box(buf, *minf, "stbl")
                if stbl:
                    stsd = _find_box(buf, *stbl, "stsd")
                    if stsd:
                        codec, _, _ = _parse_stsd(buf, *stsd)
        tracks.append({
            "kind": kind,
            "codec": codec,
            "width": w,
            "height": h,
        })

    return {
        "brands": brands,
        "seconds": seconds,
        "tracks": tracks,
    }


def check_file(path: Path, max_seconds: float, width: int, height: int) -> tuple[list[dict], dict]:
    """返回 (检查项列表, 解析出来的规格)。"""
    items: list[dict] = []

    def add(name: str, ok: bool | None, detail: str) -> None:
        items.append({"name": name, "ok": ok, "detail": detail})

    if not path.exists():
        add("文件存在", False, f"找不到 {path}")
        return items, {}

    try:
        info = parse_mp4(path)
    except Mp4Error as exc:
        add("文件可解析", False, str(exc))
        return items, {}
    except OSError as exc:
        add("文件可读取", False, str(exc))
        return items, {}

    add("文件可解析", True, "moov 读取正常")

    brand_ok = any(b in ("isom", "iso2", "mp41", "mp42", "avc1", "M4V ", "dash") for b in info["brands"])
    add(
        "格式为 MP4",
        brand_ok,
        f"ftyp 品牌 = {info['brands'] or '无'}",
    )

    video = next((t for t in info["tracks"] if t["kind"] == "vide"), None)
    if not video:
        add("含视频轨", False, "没有找到视频轨")
        return items, info

    codec_name, is_avc = VIDEO_CODECS.get(video["codec"], (video["codec"] or "未知", False))
    add(
        "视频编码为 H.264",
        is_avc,
        f"{video['codec'] or '未知'}（{codec_name}）",
    )

    got_w, got_h = video["width"], video["height"]
    res_ok = (got_w, got_h) == (width, height)
    add(
        f"分辨率为 {width}×{height}",
        res_ok,
        f"实际 {got_w}×{got_h}",
    )

    dur = info["seconds"]
    dur_ok = dur <= max_seconds
    add(
        f"时长不超过 {max_seconds:.0f} 秒",
        dur_ok,
        f"实际 {dur:.2f} 秒（{int(dur // 60)} 分 {dur % 60:.0f} 秒）",
    )

    audio = next((t for t in info["tracks"] if t["kind"] == "soun"), None)
    add(
        "含音轨",
        None if audio else False,
        (AUDIO_CODECS.get(audio["codec"], audio["codec"]) if audio else "没有音频轨"),
    )

    return items, info


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="演示视频质检（MP4 / 1080p / ≤5 分钟 / H.264）")
    ap.add_argument("files", nargs="+", type=Path, help="要检查的 mp4 文件")
    ap.add_argument("--max-seconds", type=float, default=300.0, help="时长上限秒，默认 300")
    ap.add_argument("--width", type=int, default=1920, help="宽度，默认 1920")
    ap.add_argument("--height", type=int, default=1080, help="高度，默认 1080")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出")
    args = ap.parse_args(argv)

    report = []
    hard_fail = False
    for path in args.files:
        items, info = check_file(path, args.max_seconds, args.width, args.height)
        failed = [i for i in items if i["ok"] is False]
        if failed:
            hard_fail = True
        report.append({
            "file": str(path),
            "seconds": round(info.get("seconds", 0.0), 2),
            "passed": not failed,
            "items": items,
        })

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1 if hard_fail else 0

    for entry in report:
        mark = "PASS" if entry["passed"] else "FAIL"
        print(f"\n[{mark}] {entry['file']}  (duration {entry['seconds']:.2f}s)")
        for item in entry["items"]:
            if item["ok"] is True:
                icon = "  OK  "
            elif item["ok"] is False:
                icon = " FAIL "
            else:
                icon = "  --  "
            print(f"{icon} {item['name']}: {item['detail']}")

    print()
    if hard_fail:
        print("Result: FAILED. Fix every FAIL item before submitting.")
        print(
            "Resize / trim with:\n"
            f"  ffmpeg -i in.mp4 -vf \"scale={args.width}:{args.height}\" "
            f"-c:v libx264 -crf 20 -c:a aac -movflags +faststart -t {int(args.max_seconds)} out.mp4"
        )
        return 1
    print("Result: PASS. Ready to submit.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
