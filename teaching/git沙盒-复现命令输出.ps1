<#
.SYNOPSIS
  《命令行操作说明：从登录到提交》配套沙盒脚本 —— 实机生成该文档中的全部终端输出。

.DESCRIPTION
  在系统临时目录里搭建一个「假远端」（裸仓库）+ 两名开发者（两份克隆），
  完整跑通：建仓 → 提交 → 推送 → 同步 → 冲突 → 撤销 → 分支 → stash 等场景，
  把每一条命令的真实输出（含 Git 的中文提示原文）写进一份 transcript。

  用法：
    powershell -ExecutionPolicy Bypass -File .\git沙盒-复现命令输出.ps1
    powershell -ExecutionPolicy Bypass -File .\git沙盒-复现命令输出.ps1 -OutDir D:\tmp\out -Clean

.PARAMETER OutDir
  transcript 输出目录，默认 %TEMP%\git-sandbox-demo\<时间戳>。

.PARAMETER Clean
  跑完后删除沙盒目录（默认保留，方便自己翻查每一步的文件状态）。

.NOTES
  需要 Git 2.30+（用到 git restore / git switch / git stash push）。
  脚本用 GIT_CONFIG_GLOBAL 指向沙盒自带的 gitconfig，不污染你的全局配置。
#>
[CmdletBinding()]
param(
    [string]$OutDir = '',
    [switch]$Clean
)

$ErrorActionPreference = 'Continue'

if (-not $OutDir) {
    $OutDir = Join-Path $env:TEMP ('git-sandbox-demo-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
}
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$root = Join-Path $OutDir 'sandbox'
New-Item -ItemType Directory -Force -Path $root | Out-Null
$out = Join-Path $OutDir 'transcript.txt'
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)

# ---- 沙盒专用全局配置：隔离真实环境，避免动到用户自己的 git 配置 ----
$gcfg = Join-Path $root 'gitconfig'
@"
[user]
	name = zhangwei
	email = zhangwei@example.com
[init]
	defaultBranch = main
[core]
	autocrlf = false
[pull]
	rebase = false
"@ | Out-File -FilePath $gcfg -Encoding utf8
$env:GIT_CONFIG_GLOBAL = $gcfg
$env:GIT_CONFIG_SYSTEM = Join-Path $root 'gitconfig-system-empty'
New-Item -ItemType File -Force -Path $env:GIT_CONFIG_SYSTEM | Out-Null

Add-Content -Path $out -Encoding utf8 -Value ("沙盒根目录: " + $root)

function Section([string]$title) {
    Add-Content -Path $out -Encoding utf8 -Value ''
    Add-Content -Path $out -Encoding utf8 -Value ('=' * 68)
    Add-Content -Path $out -Encoding utf8 -Value ("### " + $title)
    Add-Content -Path $out -Encoding utf8 -Value ('=' * 68)
}
# 固定提交时间：让每次运行的 commit hash 完全一致，
# 这样读者重跑脚本能得到与教学文档一字不差的输出。
$script:commitSeq = 0
$baseDate = [datetime]'2026-11-02T09:00:00'
function Run([string]$cmd, [string]$cwd) {
    if ($cmd -match '^git commit') {
        $script:commitSeq++
        $d = $baseDate.AddSeconds($script:commitSeq)
        $env:GIT_AUTHOR_DATE = $d.ToString('yyyy-MM-ddTHH:mm:sszzz')
        $env:GIT_COMMITTER_DATE = $d.ToString('yyyy-MM-ddTHH:mm:sszzz')
    }
    Add-Content -Path $out -Encoding utf8 -Value ''
    Add-Content -Path $out -Encoding utf8 -Value ('$ ' + $cmd)
    Push-Location $cwd
    $r = & cmd /c "$cmd 2>&1"
    Pop-Location
    $r | ForEach-Object { Add-Content -Path $out -Encoding utf8 -Value $_ }
}
function WriteFile([string]$path, [string]$content) {
    if (-not $content.EndsWith("`n")) { $content = $content + "`n" }
    [System.IO.File]::WriteAllText($path, $content, $utf8NoBom)
}

git --version | Out-File -FilePath $out -Encoding utf8 -Append

# ==================== S1 假远端 ====================
Section 'S1 建远端裸仓库（当作 GitHub）'
Run 'git init --bare -b main origin.git' $root

