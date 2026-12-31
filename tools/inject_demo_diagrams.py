#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
把 deploy/demo-diagrams/*.svg 注入 docs/demo/index.html 的占位符里。

为什么要脚本：两张图合计约 134KB 内联进 HTML，手工粘贴无法复现、也无法回滚。
脚本是幂等的——每次都从「剥离了旧注入内容」的基线重新注入。

用法： python3 tools/inject_demo_diagrams.py
"""
from __future__ import annotations

import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
PAGE = ROOT / "docs" / "demo" / "index.html"
DIAGRAMS = ROOT / "deploy" / "demo-diagrams"

# 占位符 → SVG 源文件
SLOTS = {
    "framework": ("framework.svg", "应用框架图：数据源经 Kafka、Flink 落到 ClickHouse 存储层，"
                                "再经 4 个 FastAPI 服务到 Web 层，旁侧为时点正确性约束"),
    "topology": ("topology.svg", "Docker 拓扑图：宿主机 Docker Desktop VM 内 12 个容器、"
                               "regime-net bridge 网络、6 个命名卷与发布到宿主机的端口"),
}

BEGIN = '<!-- DIAGRAM:BEGIN {key} -->'
END = '<!-- DIAGRAM:END {key} -->'
CSS_MARK = "/* ---------- 注入的架构图 ---------- */"

CSS = """
/* ---------- 注入的架构图 ---------- */
.diagram{margin:18px 0 24px;padding:14px;background:var(--panel);border:1px solid var(--line);border-radius:12px}
.diagram svg{display:block;width:100%;height:auto}
.diagram .d-cap{margin:10px 2px 2px;font-size:.82rem;line-height:1.65;color:var(--fg3)}
.diagram .d-cap b{color:var(--fg2)}
.diagram-scroll{overflow-x:auto;-webkit-overflow-scrolling:touch;padding-bottom:4px}
.diagram-scroll svg{min-width:680px}

/* mermaid 的 init 主题变量对 cluster 背景不生效（内部 <style> 里仍写着
   浅色 hsl(220,100%,98%) 和近黑文字 rgb(8.5,5.75,0)）。这两条用 !important
   覆盖，因为 SVG 内部规则带 id 选择器，特异性高于这里。 */
.diagram svg .cluster rect{fill:#0e1728 !important;stroke:#33486a !important}
.diagram svg .cluster-label text,
.diagram svg .cluster-label tspan,
.diagram svg .cluster text{fill:#e8eef8 !important;color:#e8eef8 !important}
.diagram svg .cluster-label .background{fill:#0e1728 !important;stroke:none !important}

@media print{.diagram{break-inside:avoid;border:1px solid #c3ccdb}
.diagram-scroll{overflow:visible}.diagram-scroll svg{min-width:0}}
"""


def strip_previous(html: str) -> str:
    """去掉上一次注入的内容，回到干净基线（占位符之间保留换行）。"""
    for key, _ in SLOTS.items():
        pat = re.compile(
            re.escape(BEGIN.format(key=key)) + r".*?" + re.escape(END.format(key=key)),
            re.S)
        html = pat.sub(BEGIN.format(key=key) + "\n" + END.format(key=key), html)
    return html


def prepare_svg(svg: str, key: str, label: str) -> str:
    """重写根 <svg> 开标签，做成可响应缩放的行内 SVG，并让内部 id 唯一。

    注意：不能用 `re.sub(r'<svg[^>]*>', '<svg', ...)` 这种写法——那会把
    viewBox / xmlns 一起吃掉，产出会退化成 `<svg<style>`，图就没法缩放了。
    """
    m = re.search(r"<svg\b([^>]*)>", svg)
    if not m:
        raise ValueError("SVG 里找不到根 <svg> 开标签")
    attrs = m.group(1)

    vb = re.search(r'viewBox="([^"]*)"', attrs)
    if not vb:
        raise ValueError("SVG 根标签缺少 viewBox，无法响应式缩放")
    ns = re.search(r'xmlns="([^"]*)"', attrs)
    sid = re.search(r'id="([^"]*)"', attrs)
    if not sid:
        raise ValueError("SVG 根标签缺少 id，mermaid 内部 CSS 全是 #<id> 选择器，会全部失配")

    # mermaid 两张图都用 my-svg 作为 id 前缀，行内同页会撞
    svg = svg.replace("my-svg", f"dia-{key}")

    # 必须保留 id：SVG 内嵌的 <style> 里所有规则都是 `#<id> xxx` 形式，
    # 根标签丢了 id 就会一条都不生效（子图底色、标题文字会全部退化成浏览器默认色）。
    new_open = (
        '<svg id="{sid}" xmlns="{ns}" viewBox="{vb}" role="img" aria-label="{label}"'
        ' style="width:100%;height:auto;display:block">'
    ).format(sid=f"dia-{key}",
             ns=ns.group(1) if ns else "http://www.w3.org/2000/svg",
             vb=vb.group(1), label=label)
    return svg[:m.start()] + new_open + svg[m.end():]


def main() -> int:
    if not PAGE.exists():
        return int(bool(print(f"找不到 {PAGE}"))) or 1
    html = PAGE.read_text(encoding="utf-8")
    html = strip_previous(html)

    for key, (fname, label) in SLOTS.items():
        src = DIAGRAMS / fname
        if not src.exists():
            print(f"❌ 缺少 {src}，请先跑 mmdc 渲染", file=sys.stderr)
            return 1
        try:
            svg = prepare_svg(src.read_text(encoding="utf-8"), key, label)
        except ValueError as e:
            print(f"❌ {fname} 处理失败：{e}", file=sys.stderr)
            return 1
        block = BEGIN.format(key=key) + "\n" + svg.strip() + "\n" + END.format(key=key)

        # 整段替换 BEGIN…END，而不是只替换 BEGIN——否则原占位符的 END 会残留，
        # 每跑一次内容就多一份，脚本不再幂等。
        pat = re.compile(re.escape(BEGIN.format(key=key)) + r".*?" + re.escape(END.format(key=key)), re.S)
        html, n = pat.subn(lambda _m, b=block: b, html, count=1)
        if n != 1:
            print(f"❌ 演示页里找不到（或有多个）占位符 {key}", file=sys.stderr)
            return 1
        print(f"  ✅ {key:10s} ← {fname}  {len(svg)/1024:.0f} KB")

    # 样式块：存在就整段替换（否则改了 CSS 重跑也不会生效），不存在才追加
    if CSS_MARK in html:
        html = re.sub(re.escape(CSS_MARK) + r".*?\n</style>",
                      CSS_MARK + CSS[len(CSS_MARK):].rstrip() + "\n</style>",
                      html, count=1, flags=re.S)
        print("  ✅ 已更新 diagram 样式")
    else:
        html = html.replace("</style>", CSS + "</style>", 1)
        print("  ✅ 已追加 diagram 样式")

    PAGE.write_text(html, encoding="utf-8")
    print(f"\n✅ {PAGE.relative_to(ROOT)}  {PAGE.stat().st_size/1024:.0f} KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
