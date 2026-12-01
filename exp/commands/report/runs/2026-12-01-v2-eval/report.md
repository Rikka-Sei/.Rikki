# `commands/report` v1 与 v2 对照评测报告（`2026-12-01-v2-eval`）

- **实验目录**：`exp/commands/report`
- **评测批次**：`2026-12-01-v2-eval`
- **评分标准**：`bench/rubric.json`（v2.0）与 `bench/scorer.py`
- **执行主体**：`antigravity-research-subagent`（`A`/`B` 的 `02-report-v1` 复用自 `2026-12-01-abc-eval`，其余 4 份为本轮冷启动生成）

## 1. 复现命令与退出码

```bash
direnv exec . python3 exp/commands/report/bench/scorer.py \
  --run-dir exp/commands/report/runs/2026-12-01-v2-eval \
  --runner antigravity-research-subagent
```

- **实测退出码**：`0`
- **结构与单测校验**：`direnv exec . make -C exp test && direnv exec . make -C exp check`（退出码均为 `0`）

## 2. 六组实测指标对照

| 题目 | 候选 | 非空行 | 图表总数（树/图+表） | 最大散文段行 / 单行字 | `nLsyntax` 禁/慎 | 口语 / 5字段 | 精确事实 | 未通过门控 |
| --- | --- | ---: | :---: | :---: | :---: | :---: | :---: | --- |
| `A-exp-status` | `02-report-v1` | 19 | 1 (1+0) | 1 / 102 | 0 / 0 | 0 / 0 | 5/5 | `visual_elements=1<2` |
| `A-exp-status` | `03-report-v2` | 84 | 6 (3+3) | 1 / 226 | 0 / 0 | 0 / 0 | 5/5 | `max_prose_line_chars=226>105` |
| `B-philata-mechanics` | `02-report-v1` | 19 | 1 (1+0) | 1 / 183 | 0 / 0 | 0 / 0 | 5/5 | `max_prose_line_chars=183>105`、`visual_elements=1<2` |
| `B-philata-mechanics` | `03-report-v2` | 100 | 6 (4+2) | 1 / 203 | 0 / 0 | 0 / 0 | 5/5 | `max_prose_line_chars=203>105` |
| `C-philata-diff` | `02-report-v1` | 18 | 0 (0+0) | 7 / 223 | 0 / 0 | 0 / 0 | 4/6 | `prose_paragraph_lines=7>3`、`max_prose_line_chars=223>105`、`visual_elements=0<2`、`missing_tree_or_diagram`、`facts_missed=stamp_symbols,verification_boundary` |
| `C-philata-diff` | `03-report-v2` | 134 | 5 (3+2) | 1 / 157 | 0 / 0 | 0 / 0 | 6/6 | `max_prose_line_chars=157>105` |

## 3. 关键观察与真人审阅反馈

- **`03-report-v2` 在结构、精度与完整性上全面胜过 `02-report-v1`**：三题均稳定输出 5–6 个纯文字图表（左对齐变更树 + `不改` 边界树 + 行为差异表 + 事务流向图 + 评审关注表），精确事实全命中（`5/5`、`5/5`、`6/6`），禁词、口语限定词、机械 5 字段与超 3 行散文段均为 `0`。
- **`02-report-v1` 在 26 文件修改面（题 C）上明显退化**：因 25 行硬限制，v1 放弃了文件/符号树与表格，回退成 7 行连续文字块，遗漏了 `philata_stamp_update` / `philata_stamp_delete` 精确符号和静态验证边界。
- **真人审阅结果**：项目负责人审阅 `C-philata-diff__03-report-v2.md` 原文后认可其结构、精确度与扫视体验。
- **唯一机器未过项分析**：`03-report-v2` 在三题中均仅因 1–2 条包含多个路径/符号的列表项触发 `max_prose_line_chars > 105`；本轮严格保留原红线与实测结果，不事后放宽评分表，后续可按需在 `v2.1` 中约束单条要点长度或拆分路径列表。

## 4. 诚实边界说明

- 本轮仍为单模型冷启动测试（`antigravity-research-subagent`），尚未通过 `omp` 在多模型上验证小模型能否保持同等对齐与完整度。
- 题 B 与题 C 依赖本地未跟踪目录 `trys/philata/`；本轮题 C 由预导出的 `git diff` 快照提供给只读研究子代理阅读，未执行编译与测试。
