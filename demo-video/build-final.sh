#!/usr/bin/env bash
# 最终成片合成：按配音时长生成每个画面镜头，拼接后与混音音轨合并。
set -euo pipefail
cd "$(dirname "$0")"

FF="/c/Users/MR/AppData/Local/com.minimax.hub/current/resources/ffmpeg/ffmpeg.exe"
FONT_B='C\:/Windows/Fonts/msyhbd.ttc'
FONT_R='C\:/Windows/Fonts/msyh.ttc'
SEG_DIR="./frames/final-segments"
mkdir -p "$SEG_DIR" ./frames/subs

python_bin="/c/ShTech/量化/.venv-test/Scripts/python.exe"

# 从 NARRATION.json 生成字幕文件与编号
$python_bin - <<'PY'
import json, os
d=json.load(open('NARRATION.json',encoding='utf-8'))
os.makedirs('frames/subs',exist_ok=True)
for s in d['segments']:
    open(f"frames/subs/cap-{s['id']}.txt",'w',encoding='utf-8').write(s['subtitle'])
print('subtitles written')
PY

# 生成单个镜头：$1=id $2=图片路径 $3=时长 $4=编号 $5=字幕key $6=是否动效(1/0)
make_segment() {
  local id="$1" img="$2" dur="$3" no="$4" cap="$5" anim="$6"
  local zoom="zoompan=z='min(zoom+0.0005,1.06)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s=1920x1080:fps=25"
  if [ "$anim" = "0" ]; then zoom="scale=1920:1080"; fi
  local fadeout=$(awk "BEGIN{printf \"%.2f\", $dur-0.5}")
  # 片头不淡入，保证第 0 帧就是封面，播放器不会取到黑帧。
  local fade="fade=t=in:st=0:d=0.4,fade=t=out:st=${fadeout}:d=0.45"
  if [ "$id" = "00" ]; then fade="fade=t=out:st=${fadeout}:d=0.45"; fi
  "$FF" -hide_banner -loglevel error -loop 1 -framerate 25 -i "$img" -t "$dur" \
    -vf "${zoom},drawbox=x=0:y=930:w=1920:h=150:color=black@0.78:t=fill,drawbox=x=0:y=0:w=1920:h=6:color=0x1E4E79:t=fill,drawtext=fontfile='${FONT_B}':textfile='./frames/subs/cap-${cap}.txt':fontsize=42:fontcolor=white:x=72:y=972,drawtext=fontfile='${FONT_R}':textfile='./frames/subs/no.txt':fontsize=24:fontcolor=0x9FC4EA:x=1700:y=48,${fade}" \
    -c:v libx264 -preset veryfast -crf 20 -pix_fmt yuv420p -an -y "$SEG_DIR/${id}.mp4"
}

# 读取 timing.json 生成拼接清单，逐段生成
$python_bin - <<'PY' > ./frames/final-plan.tsv
import json
t=json.load(open('timing.json',encoding='utf-8'))
for x in t:
    v=x['visual']
    if v.startswith('shot:'):
        img=f"frames/shots/{v.split(':',1)[1]}.png"; anim=1
    elif v=='arch:framework':
        img='frames/arch-framework.png'; anim=0
    elif v=='arch:topology':
        img='frames/arch-topology.png'; anim=0
    elif v=='card:intro':
        img='frames/card-intro.png'; anim=0
    elif v=='card:outro':
        img='frames/card-outro.png'; anim=0
    else:
        raise SystemExit(f'unknown visual {v}')
    print(x['id'], img, x['shot_dur'], x['id'], x['id'], anim, sep='\t')
PY

# 片头片尾卡：文字走 textfile，且不在导出静帧时做淡入（淡入的第 0 帧是黑的）。
$python_bin - <<'PY'
from pathlib import Path
Path('frames/subs').mkdir(parents=True, exist_ok=True)
Path('frames/subs/card-title.txt').write_text('金融市场状态识别与智能投研平台', encoding='utf-8')
Path('frames/subs/card-kicker.txt').write_text('上海科技大学第一届金融科技竞赛', encoding='utf-8')
Path('frames/subs/card-outro.txt').write_text('从数据到模型，从状态到决策', encoding='utf-8')
print('card texts written')
PY
"$FF" -hide_banner -loglevel error -f lavfi -i "color=c=0x0B1A2E:s=1920x1080:r=25:d=1" \
  -vf "drawbox=x=0:y=0:w=1920:h=8:color=0x2E6DB4:t=fill,drawbox=x=0:y=1072:w=1920:h=8:color=0x2E6DB4:t=fill,drawbox=x=760:y=400:w=400:h=4:color=0x4A90D9:t=fill,drawtext=fontfile='${FONT_R}':textfile='./frames/subs/card-kicker.txt':fontsize=32:fontcolor=0xC8D8EA:x='(w-text_w)/2':y=430,drawtext=fontfile='${FONT_B}':textfile='./frames/subs/card-title.txt':fontsize=58:fontcolor=white:x='(w-text_w)/2':y=500" \
  -frames:v 1 -y frames/card-intro.png
"$FF" -hide_banner -loglevel error -f lavfi -i "color=c=0x0B1A2E:s=1920x1080:r=25:d=1" \
  -vf "drawbox=x=0:y=0:w=1920:h=8:color=0x2E6DB4:t=fill,drawbox=x=0:y=1072:w=1920:h=8:color=0x2E6DB4:t=fill,drawbox=x=760:y=400:w=400:h=4:color=0x4A90D9:t=fill,drawtext=fontfile='${FONT_B}':textfile='./frames/subs/card-outro.txt':fontsize=58:fontcolor=white:x='(w-text_w)/2':y=470" \
  -frames:v 1 -y frames/card-outro.png

echo "生成镜头片段..."
while IFS=$'\t' read -r id img dur no cap anim; do
  printf '00' > ./frames/subs/no.txt
  if [ "$id" != "00" ] && [ "$id" != "17" ]; then
    printf '%s / 16' "$((10#$id))" > ./frames/subs/no.txt
  else
    printf '' > ./frames/subs/no.txt
  fi
  make_segment "$id" "$img" "$dur" "$no" "$cap" "$anim"
  echo "  ${id}: ${dur}s"
done < ./frames/final-plan.tsv

echo "拼接画面..."
: > ./frames/final-concat.txt
while IFS=$'\t' read -r id img dur no cap anim; do
  echo "file 'final-segments/${id}.mp4'" >> ./frames/final-concat.txt
done < ./frames/final-plan.tsv
"$FF" -hide_banner -loglevel error -f concat -safe 0 -i ./frames/final-concat.txt \
  -c:v libx264 -preset medium -crf 20 -pix_fmt yuv420p -an -y ./frames/video-only.mp4

echo "合并音视频..."
"$FF" -hide_banner -loglevel error -i ./frames/video-only.mp4 -i ./frames/final-audio.m4a \
  -c:v copy -c:a aac -b:a 192k -map 0:v:0 -map 1:a:0 -shortest -movflags +faststart \
  -y ./regime-demo-pro.mp4

echo "最终成片完成: ./regime-demo-pro.mp4"
