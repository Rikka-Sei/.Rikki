# 实验：`commands/report`

- **目标对象**：`.claude/commands/report.md`
- **创建时间**：`2026-12-01`
- **目的**：通过三路盲测（无规则基线 vs 旧版 `clear-explain` vs 新版 `/report`），验证 `/report` 是否能在不丢失核心事实的前提下，把默认汇报稳定压在一屏（≤ 25 非空行、≤ 1 张 ≤ 8 行简图、0 禁用黑话）并给出展开入口。

## 实验设计

- **冻结题面**：`bench/tasks/A-exp-status.md`（进展与方案汇报）与 `bench/tasks/B-philata-mechanics.md`（真实 C 代码机制说明），题面不暴露评分规则。
- **复跑前提**：通过 `omp` 复跑题 B 时，工作区中须存在本地未跟踪的 `trys/philata/` 目录。
- **独立评分**：`bench/scorer.py` 按 `bench/rubric.json` 自动检查行数、简图约束、`nLsyntax` 词表、5 项核心事实召回与展开提示，支持 `--self-test` 自检。
- **复现命令**：
  ```bash
  make -C exp run EXP=commands/report RUN=2026-12-01-omp DRY_RUN=1
  make -C exp score EXP=commands/report RUN=2026-12-01-abc-eval
  ```
