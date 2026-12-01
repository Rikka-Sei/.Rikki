# 候选方案登记表（`commands/report`）

| 编号 | 名称 | 执行模式 | 注入规则文件 | 说明 |
|---|---|---|---|---|
| `00-baseline` | 无规则自然汇报基线 | `omp` | 无 | 关闭仓库规则与技能的自然回答对照 |
| `01-old-clear-explain` | 旧版 `clear-explain` 技能 | `omp` | `01-old-clear-explain.prompt.md` | 复现旧版机械 5 要素节点规则 |
| `02-report-v1` | 旧版 `/report` v1（25 行一屏版） | `omp` | `02-report-v1.prompt.md` + `nLsyntax` | 硬卡 25 行与单图 8 行，易压缩过度或省略符号 |
| `03-report-v2` | 新版 `/report` v2（多图表精确地图） | `omp` | `.claude/commands/report.md` + `nLsyntax` | 左对齐树 + 负边界树 + 对比表/流向图，一次交齐四块 |
