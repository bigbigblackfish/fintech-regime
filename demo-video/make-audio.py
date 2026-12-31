# 生成纯旁白完整音轨（不掺背景音乐，避免干扰讲解）。
# 用项目 .venv-test 的 numpy。输出 frames/vo-track.wav 与 frames/final-audio.m4a。
import json
import os
import subprocess
import numpy as np
import wave

ROOT = os.path.dirname(os.path.abspath(__file__))
FRAMES = os.path.join(ROOT, 'frames')
FF = r'C:\Users\MR\AppData\Local\com.minimax.hub\current\resources\ffmpeg\ffmpeg.exe'
SR = 44100

timing = json.load(open(os.path.join(ROOT, 'timing.json'), encoding='utf-8'))
total = sum(t['shot_dur'] for t in timing)
n = int(total * SR)


def read_mp3_mono(path):
    """用 ffmpeg 解码 mp3 为 44.1k 单声道 float 数组。"""
    r = subprocess.run(
        [FF, '-hide_banner', '-loglevel', 'error', '-i', path, '-f', 'f32le', '-ac', '1', '-ar', str(SR), '-'],
        capture_output=True,
    )
    return np.frombuffer(r.stdout, dtype=np.float32).copy()


# 旁白时间轴：每段起点 = 之前镜头时长之和 + 0.35s 留白
vo_track = np.zeros(n, dtype=np.float32)
cursor_frames = 0
placements = []
for t in timing:
    vo = read_mp3_mono(os.path.join(ROOT, t['audio']))
    start = cursor_frames + int(0.35 * SR)
    end = min(start + len(vo), n)
    if start < n:
        vo_track[start:end] += vo[: end - start]
        placements.append((t['id'], round(start / SR, 2), round(end / SR, 2)))
    cursor_frames += int(t['shot_dur'] * SR)


def write_wav(path, x):
    x = np.clip(x, -1, 1)
    pcm = (x * 32767).astype(np.int16)
    with wave.open(path, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


write_wav(os.path.join(FRAMES, 'vo-track.wav'), vo_track)
print(f'vo-track.wav: {len(vo_track)/SR:.1f}s, {len(placements)} 段')

# 纯旁白 AAC：轻微提升音量 + 峰值限制，不掺任何背景音乐
r = subprocess.run([
    FF, '-hide_banner', '-loglevel', 'error', '-y',
    '-i', os.path.join(FRAMES, 'vo-track.wav'),
    '-af', 'volume=1.15,alimiter=limit=0.95',
    '-c:a', 'aac', '-b:a', '192k',
    os.path.join(FRAMES, 'final-audio.m4a'),
], capture_output=True, text=True)
if r.returncode != 0:
    raise SystemExit(r.stderr)
print('final-audio.m4a: 纯旁白音轨生成完成（无背景音乐）')
