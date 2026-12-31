#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
把 docs/04-术语词典.md 转成手机优先的静态站点。

产物（docs/glossary-site/）：
  index.html          单页，49 条词条 + 8 组辨析 + 关联索引 + 速查表
  assets/style.css    全部样式（深色为主，跟随系统切浅色）
  assets/app.js       搜索 / 抽屉导航 / 折叠 / 字号 / 主题
  assets/diagram.svg  预渲染的 Mermaid 总关系图（不依赖运行时 JS）

用法： python3 tools/build_glossary_site.py
"""
from __future__ import annotations

import html
import json
import pathlib
import re
import shutil
import sys
import urllib.parse

try:
    from markdown_it import MarkdownIt
except ImportError:  # pragma: no cover
    sys.exit("需要 markdown-it-py：python3 -m pip install markdown-it-py")

ROOT = pathlib.Path(__file__).resolve().parent.parent
SRC = ROOT / "docs" / "04-术语词典.md"
OUT = ROOT / "docs" / "glossary-site"
ASSETS = OUT / "assets"
SVG_SRC = pathlib.Path("/tmp/mmd-render/diagram.svg")

MD = MarkdownIt("default", {"html": True, "linkify": False, "typographer": False})

# ---------------------------------------------------------------- 标题正则
RE_H1 = re.compile(r"^#\s+(.+?)\s*$")
RE_H2 = re.compile(r"^##\s+(.+?)\s*$")
RE_TERM = re.compile(r"^###\s+([A-G])(\d+)[.．]\s*(.+?)\s*$")
RE_DIFF = re.compile(r"^###\s*辨析\s*(\d+)\s*[：:]\s*(.+?)\s*$")
RE_SUB = re.compile(r"^###\s+(.+?)\s*$")
RE_FENCE = re.compile(r"^[ \t]*```[ \t]*([A-Za-z0-9_+-]*)[ \t]*$", re.M)
RE_PART = re.compile(r"^\*\*【([^*】]+)】\*\*", re.M)
RE_LANG_LABEL = {
    "": "text", "python": "py", "sql": "sql", "bash": "sh",
    "yaml": "yaml", "json": "json", "graphql": "gql", "mermaid": "mermaid",
}

CAT_META = {
    "A": ("A", "金融基础类", "系统的原料", "blue"),
    "B": ("B", "金融分析方法类", "从原料到结论的加工方式", "green"),
    "C": ("C", "时点正确性类", "★ 本项目的核心创新点", "gold"),
    "D": ("D", "数据工程类", "让数据流得起来的管道", "cyan"),
    "E": ("E", "数据治理与安全类", "让数据可信、可查、可控", "violet"),
    "F": ("F", "后端与前端工程类", "把逻辑变成能用的服务", "teal"),
    "G": ("G", "模型可信与工程纪律类", "让结论敢被相信", "rose"),
}
# 速查表里 ★ 优先，排序用
STAR_CATS = {"C"}


def gh_slug(text: str) -> str:
    """近似 GitHub 的标题锚点规则，保证文档内部原有的 #链接 仍然可用。"""
    s = text.strip().lower()
    s = re.sub(r"[^\w\s一-鿿-]", "", s)
    return re.sub(r"\s+", "-", s).strip("-")


def strip_md(s: str) -> str:
    s = re.sub(r"```.*?```", " ", s, flags=re.S)
    s = re.sub(r"`([^`]*)`", r"\1", s)
    s = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"\*\*(.+?)\*\*", r"\1", s)
    s = re.sub(r"[*_>#]+", "", s)
    return re.sub(r"\s+", " ", s).strip()


