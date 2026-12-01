# 实验：`commands/report`

- **目标对象**：`.claude/commands/report.md`
- **创建时间**：`2026-12-01`
- **目的**：横向对照无规则基线、旧版 `clear-explain`、`/report` v1（25 行硬压缩版）与 `/report` v2（多图表精确地图版），验证哪种规则能在**零散文墙、零口语限定词、零黑话**的前提下，一次交齐文件/符号修改面、不改边界、行为差异与验证状态。

## 实验设计

- **冻结题面**：
  - `bench/tasks/A-exp-status.md`（进展与方案汇报）
  - `bench/tasks/B-philata-mechanics.md`（真实 C 代码机制与失败边界说明）
  - `bench/tasks/C-philata-diff.md`（真实 26 文件提交区间修改面与行为差异汇报）
  - 注：题 B 与题 C 依赖本地未跟踪目录 `trys/philata/`，在干净环境复跑前须先准备该目录。
- **独立评分**：`bench/scorer.py` 按 `bench/rubric.json`（v2.0）自动校验散文段行数、单行密度、纯文字多图表组合、`nLsyntax` 词表、口语限定词、机械 5 要素冗余、精确事实召回与负边界声明，支持 `--self-test`。
- **复现命令**：
  ```bash
  make -C exp run EXP=commands/report RUN=2026-12-01-omp DRY_RUN=1
  make -C exp score EXP=commands/report RUN=2026-12-01-v2-eval
  ```
