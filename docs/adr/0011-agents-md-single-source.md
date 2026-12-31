# ADR-0011 · 开发代理规则收敛至单一来源 AGENTS.md

**状态**：已接受（2026-12-20 定案）
**出处**：AGENTS.md「规则维护」节；.cursor/rules/agents-source.mdc

## 背景

项目同时使用多个 AI 编码代理（Claude Code、Cursor 等）。规则最初全部落在 `.cursor/rules/*.mdc`（7 条），仅 Cursor 生效——其他代理读不到，且规则分散导致改一处漏一处。

## 决策

1. 根目录 `AGENTS.md` 成为开发代理规则的**唯一权威来源**（工具无关开放约定，Claude Code / Codex / Copilot 等均可读）。
2. `CLAUDE.md` 退化为 3 行薄壳，以 `@AGENTS.md` 导入全文。
3. `.cursor/rules/*.mdc` 精简为薄引用：保留 frontmatter 触发条件（alwaysApply / globs）与最硬红线摘要，正文指向 AGENTS.md 对应章节；新增 `agents-source.mdc`（alwaysApply）告知 Cursor 代理「规则只维护 AGENTS.md」。
4. 规则变更只编辑 AGENTS.md；仅当触发范围（globs / alwaysApply）变化时才动 `.mdc` 的 frontmatter。

## 理由

- 规则双写必然漂移；单一来源让「改一次、全部代理生效」。
- 薄引用保留红线摘要是刻意兜底：即使代理未读全文，最危险约束（禁 `down -v`、禁大表 FINAL 等）仍直接可见。

## 被放弃的替代方案

- **各工具各维护一份**：漂移已实际发生风险，同步成本随工具数线性增长。
- **只留 AGENTS.md、删除 .cursor/rules**：Cursor 的 glob 挂载机制失效，失去按路径触发能力。

## 后果

- 正面：规则治理工具无关；新代理接入零成本。
- 负面：`.cursor/rules` 仍需在触发范围变化时同步 frontmatter（已由 agents-source 规则提示）。