# ---------------------------------------------------------------- 块渲染
def render_blocks(text: str) -> str:
    """把一段 markdown 渲染成 HTML。

    代码块按 finditer 的先后顺序两两配对（开/闭交替），不用 find 找闭合标记——
    否则一旦出现缩进围栏，配对会整体错位，把后面的正文误当成代码。
    """
    if not text.strip():
        return ""
    marks = list(RE_FENCE.finditer(text))
    if len(marks) % 2:                       # 围栏数为奇数 = 源文档本身不闭合，退回全交给 markdown-it
        print("⚠️  代码围栏数为奇数，该段交由 markdown-it 处理", file=sys.stderr)
        marks = []

    out, pos = [], 0
    for k in range(0, len(marks), 2):
        op, cl = marks[k], marks[k + 1]
        out.append(MD.render(text[pos:op.start()]))
        code = text[op.end():cl.start()]
        lang = op.group(1).lower()
        if lang == "mermaid":
            out.append('<div class="mermaid-slot" data-mermaid="1">'
                       '<p class="mmd-fallback">总关系图已预渲染为 SVG，见下方。</p></div>')
        else:
            label = RE_LANG_LABEL.get(lang, lang or "text")
            out.append(
                f'<div class="code"><div class="code-bar"><span class="code-lang">{label}</span>'
                f'<button class="code-copy" type="button">复制</button></div>'
                f'<pre><code>{html.escape(code.strip(chr(10)))}</code></pre></div>'
            )
        pos = cl.end()
    out.append(MD.render(text[pos:]))
    return fix_emphasis("\n".join(out))


def split_parts(body: str):
    """把词条正文按 **【大白话】** 这类标记切成 4 段。"""
    marks = list(RE_PART.finditer(body))
    if not marks:
        return None
    parts = []
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(body)
        parts.append((m.group(1).strip(), body[m.end():end].strip("\n")))
    return parts


# ---------------------------------------------------------------- 解析
class Block:
    __slots__ = ("kind", "title", "cat", "num", "body", "sid", "preview", "search")

    def __init__(self, kind, title, body, cat="", num="", sid=""):
        self.kind, self.title, self.body = kind, title, body
        self.cat, self.num, self.sid = cat, num, sid
        self.preview = ""
        self.search = ""          # 在 flush() 里算，那时 body 才是字符串

    def finalize(self):
        self.search = strip_md(f"{self.title} {self.body}")[:900]


def parse(md_text: str):
    lines = md_text.splitlines()
    blocks, cur = [], None
    section_titles: list[tuple[str, str]] = []  # (title, slug) 用于重写内部链接
    used: dict[str, int] = {}

    def new(kind, title, cat="", num=""):
        nonlocal cur
        base = gh_slug(title)
        used[base] = used.get(base, 0) + 1
        sid = base if used[base] == 1 else f"{base}-{used[base]}"
        cur = Block(kind, title, [], cat, num, sid)
        blocks.append(cur)
        if kind in ("section", "term", "diff", "sub"):
            section_titles.append((title, sid))
        return cur

    def flush():
        nonlocal cur
        if cur is not None:
            cur.body = "\n".join(cur.body)
            cur.finalize()

    i, in_fence = 0, False
    while i < len(lines):
        ln = lines[i]
        if RE_FENCE.match(ln):
            in_fence = not in_fence
        if not in_fence:
            m1, m2, m3, m4 = RE_H1.match(ln), RE_H2.match(ln), RE_TERM.match(ln), RE_DIFF.match(ln)
            if m1:
                flush(); new("title", m1.group(1)); i += 1; continue
            if m2:
                flush(); new("section", m2.group(1)); i += 1; continue
            if m3:
                flush()
                new("term", f"{m3.group(1)}{m3.group(2)}. {m3.group(3)}", m3.group(1), m3.group(2))
                i += 1; continue
            if m4:
                flush(); new("diff", f"辨析 {m4.group(1)}：{m4.group(2)}", num=m4.group(1)); i += 1; continue
            if ln.startswith("### "):
                flush(); new("sub", RE_SUB.match(ln).group(1)); i += 1; continue
        (cur.body if cur else blocks.append(Block("lead", "", [])) or blocks[-1].body).append(ln)
        i += 1
    flush()
    return blocks, dict(section_titles)


RE_PRE = re.compile(r"<pre>.*?</pre>", re.S)
RE_STRAY_BOLD = re.compile(r"\*\*(?!\s)([^*\n]{1,80}?)(?<!\s)\*\*")