# ==================== S2 从零开始 ====================
Section 'S2 从零开始：init + 首次提交 + 关联远端 + 首次推送'
$newproj = Join-Path $root 'newproj'
New-Item -ItemType Directory -Force -Path $newproj | Out-Null
Run 'git init -b main' $newproj
WriteFile (Join-Path $newproj '.gitignore') "__pycache__/`n*.pyc`n.env`n"
WriteFile (Join-Path $newproj 'README.md') "# 量化作业`n`n第一版说明。`n"
Run 'git status' $newproj
Run 'git add .' $newproj
Run 'git commit -m "chore: 初始化项目骨架"' $newproj
Run 'git remote add origin ../origin.git' $newproj
Run 'git remote -v' $newproj
Run 'git push -u origin main' $newproj
Run 'git status' $newproj
Run 'git log --oneline' $newproj

# ==================== S3 克隆 + 日常循环 ====================
Section 'S3 克隆 + 日常循环：status → diff → add → commit → push'
$work = Join-Path $root 'work'
Run 'git clone origin.git work' $root
New-Item -ItemType Directory -Force -Path (Join-Path $work 'src') | Out-Null
WriteFile (Join-Path $work 'src\calc.py') "def avg(values):`n    return sum(values) / len(values)`n`n`ndef pct(values):`n    return [(v - 1) * 100 for v in values]`n"
WriteFile (Join-Path $work 'notes.txt') "临时笔记`n"
Run 'git status' $work
Run 'git diff --stat' $work
Run 'git diff' $work
Run 'git add src/calc.py' $work
Run 'git diff --staged' $work
Run 'git commit -m "feat(calc): 新增均值与百分比计算"' $work

# ==================== S4 第二人克隆 + fetch + 快进 ====================
Section 'S4 第二人克隆：先 fetch 看情况，再 pull 快进'
$work2 = Join-Path $root 'work2'
Run 'git clone origin.git work2' $root
Run 'git config user.name lina' $work2
Run 'git config user.email lina@example.com' $work2
Run 'git push' $work
Run 'git fetch' $work2
Run 'git log --oneline HEAD..origin/main' $work2
Run 'git pull' $work2
Run 'git log --oneline --graph --decorate' $work2
WriteFile (Join-Path $work2 'README.md') "# 量化作业`n`n李娜补充：数据口径说明。`n"
Run 'git add README.md' $work2
Run 'git commit -m "docs: 补充数据口径说明"' $work2
Run 'git push' $work2

# ==================== S5 推送被拒绝 ====================
Section 'S5 推送被拒绝（远端有别人刚推的提交）'
WriteFile (Join-Path $work 'README.md') "# 量化作业`n`n张伟补充：运行方式说明。`n"
Run 'git add README.md' $work
Run 'git commit -m "docs: 补充运行方式说明"' $work
Run 'git push' $work
Run 'git status -sb' $work

# ==================== S6 冲突 ====================
Section 'S6 拉取产生冲突'
Run 'git pull' $work
Run 'git status' $work
Run 'git status --short' $work
Run 'type README.md' $work

# ==================== S7 放弃合并 ====================
Section 'S7 放弃这次合并（git merge --abort）'
Run 'git merge --abort' $work
Run 'git status -sb' $work

# ==================== S8 解决冲突 ====================
Section 'S8 手工解决冲突并推送'
Run 'git pull' $work
WriteFile (Join-Path $work 'README.md') "# 量化作业`n`n张伟补充：运行方式说明。`n李娜补充：数据口径说明。`n（已手工合并两段）`n"
Run 'git add README.md' $work
Run 'git commit -m "merge: 合并 main 上双方对 README 的修改"' $work
Run 'git push' $work
Run 'git log --oneline --graph --decorate -6' $work

# ==================== S9 分支与 PR ====================
Section 'S9 分支与 PR 流程'
Run 'git switch -c feature/calc-stdev' $work
WriteFile (Join-Path $work 'src\stdev_test.py') "from src.calc import stdev`n`n`ndef test_stdev():`n    assert abs(stdev([1, 2, 3]) - 0.8165) < 0.001`n"
Run 'git add src/stdev_test.py' $work
Run 'git commit -m "test(calc): 补充标准差单元测试"' $work
Run 'git push -u origin feature/calc-stdev' $work
Run 'git log --oneline --graph --decorate --all -8' $work
Run 'git branch' $work

# ==================== S10 stash ====================
Section 'S10 临时存放改动（git stash）'
WriteFile (Join-Path $work 'src\calc.py') "# 临时调试改动，还没想好要不要提交`ndef avg(values):`n    return sum(values) / len(values)`n"
Run 'git status --short' $work
Run 'git stash push -m "临时：调试用改动"' $work
Run 'git status --short' $work
Run 'git stash list' $work
Run 'git stash pop' $work
Run 'git status --short' $work
Run 'git restore src/calc.py' $work
Run 'git status --short' $work

