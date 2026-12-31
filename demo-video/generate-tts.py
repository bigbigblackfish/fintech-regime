# 用 edge-tts 逐段生成旁白，并测量每段实际时长，输出 timing.json 供画面对齐。
import asyncio
import json
import subprocess
import os

ROOT = os.path.dirname(os.path.abspath(__file__))
AUDIO = os.path.join(ROOT, 'frames', 'audio')
os.makedirs(AUDIO, exist_ok=True)
FF = r'C:\Users\MR\AppData\Local\com.minimax.hub\current\resources\ffmpeg\ffmpeg.exe'

d = json.load(open(os.path.join(ROOT, 'NARRATION.json'), encoding='utf-8'))
voice = d['voice']
rate = d.get('rate', '-4%')


async def synth_all():
    import edge_tts
    for seg in d['segments']:
        out = os.path.join(AUDIO, f"vo-{seg['id']}.mp3")
        communicate = edge_tts.Communicate(seg['text'], voice, rate=rate)
        await communicate.save(out)
        print(f"TTS {seg['id']}: {os.path.getsize(out)} bytes")


asyncio.run(synth_all())


def duration(path):
    r = subprocess.run([FF, '-hide_banner', '-i', path], capture_output=True, text=True)
    for line in r.stderr.splitlines():
        if 'Duration:' in line:
            t = line.split('Duration:')[1].split(',')[0].strip()
            h, m, s = t.split(':')
            return round(int(h) * 3600 + int(m) * 60 + float(s), 2)
    return 0.0


timing = []
for seg in d['segments']:
    mp3 = os.path.join(AUDIO, f"vo-{seg['id']}.mp3")
    dur = duration(mp3)
    # 镜头时长 = 配音时长 + 起止留白（段首 0.35s，段尾 0.55s）
    shot_dur = round(dur + 0.9, 2)
    timing.append({
        'id': seg['id'],
        'visual': seg['visual'],
        'subtitle': seg['subtitle'],
        'text': seg['text'],
        'audio': f"frames/audio/vo-{seg['id']}.mp3",
        'vo_dur': dur,
        'shot_dur': shot_dur,
    })
    print(f"TIMING {seg['id']}: vo={dur}s shot={shot_dur}s")

total_vo = sum(t['vo_dur'] for t in timing)
total_shot = sum(t['shot_dur'] for t in timing)
print(f'TOTAL vo={total_vo:.1f}s shot={total_shot:.1f}s = {total_shot/60:.2f}min')
json.dump(timing, open(os.path.join(ROOT, 'timing.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