def fix_emphasis(rendered: str) -> str:
    """补 CommonMark 的定界符盲区。

    `**内容）**紧跟中文` 这类写法，`**` 因左/右翼定界规则两个条件都不满足，
    cmark（含 GitHub）会原样输出字面量 `**`。这里只处理 <pre> 之外的正文，
    把确实意图加粗的残留补成 <strong>，不改任何文字内容。
    """
    holes, keep = [], []

    def stash(m):
        holes.append(m.group(0))
        return f"\x00{len(holes) - 1}\x00"

    masked = RE_PRE.sub(stash, rendered)
    masked = RE_STRAY_BOLD.sub(r"<strong>\1</strong>", masked)
    return re.sub(r"\x00(\d+)\x00", lambda m: holes[int(m.group(1))], masked)


def rewrite_links(rendered: str, slug_map: dict[str, str]) -> str:
    """把文档里手写的 #锚点 换成本站生成的 id。"""
    def norm(s: str) -> str:
        return re.sub(r"[^0-9a-z一-鿿]", "", s.lower())

    by_text, by_norm = {}, {}
    for title, sid in slug_map.items():
        stripped = re.sub(r"^[A-G]\d+[.．]\s*", "",
                          re.sub(r"^辨析\s*\d+[：:]\s*", "", title))
        for k in (gh_slug(title), gh_slug(stripped)):
            by_text[k] = sid
            by_norm[norm(title)] = sid
            by_norm[norm(stripped)] = sid

    def sub(m):
        # markdown-it 会把非 ASCII 锚点做 percent-encoding，先解码再匹配
        target = urllib.parse.unquote(m.group(1))
        raw = target.lstrip("#").lstrip("§").strip()
        key = gh_slug(raw)
        for cand in (key, key.lstrip("0123456789.-"), key.split("-")[-1]):
            if cand in by_text:
                return f'href="#{by_text[cand]}"'
        n = norm(raw)
        if n in by_norm:                       # 容忍连字符/空格差异（源文档有一处锚点多写了连字符）
            return f'href="#{by_norm[n]}"'
        return m.group(0)

    return re.sub(r'href="(#[^"]+)"', sub, rendered)


# ---------------------------------------------------------------- 组装
def build_index(blocks):
    items = []
    for b in blocks:
        if b.kind in ("term", "diff", "sub", "section"):
            items.append({
                "id": b.sid, "kind": b.kind, "cat": b.cat,
                "title": b.title, "text": b.search,
            })
    return items