# ==================== S11 git mv / git rm ====================
Section 'S11 移动与删除文件（保留历史）'
WriteFile (Join-Path $work 'src\old_helper.py') "def helper():`n    return 1`n"
WriteFile (Join-Path $work 'src\temp_util.py') "def temp():`n    return 0`n"
Run 'git add src/old_helper.py src/temp_util.py' $work
Run 'git commit -m "chore: 临时加两个辅助函数"' $work
Run 'git mv src/old_helper.py src/helper.py' $work
Run 'git rm src/temp_util.py' $work
Run 'git status --short' $work
Run 'git commit -m "refactor: 重命名 helper 文件并删除临时工具"' $work
Run 'git show --stat --oneline HEAD' $work

# ==================== S12 add -p ====================
Section 'S12 git add -p 逐块暂存'
WriteFile (Join-Path $work 'src\demo.py') "def a():`n    return 1`n"
Run 'git add src/demo.py' $work
Run 'git commit -m "chore: 准备 add -p 演示"' $work
WriteFile (Join-Path $work 'src\demo.py') "def a():`n    return 1`n`n`ndef b():`n    return 2`n`n`ndef c():`n    return 3`n"
Run 'git add -p src/demo.py' $work
Run 'git status --short' $work
Run 'git restore src/demo.py' $work

# ==================== S13 撤销 A：未 add ====================
Section 'S13 撤销场景 A：改了文件但还没 add'
WriteFile (Join-Path $work 'src\calc.py') "# 改坏了，还没 add`n"
Run 'git status --short' $work
Run 'git restore src/calc.py' $work
Run 'git status --short' $work

# ==================== S14 撤销 B：已 add ====================
Section 'S14 撤销场景 B：已经 add，还没提交'
WriteFile (Join-Path $work 'src\calc.py') "# 改坏了，已 add`n"
Run 'git add src/calc.py' $work
Run 'git status --short' $work
Run 'git restore --staged src/calc.py' $work
Run 'git status --short' $work
Run 'git restore src/calc.py' $work

# ==================== S15 撤销 C：reset --soft ====================
Section 'S15 撤销场景 C：已经提交，想反悔（改动保留）'
Run 'git log --oneline -3' $work
Run 'git reset --soft HEAD~1' $work
Run 'git status --short' $work
Run 'git log --oneline -3' $work
Run 'git commit -m "refactor: 重命名 helper 文件并删除临时工具"' $work

# ==================== S16 撤销 D：reset --hard ====================
Section 'S16 撤销场景 D：已经提交，改动也不要了（reset --hard）'
$throwaway = Join-Path $root 'throwaway'
Run 'git clone origin.git throwaway' $root
Run 'git config user.name zhangwei' $throwaway
Run 'git config user.email zhangwei@example.com' $throwaway
WriteFile (Join-Path $throwaway 'README.md') "# 量化作业`n`n（待删除的一次提交）`n"
Run 'git add README.md' $throwaway
Run 'git commit -m "chore: 一次将被丢弃的提交"' $throwaway
Run 'git reset --hard HEAD~1' $throwaway
Run 'git status --short' $throwaway
Run 'git log --oneline -3' $throwaway

# ==================== S17 reflog 找回 ====================
Section 'S17 误删提交后用 reflog 找回'
Run 'git reflog' $throwaway
Run 'git log --oneline -1 "HEAD@{1}"' $throwaway

# ==================== S18 撤销一个合并提交 ====================
Section 'S18 撤销一个合并提交（revert 需要 -m 指定主线）'
Run 'git revert --no-edit HEAD' $throwaway
Run 'git revert -m 1 --no-edit HEAD' $throwaway
Run 'git log --oneline --graph --decorate -6' $throwaway

# ==================== S19 amend ====================
Section 'S19 改上一个提交的说明（git commit --amend）'
WriteFile (Join-Path $throwaway 'README.md') "# 量化作业`n`n（补充运行方式）`n"
Run 'git add README.md' $throwaway
Run 'git commit -m "docs: 补充运行方式"' $throwaway
Run 'git commit --amend -m "docs: 补充运行方式与运行步骤"' $throwaway
Run 'git log --oneline -2' $throwaway

# ==================== S20 revert ====================
Section 'S20 已推送的提交用 revert 撤销（不改写历史）'
Run 'git revert --no-edit HEAD' $throwaway
Run 'git log --oneline -3' $throwaway
Run 'git status --short' $throwaway

