# 候选方案登记表（`commands/report`）

| 编号 | 名称 | 执行模式 | 注入规则文件 | 说明 |
|---|---|---|---|---|
| `00-baseline` | 无规则自然汇报基线 | `omp` | 无 | 关闭仓库规则与技能的自然回答对照 |
| `01-old-clear-explain` | 旧版 `clear-explain` 技能 | `omp` | `01-old-clear-explain.prompt.md` | 复现已移除的旧版 4 图 + 5 要素规则 |
| `02-report-v1` | 新版 `/report` 命令 | `omp` | `.claude/commands/report.md` + `nLsyntax` | 默认 25 行一屏汇报规则 |