def main() -> int:
    if not SRC.exists():
        sys.exit(f"找不到源文件 {SRC}")
    md_text = SRC.read_text(encoding="utf-8")
    blocks, slug_map = parse(md_text)

    terms = [b for b in blocks if b.kind == "term"]
    diffs = [b for b in blocks if b.kind == "diff"]
    if len(terms) != 49:
        print(f"⚠️  词条数为 {len(terms)}，与预期的 49 不符", file=sys.stderr)
    if len(diffs) != 8:
        print(f"⚠️  辨析组数为 {len(diffs)}，与预期的 8 不符", file=sys.stderr)

    ASSETS.mkdir(parents=True, exist_ok=True)

    # ---- 预渲染的关系图
    svg_inline = ""
    if SVG_SRC.exists():
        # mermaid 输出的是 width="100%" + viewBox，直接当图片用时补上固有宽高更稳
        svg = SVG_SRC.read_text(encoding="utf-8")
        svg = re.sub(r'<svg([^>]*)>\s*<style',
                     lambda m: '<svg' + re.sub(r'\swidth="100%"', ' width="2400" height="1557"',
                                               m.group(1), count=1) + '><style', svg, count=1)
        (ASSETS / "diagram.svg").write_text(svg, encoding="utf-8")
        svg_inline = '<img src="assets/diagram.svg" alt="四大类术语关系总图" loading="lazy">'
    else:
        print("⚠️  未找到预渲染 SVG，关系图将显示为提示", file=sys.stderr)

    # ---- 导航
    nav = ['<a class="nav-sec" href="#top">开始阅读</a>']
    cur_sec = None
    for b in blocks:
        if b.kind == "section":
            cur_sec = b
            star = " ★" if any(b.title.startswith(c) for c in STAR_CATS) else ""
            nav.append(f'<a class="nav-sec" href="#{b.sid}">{b.title}{star}</a>')
        elif b.kind == "term" and cur_sec is not None:
            short = re.sub(r"^[A-G]\d+[.．]\s*", "", b.title)
            short = re.sub(r"[（(].*?[）)]", "", short).strip()
            nav.append(
                f'<a class="nav-term" href="#{b.sid}" data-cat="{b.cat}">'
                f'<b>{b.cat}{b.num}</b><span>{html.escape(short)}</span></a>')
        elif b.kind == "diff":
            short = b.title.split("：", 1)[-1]
            nav.append(f'<a class="nav-term nav-diff" href="#{b.sid}">'
                       f'<b>辨</b><span>{html.escape(short)}</span></a>')

    # ---- 正文（带 section 闭合）
    out, open_sec, cur_cat = [], False, None
    for b in blocks:
        if b.kind == "section":
            if open_sec:
                out.append("</section>")
            cur_cat = b.title[0] if b.title[:1] in CAT_META else None
            star = '<span class="sec-star">★</span>' if cur_cat in STAR_CATS else ""
            out.append(f'<section class="sec" id="{b.sid}"><h2 class="sec-h">{star}'
                       f'<span class="sec-txt">{html.escape(b.title)}</span>'
                       f'<a class="anchor" href="#{b.sid}" aria-label="链接到本节">#</a></h2>')
            open_sec = True
        elif open_sec and b.kind in ("title", "lead"):
            pass
        elif b.kind == "term":
            out.append(term_html(b, slug_map))
        elif b.kind == "diff":
            out.append(diff_html(b, slug_map))
        elif b.kind == "sub":
            out.append(f'<h3 class="sub-h" id="{b.sid}">{html.escape(b.title)}</h3>')
            out.append(rewrite_links(render_blocks(b.body), slug_map))
        elif b.kind in ("title", "lead"):
            out.append(title_or_lead(b, slug_map))
    if open_sec:
        out.append("</section>")

    # 把 mermaid 占位替换成真正的图
    body = "\n".join(out)
    body = body.replace(
        '<div class="mermaid-slot" data-mermaid="1"><p class="mmd-fallback">'
        '总关系图已预渲染为 SVG，见下方。</p></div>',
        f'<figure class="diagram">{svg_inline}'
        f'<figcaption>图 1　四大类术语的关系总图（预渲染自 Mermaid 源码，'
        f'不依赖运行时 JS；手机上可横向拖动查看）</figcaption></figure>'
        if svg_inline else
        '<div class="warnbox">未找到预渲染的关系图 SVG</div>')

    index = build_index(blocks)
    page = PAGE.format(
        nav="\n".join(nav),
        body=body,
        index=json.dumps(index, ensure_ascii=False, separators=(",", ":")),
        n_terms=len(terms), n_diff=len(diffs),
        n_blocks=len(blocks), n_chars=len(md_text),
    )
    (OUT / "index.html").write_text(page, encoding="utf-8")
    print(f"✅ index.html  {len(page)/1024:.0f} KB   词条 {len(terms)} / 辨析 {len(diffs)} / 块 {len(blocks)}")
    return 0


def title_or_lead(b, slug_map):
    if b.kind == "title":
        return (f'<header class="hero" id="{b.sid}">'
                f'<h1>{html.escape(b.title)}</h1>{rewrite_links(render_blocks(b.body), slug_map)}</header>')
    return rewrite_links(render_blocks(b.body), slug_map)


def inline_fmt(text: str) -> str:
    """标题里允许有 `反引号` 和 **加粗**，转成行内 HTML 而不是字面文本。"""
    out = html.escape(text)
    out = re.sub(r"`([^`]+)`", r"<code>\1</code>", out)
    out = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", out)
    return out