# ==================== S21 Windows 换行符陷阱 ====================
Section 'S21 Windows 换行符陷阱：autocrlf 一改，整个文件都显示"已修改"'
$crlf = Join-Path $root 'crlf-demo'
New-Item -ItemType Directory -Force -Path $crlf | Out-Null
Run 'git init -b main' $crlf
Run 'git config core.autocrlf false' $crlf
WriteFile (Join-Path $crlf 'demo.txt') "line1`nline2`n"
Run 'git add demo.txt' $crlf
Run 'git commit -m "chore: 演示换行符"' $crlf
Run 'git config core.autocrlf true' $crlf
Run 'git rm --cached demo.txt' $crlf
Run 'git reset --hard' $crlf
Run 'git status --short' $crlf
Run 'git config core.autocrlf false' $crlf
# 模拟 Windows 编辑器保存：把 CRLF 行尾写回磁盘（内容不变，mtime 变化）
[System.IO.File]::WriteAllText((Join-Path $crlf 'demo.txt'), "line1`r`nline2`r`n", $utf8NoBom)
Run 'git status --short' $crlf
Run 'git diff' $crlf
Run 'git config core.autocrlf true' $crlf
Run 'git status --short' $crlf

# ==================== S22 常见报错的真实原文 ====================
Section 'S22 常见报错：不在仓库里 / 没有远端 / 分支名不对 / 合并无关历史 / 冲突未解决'
$errDir = Join-Path $root 'errors'
New-Item -ItemType Directory -Force -Path $errDir | Out-Null

# E1 不在 Git 仓库里执行命令
Run 'git status' $errDir

# E2 仓库没有配置远端就推送
$noRemote = Join-Path $errDir 'no-remote'
New-Item -ItemType Directory -Force -Path $noRemote | Out-Null
Run 'git init -b main' $noRemote
WriteFile (Join-Path $noRemote 'a.txt') "hello`n"
Run 'git add a.txt' $noRemote
Run 'git commit -m "chore: 首次提交"' $noRemote
Run 'git push origin main' $noRemote

# E3 推送一个本地不存在的分支名
Run 'git push origin main-not-exist' $noRemote

# E4 本地分支叫 master，却去推 main
$master = Join-Path $errDir 'master-branch'
New-Item -ItemType Directory -Force -Path $master | Out-Null
Run 'git init -b master' $master
WriteFile (Join-Path $master 'a.txt') "hello`n"
Run 'git add a.txt' $master
Run 'git commit -m "chore: 首次提交"' $master
Run 'git push origin main' $master
Run 'git branch' $master

# E5 合并毫不相干的两条历史
$ebare = Join-Path $errDir 'bare.git'
Run 'git init --bare -b main bare.git' $errDir
$epa = Join-Path $errDir 'pa'
$epb = Join-Path $errDir 'pb'
Run 'git clone bare.git pa' $errDir
Run 'git clone bare.git pb' $errDir
WriteFile (Join-Path $epa 'a.txt') "来自 A`n"
Run 'git add a.txt' $epa
Run 'git commit -m "chore: A 的提交"' $epa
Run 'git push origin main' $epa
WriteFile (Join-Path $epb 'b.txt') "来自 B`n"
Run 'git add b.txt' $epb
Run 'git commit -m "chore: B 的提交"' $epb
Run 'git push origin main' $epb
Run 'git fetch origin' $epb
Run 'git merge origin/main' $epb
Run 'git merge origin/main --allow-unrelated-histories' $epb

# E6 暂存了新内容后再 git rm
WriteFile (Join-Path $epb 'c.txt') "新内容`n"
Run 'git add c.txt' $epb
Run 'git rm c.txt' $epb

# E7 add 一个不存在的路径
Run 'git add 不存在的文件.txt' $epb

# E8 冲突未解决就提交 / 合并中切分支
$cf = Join-Path $errDir 'conflict'
Run 'git clone bare.git conflict' $errDir
Run 'git config user.name zhangwei' $cf
WriteFile (Join-Path $epa 'a.txt') "A 改过了`n"
Run 'git add a.txt' $epa
Run 'git commit -m "chore: A 再改一次"' $epa
Run 'git push origin main' $epa
WriteFile (Join-Path $cf 'a.txt') "B 改过了`n"
Run 'git add a.txt' $cf
Run 'git commit -m "chore: B 也改一次"' $cf
Run 'git pull' $cf
Run 'git commit -m "chore: 还没解决就提交"' $cf
Run 'git switch -c feature/xxx' $cf
Run 'git merge --abort' $cf
Run 'git log --oneline -1 不存在的提交号' $cf

# ==================== 收尾 ====================
Add-Content -Path $out -Encoding utf8 -Value ''
Add-Content -Path $out -Encoding utf8 -Value ("沙盒根目录: " + $root)

Write-Output ("transcript: " + $out)
Write-Output ("sandbox:    " + $root)
if ($Clean) {
    Remove-Item -Recurse -Force $root
    Write-Output "已按 -Clean 删除沙盒目录"
}
