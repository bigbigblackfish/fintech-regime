"""演示视频质检脚本的单元测试。

赛题对演示视频的三条硬要求是 MP4 / 1080p / 5 分钟以内，
这个脚本就是按这三条做门禁的，所以它自己的解析正确性必须有测试兜底。

测试里现造最小 MP4 容器（ftyp + moov/mvhd + trak(tkhd/mdia/hdlr/minf/stbl/stsd)），
不依赖任何外部 ffmpeg，也不依赖仓库里的样本视频。
"""

import importlib.util
import struct
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("check_video", _ROOT / "delivery" / "check_video.py")
check_video = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_video)


def _box(btype: bytes, payload: bytes) -> bytes:
    return struct.pack(">I", len(payload) + 8) + btype + payload


def _mvhd(timescale: int, duration: int) -> bytes:
    payload = b"".join([
        b"\x00\x00\x00\x00",              # version + flags
        struct.pack(">II", 0, 0),          # creation / modification
        struct.pack(">II", timescale, duration),
        struct.pack(">I", 0x00010000),     # rate
        struct.pack(">H", 0x0100),         # volume
        b"\x00" * 2 + b"\x00" * 8,         # reserved
        b"\x00" * 36,                      # matrix
        b"\x00" * 24,                      # pre_defined
        struct.pack(">I", 3),              # next_track_ID
    ])
    return _box(b"mvhd", payload)


def _tkhd(track_id: int, width: int, height: int) -> bytes:
    payload = b"".join([
        b"\x00\x00\x00\x00",
        struct.pack(">II", 0, 0),          # creation / modification
        struct.pack(">I", track_id),
        b"\x00" * 4,                       # reserved
        struct.pack(">I", 0),              # duration
        b"\x00" * 8,                       # reserved
        struct.pack(">H", 0),              # layer
        struct.pack(">H", 0),              # alternate_group
        struct.pack(">H", 0),              # volume
        b"\x00" * 2,                       # reserved
        b"\x00" * 36,                      # matrix
        struct.pack(">II", width << 16, height << 16),
    ])
    return _box(b"tkhd", payload)


def _hdlr(kind: bytes) -> bytes:
    payload = b"".join([
        b"\x00\x00\x00\x00",
        b"\x00\x00\x00\x00",
        kind,
        b"\x00" * 12,
        kind + b"\x00",
    ])
    return _box(b"hdlr", payload)


def _video_entry(fmt: bytes, width: int, height: int) -> bytes:
    entry = b"".join([
        b"\x00" * 6,                       # reserved
        struct.pack(">H", 1),              # data_reference_index
        struct.pack(">H", 0),              # pre_defined
        struct.pack(">H", 0),              # reserved
        b"\x00" * 12,                      # pre_defined[3]
        struct.pack(">HH", width, height),
        struct.pack(">II", 0x00480000, 0x00480000),
        b"\x00" * 4,                       # reserved
        struct.pack(">H", 1),              # frame_count
        b"\x00" * 32,                      # compressorname
        struct.pack(">H", 0x0018),         # depth
        struct.pack(">h", -1),             # pre_defined
    ])
    return struct.pack(">I", len(entry) + 8) + fmt + entry


def _audio_entry(fmt: bytes) -> bytes:
    entry = b"\x00" * 6 + struct.pack(">H", 1) + b"\x00" * 8
    return struct.pack(">I", len(entry) + 8) + fmt + entry


def _stsd(entry: bytes) -> bytes:
    return _box(b"stsd", b"\x00\x00\x00\x00" + struct.pack(">I", 1) + entry)


def _trak(track_id: int, handler: bytes, stsd: bytes, width: int, height: int) -> bytes:
    stbl = _box(b"stbl", stsd)
    minf = _box(b"minf", stbl)
    mdia = _box(b"mdia", _hdlr(handler) + minf)
    return _box(b"trak", _tkhd(track_id, width, height) + mdia)


def make_mp4(width: int = 1920, height: int = 1080, seconds: float = 30.0,
             video_fmt: bytes = b"avc1", with_audio: bool = True) -> bytes:
    """造一个结构合法的最小 MP4（只有 moov，没有 mdat）。"""
    timescale = 1000
    duration = int(seconds * timescale)
    ftyp = _box(b"ftyp", b"isom" + struct.pack(">I", 0x200) + b"isom" + b"mp41")
    traks = [_trak(1, b"vide", _stsd(_video_entry(video_fmt, width, height)), width, height)]
    if with_audio:
        traks.append(_trak(2, b"soun", _stsd(_audio_entry(b"mp4a")), 0, 0))
    moov = _box(b"moov", _mvhd(timescale, duration) + b"".join(traks))
    return ftyp + moov


def _write(tmp_path: Path, data: bytes, name: str = "sample.mp4") -> Path:
    path = tmp_path / name
    path.write_bytes(data)
    return path


def _status(items) -> dict:
    return {i["name"]: i["ok"] for i in items}


def test_compliant_sample_passes_all(tmp_path):
    path = _write(tmp_path, make_mp4(1920, 1080, 30.0))
    items, info = check_video.check_file(path, 300.0, 1920, 1080)
    status = _status(items)
    assert status["文件可解析"] is True
    assert status["格式为 MP4"] is True
    assert status["视频编码为 H.264"] is True
    assert status["分辨率为 1920×1080"] is True
    assert status["时长不超过 300 秒"] is True
    assert info["seconds"] == pytest.approx(30.0, abs=0.01)


def test_wrong_resolution_fails(tmp_path):
    path = _write(tmp_path, make_mp4(960, 576, 30.0))
    items, _ = check_video.check_file(path, 300.0, 1920, 1080)
    assert _status(items)["分辨率为 1920×1080"] is False


def test_too_long_fails(tmp_path):
    path = _write(tmp_path, make_mp4(1920, 1080, 2545.83))
    items, _ = check_video.check_file(path, 300.0, 1920, 1080)
    assert _status(items)["时长不超过 300 秒"] is False


def test_non_h264_codec_fails(tmp_path):
    path = _write(tmp_path, make_mp4(1920, 1080, 30.0, video_fmt=b"hvc1"))
    items, _ = check_video.check_file(path, 300.0, 1920, 1080)
    assert _status(items)["视频编码为 H.264"] is False


def test_not_mp4_fails(tmp_path):
    path = _write(tmp_path, b"this is not an mp4 file at all, just text")
    items, _ = check_video.check_file(path, 300.0, 1920, 1080)
    assert _status(items)["文件可解析"] is False


def test_missing_file_fails(tmp_path):
    items, _ = check_video.check_file(tmp_path / "nope.mp4", 300.0, 1920, 1080)
    assert _status(items)["文件存在"] is False


def test_cli_exit_code_1_on_failure(tmp_path):
    path = _write(tmp_path, make_mp4(960, 576, 30.0))
    assert check_video.main([str(path)]) == 1


def test_cli_exit_code_0_on_success(tmp_path):
    path = _write(tmp_path, make_mp4(1920, 1080, 30.0))
    assert check_video.main([str(path)]) == 0
