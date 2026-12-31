#!/usr/bin/env python3
"""比对运行中的容器代码与 Git 仓库 HEAD，判定「运行态 == 仓库」。

为什么需要归一化后再比
----------------------
仓库的 .gitattributes 声明 `* text=auto eol=lf`，而 Windows 工作区里可能有
CRLF 文件。容器是用 `COPY` 从宿主机搬进去的，保留原始字节；仓库里存的是
LF 版本。直接比字节会把这类文件误判成不一致。

正确做法是让 git 自己做归一化：
    git hash-object --path=<仓库相对路径> --stdin
`--path` 让 git 知道这个内容将来要落到哪个文件上，从而套用该路径的
.gitattributes 规则（clean 过滤器：CRLF -> LF）。注意**不能省掉 --path**，
`git hash-object --stdin` 单独用时不知道路径，也就不会套用任何属性。

用法
----
    python deploy/audit/check-repo-runtime-sync.py
    python deploy/audit/check-repo-runtime-sync.py --repo C:\\ShTech\\量化

退出码：0 = 全部一致；1 = 存在差异；2 = 环境不满足（如 docker 不可用）。
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys

# 容器内代码目录 -> 仓库相对目录前缀
LAYOUT = [
    ("feature-svc", "/app/core/", "packages/core/", (".py",)),
    ("feature-svc", "/app/service/", "services/feature-svc/service/", (".py",)),
    ("data-svc", "/app/core/", "packages/core/", (".py",)),
    ("data-svc", "/app/service/", "services/data-svc/service/", (".py",)),
    ("alert-svc", "/app/core/", "packages/core/", (".py",)),
    ("alert-svc", "/app/service/", "services/alert-svc/service/", (".py",)),
    ("compliance-svc", "/app/core/", "packages/core/", (".py",)),
    ("compliance-svc", "/app/service/", "services/compliance-svc/service/", (".py",)),
    ("web-regime", "/app/src/", "services/web/src/", (".jsx", ".js", ".css")),
    ("web-regime", "/app/", "services/web/", ("package.json",)),
]


def run(args, **kw):
    return subprocess.run(args, capture_output=True, **kw)


def git(repo, args, input_bytes=None):
    return run(["git", "-C", repo] + args, input=input_bytes)


def head_blob(repo, rel):
    r = git(repo, ["rev-parse", "HEAD:" + rel])
    return r.stdout.decode().strip() if r.returncode == 0 else None


def normalized_sha(repo, rel, content):
    """用 git hash-object --path 套用 .gitattributes 的 clean 过滤器。"""
    r = git(repo, ["hash-object", "--path=" + rel, "--stdin"], input_bytes=content)
    return r.stdout.decode().strip() if r.returncode == 0 else None


def list_files(container, path, exts):
    r = run(["docker", "exec", container, "find", path, "-type", "f"])
    if r.returncode != 0:
        return []
    out = []
    for line in r.stdout.decode("utf-8", "ignore").splitlines():
        line = line.strip()
        if not line or "/" not in line:
            continue
        # node_modules is thousands of files of vendored code; it is not ours.
        if "/node_modules/" in line:
            continue
        base = line.rsplit("/", 1)[-1]
        if "." not in base:
            continue
        # exts may hold a full file name ("package.json") or a dotted
        # extension (".py"); accept either form.
        if base in exts or ("." + base.rsplit(".", 1)[-1]) in exts:
            out.append(line)
    return sorted(out)


def main() -> int:
    ap = argparse.ArgumentParser(description="比对容器运行代码与仓库 HEAD")
    ap.add_argument("--repo", default=os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    ap.add_argument("--verbose", action="store_true", help="逐个列出检查过的文件")
    args = ap.parse_args()
    repo = os.path.abspath(args.repo)

    if not os.path.isdir(os.path.join(repo, ".git")):
        print("ERROR: %s 不是 Git 仓库" % repo, file=sys.stderr)
        return 2
    if run(["docker", "info"]).returncode != 0:
        print("ERROR: docker 不可用（Docker Desktop 没启动？）", file=sys.stderr)
        return 2

    total = 0
    diffs = []
    missing = []
    missing_set = set()

    for container, cbase, rbase, exts in LAYOUT:
        files = list_files(container, cbase, exts)
        if not files:
            print("SKIP: %s %s 读不到文件（容器没起？）" % (container, cbase))
            continue
        for cfile in files:
            rel = rbase + cfile[len(cbase):]
            blob = head_blob(repo, rel)
            if blob is None:
                if rel not in missing_set:
                    missing_set.add(rel)
                    missing.append((container, rel))
                continue
            data = run(["docker", "exec", container, "cat", cfile]).stdout
            norm = normalized_sha(repo, rel, data)
            total += 1
            if args.verbose:
                print("  %-16s %-46s %s" % (container, rel, "OK" if norm == blob else "DIFF"))
            if norm != blob:
                diffs.append((container, rel))

    print("")
    print("=== 运行态 vs 仓库 HEAD（归一化后逐文件比对）===")
    print("  比对文件数 : %d" % total)
    print("  不一致     : %d" % len(diffs))
    for c, rel in diffs[:40]:
        print("    DIFF  %-16s %s" % (c, rel))
    if missing:
        print("  HEAD 无对应文件（仓库缺，容器独有）: %d" % len(missing))
        for c, rel in missing[:20]:
            print("    MISS  %-16s %s" % (c, rel))

    if diffs or missing:
        print("")
        print("结论：运行态与仓库不一致，需要重建镜像并重新导入。")
        return 1
    print("")
    print("结论：全部一致（%d 个文件）。" % total)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
