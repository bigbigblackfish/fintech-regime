#!/usr/bin/env bash
# 用 FFmpeg 把 Playwright 采集的真实页面截图合成为 1080p 演示视频。
# 动效：zoompan 缓慢推近 + 首尾淡入淡出；字幕：深蓝半透明底条 + 微软雅黑（全部走 textfile）。
set -euo pipefail
cd "$(dirname "$0")"

FF="/c/Users/MR/AppData/Local/com.minimax.hub/current/resources/ffmpeg/ffmpeg.exe"
FONT_B='C\:/Windows/Fonts/msyhbd.ttc'
FONT_R='C\:/Windows/Fonts/msyh.ttc'
SEG_DIR="./frames/segments"
mkdir -p "$SEG_DIR" ./frames/subs

# 统一用文本文件写字幕，避免 shell 转义与 text/textfile 冲突
sub() { printf '%s' "$2" > "./frames/subs/$1.txt"; }
sub title01 '状态看板'
sub line01  'HMM 状态识别 · 方向判断 · 权益 0.2 / 防御 0.8'
sub title02 '一屏看板'
sub line02  '关键指标一屏聚合 · 五资产状态速览'
sub title03 '投资看板'
sub line03  '宏观 / 汇率 / 债券 / 商品 / 股票 库内读数'
sub title04 '投资看板升级板'
sub line04  '五板块下钻 · 图形 + 读数 + 判断依据'
sub title05 '状态热力图'
sub line05  '历史状态分布 · 市场状态热力图'
sub title06 '新闻资讯'
sub line06  '舆情数据接入 · 新闻与资讯展示'
sub title07 '数据浏览器'
sub line07  '明细可查 · 数据集与字段血缘'
sub title08 '国元数据'
sub line08  '跨资产状态 · 期限利差与相关结构'
sub title09 '模型库'
sub line09  'HMM / PCA / 变点 / 异常检测'
sub title10 '交叉研究'
sub line10  '跨资产联动分析'
sub title11 '研究空间'
sub line11  '宏观 / 商品 / 股票 · 分层状态与特征'
sub title12 '数据接入'
sub line12  '水位 / 调度 / 作业队列 · 接入可观测'
sub title13 '运行日志'
sub line13  '全栈可观测性 · 失败请求与异常留痕'
sub intro   '上海科技大学第一届金融科技竞赛 · 多源接入 / 特征工程 / 状态识别 / 投研服务'
sub outro   'REST · GraphQL · WebSocket  /  Docker 一键启动  /  面向投资分析与研究'

# 生成图片镜头片段：$1=slug $2=秒 $3=文件名 $4=编号 $5=标题key $6=副标题key
make_shot() {
  local slug="$1" dur="$2" out="$3" no="$4" tk="$5" lk="$6"
  "$FF" -hide_banner -loglevel error -loop 1 -framerate 25 -i "./frames/shots/${slug}.png" -t "$dur" \
    -vf "zoompan=z='min(zoom+0.00055,1.075)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s=1920x1080:fps=25,drawbox=x=0:y=930:w=1920:h=150:color=black@0.72:t=fill,drawbox=x=0:y=0:w=1920:h=6:color=0x1E4E79:t=fill,drawtext=fontfile='${FONT_B}':textfile='./frames/subs/${tk}.txt':fontsize=48:fontcolor=white:x=72:y=952,drawtext=fontfile='${FONT_R}':textfile='./frames/subs/${lk}.txt':fontsize=26:fontcolor=0xCFD8E3:x=74:y=1016,drawtext=fontfile='${FONT_R}':textfile='./frames/subs/no.txt':fontsize=24:fontcolor=0x9FC4EA:x=1700:y=48,fade=t=in:st=0:d=0.45,fade=t=out:st=$(awk "BEGIN{print $dur-0.45}"):d=0.45" \
    -c:v libx264 -preset veryfast -crf 20 -pix_fmt yuv420p -an -y "$SEG_DIR/${out}.mp4"
  echo "  ${out}: ${slug} (${dur}s)"
}

# 生成片头/片尾卡
make_card() {
  local out="$1" tk="$2" lk="$3" dur="$4" bg="$5"
  "$FF" -hide_banner -loglevel error -f lavfi -i "color=c=${bg}:s=1920x1080:r=25:d=${dur}" \
    -vf "drawbox=x=0:y=0:w=1920:h=8:color=0x2E6DB4:t=fill,drawbox=x=0:y=1072:w=1920:h=8:color=0x2E6DB4:t=fill,drawbox=x=760:y=430:w=400:h=4:color=0x4A90D9:t=fill,drawtext=fontfile='${FONT_B}':textfile='./frames/subs/${tk}.txt':fontsize=68:fontcolor=white:x='(w-text_w)/2':y=475,drawtext=fontfile='${FONT_R}':textfile='./frames/subs/${lk}.txt':fontsize=30:fontcolor=0xC8D8EA:x='(w-text_w)/2':y=590,fade=t=in:st=0:d=0.8,fade=t=out:st=$(awk "BEGIN{print $dur-1}"):d=1" \
    -c:v libx264 -preset veryfast -crf 20 -pix_fmt yuv420p -an -y "$out"
  echo "  $(basename "$out") card (${dur}s)"
}

echo "生成片头..."
sub title00 '金融市场状态识别与智能投研平台'
make_card "$SEG_DIR/00.mp4" title00 intro 6 '0x0B1A2E'

echo "生成页面镜头..."
sub no '01 / 16'; make_shot 01-dashboard         17 01 01 title01 line01
sub no '02 / 16'; make_shot 02-lite-board        15 02 02 title02 line02
sub no '03 / 16'; make_shot 03-invest-board      17 03 03 title03 line03
sub no '04 / 16'; make_shot 10-invest-board-plus 15 04 04 title04 line04
sub no '05 / 16'; make_shot 04-heatmap           14 05 05 title05 line05
sub no '06 / 16'; make_shot 05-news              12 06 06 title06 line06
sub no '07 / 16'; make_shot 06-browser           12 07 07 title07 line07
sub no '08 / 16'; make_shot 07-gyzq-board        15 08 08 title08 line08
sub no '09 / 16'; make_shot 08-model-library     15 09 09 title09 line09
sub no '10 / 16'; make_shot 09-cross-research    12 10 10 title10 line10
sub no '11 / 16'; make_shot 13-research-macro     7 11 11 title11 line11
sub no '12 / 16'; make_shot 16-research-commodity 7 12 11 title11 line11
sub no '13 / 16'; make_shot 17-research-equity    7 13 11 title11 line11
sub no '14 / 16'; make_shot 11-ingest            15 14 12 title12 line12
sub no '15 / 16'; make_shot 12-run-logs          12 15 13 title13 line13

echo "生成片尾..."
sub title14 '数据 · 特征 · 状态 · 服务'
make_card "$SEG_DIR/16.mp4" title14 outro 7 '0x0B1A2E'

echo "拼接全部片段..."
: > ./frames/concat.txt
for f in 00 01 02 03 04 05 06 07 08 09 10 11 12 13 14 15 16; do
  echo "file 'segments/${f}.mp4'" >> ./frames/concat.txt
done
"$FF" -hide_banner -loglevel error -f concat -safe 0 -i ./frames/concat.txt \
  -c:v libx264 -preset medium -crf 20 -pix_fmt yuv420p -movflags +faststart -an -y ./regime-demo.mp4

echo "成片生成完成"