def term_html(b, slug_map):
    cat = b.cat
    _, _, _, color = CAT_META[cat]
    ps = split_parts(b.body)
    if ps:
        preview = strip_md(ps[0][1])[:90]
    else:
        # C9 这类「小结表」没有四段式，退回正文首句当预览，保证每张卡都有可扫读的一行
        preview = strip_md(b.body)[:90]
        segs = rewrite_links(render_blocks(b.body), slug_map)
    if ps:
        segs = "".join(
            f'<div class="seg"><span class="seg-k">{html.escape(k)}</span>'
            f'<div class="seg-v">{rewrite_links(render_blocks(v), slug_map)}</div></div>'
            for k, v in ps)
    prev = (f'<span class="tprev">{html.escape(preview)}…</span>') if preview else ""
    return (f'<details class="term c-{color}" id="{b.sid}" data-kind="term" data-cat="{cat}" '
            f'data-title="{html.escape(b.title, quote=True)}">'
            f'<summary><span class="badge">{cat}{b.num}</span>'
            f'<span class="tmeta"><span class="tname">{inline_fmt(b.title.split(". ", 1)[-1])}</span>'
            f'{prev}</span>'
            f'<span class="chev"></span></summary>'
            f'<div class="tbody">{segs}</div></details>')


def diff_html(b, slug_map):
    short = b.title.split("：", 1)[-1]
    return (f'<details class="term diff" id="{b.sid}" data-kind="diff" data-cat="X" open '
            f'data-title="{html.escape(b.title, quote=True)}">'
            f'<summary><span class="badge badge-diff">辨析 {b.num}</span>'
            f'<span class="tmeta"><span class="tname">{inline_fmt(short)}</span></span>'
            f'<span class="chev"></span></summary>'
            f'<div class="tbody">{rewrite_links(render_blocks(b.body), slug_map)}</div></details>')


PAGE = """<!DOCTYPE html>
<html lang="zh-CN"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#0a1120">
<meta name="description" content="上海科技大学第一届金融科技竞赛 · 术语词典：{n_terms} 条术语、{n_diff} 组易混淆辨析，按 A-G 七类组织，面向入门学生。">
<title>04 · 术语词典 | 金融科技竞赛</title>
<link rel="stylesheet" href="assets/style.css">
</head><body>

<header class="topbar">
  <button class="icon-btn" id="menuBtn" aria-label="打开目录" aria-expanded="false">
    <span class="burger"></span>
  </button>
  <div class="tb-mid">
    <span class="tb-title">术语词典</span>
    <span class="tb-sub">{n_terms} 条 · {n_diff} 组辨析</span>
  </div>
  <button class="icon-btn" id="themeBtn" aria-label="切换主题">◐</button>
  <button class="icon-btn" id="fontBtn" aria-label="切换字号">Aa</button>
</header>

<div class="searchwrap">
  <input id="q" type="search" placeholder="搜术语、字段名、接口名…" autocomplete="off"
         enterkeyhint="search" aria-label="搜索术语">
  <button id="clearBtn" class="clear" hidden aria-label="清空">×</button>
  <div id="results" class="results" hidden role="listbox"></div>
</div>

<div class="scrim" id="scrim" hidden></div>
<nav class="drawer" id="drawer" aria-label="目录">
  <div class="drawer-h">
    <span>目录</span>
    <button class="icon-btn" id="closeBtn" aria-label="关闭目录">×</button>
  </div>
  <div class="drawer-b">
{nav}
  </div>
</nav>

<main class="wrap" id="top">
{body}
<div class="noresult" role="status"></div>
<footer class="foot">
  <p>本页面由 <code>tools/build_glossary_site.py</code> 从
     <code>docs/04-术语词典.md</code> 自动生成，源文档 {n_chars} 字符 / {n_blocks} 个结构块。</p>
  <p>内容口径与源文档完全一致：凡本项目未实现的术语，均保留原文的「本项目未实现」标注，未作美化。</p>
  <p>上海科技大学第一届金融科技竞赛 · 金融市场状态识别与智能投研平台</p>
</footer>
</main>

<button id="topBtn" class="totop" aria-label="回到顶部" hidden>↑</button>
<script id="glossary-index" type="application/json">{index}</script>
<script src="assets/app.js"></script>
</body></html>
"""

if __name__ == "__main__":
    raise SystemExit(main())
