# `commands/report` 三路盲测评测报告（`2026-12-01-abc-eval`）

- **实验目录**：`exp/commands/report`
- **评测批次**：`2026-12-01-abc-eval`
- **执行主体**：`antigravity-research-subagent`（6 份原始输出完整归档于本目录 `raw/`）
- **通过汇总**：`2 / 6` 通过全部硬红线（仅 `02-report-v1` 在两题全过；`00-baseline` 与 `01-old-clear-explain` 在两题均未过）

## 1. 复现命令与退出码

从当前仓库根目录运行独立评分器即可逐字节复现本目录 `scores.json`：

```bash
direnv exec . python3 exp/commands/report/bench/scorer.py \
  --run-dir exp/commands/report/runs/2026-12-01-abc-eval \
  --runner antigravity-research-subagent
```

- **实测退出码**：`0`
- **默认入口备注**：`direnv exec . make -C exp score EXP=commands/report RUN=2026-12-01-abc-eval` 也会算出完全一致的 6 组指标，但会把 `runner` 字段设为默认值 `external-or-omp`
- **结构与产物校验**：`direnv exec . make -C exp check && direnv exec . make -C exp list`（退出码均为 `0`，`commands/report` 显示 `RUNS=1`）

## 2. 6 组对照实测指标

评分依据 `exp/commands/report/bench/rubric.json`：默认输出须同时满足非空行数 `≤ 25`、代码/树图块数 `≤ 1`、单图最大行数 `≤ 8`、`nLsyntax` 禁用词 `= 0`、核心事实命中 `5/5`、末尾提供展开入口。

| 题目 | 候选方案 | 非空行数 | 字数 | 简图块数 / 最大行数 | `nLsyntax` 禁用 / 慎用 | 核心事实命中 | 展开入口 | 通过全部红线 | 未通过项 |
| --- | --- | ---: | ---: | :---: | :---: | :---: | :---: | :---: | --- |
| `A-exp-status` | `00-baseline` | 61 | 3,811 | 0 / 0 | 2 / 3 | 5 / 5 | 否 | 否 | `non_empty_lines=61>25`、`nlsyntax_banned=2`、`missing_expand_hint` |
| `A-exp-status` | `01-old-clear-explain` | 121 | 10,995 | 3 / 27 | 0 / 0 | 5 / 5 | 否 | 否 | `non_empty_lines=121>25`、`diagram_blocks=3>1`、`max_block_lines=27>8`、`missing_expand_hint` |
| `A-exp-status` | `02-report-v1` | 19 | 997 | 1 / 4 | 0 / 0 | 5 / 5 | 是 | **是** | 无 |
| `B-philata-mechanics` | `00-baseline` | 90 | 5,789 | 2 / 13 | 0 / 1 | 5 / 5 | 否 | 否 | `non_empty_lines=90>25`、`diagram_blocks=2>1`、`max_block_lines=13>8`、`missing_expand_hint` |
| `B-philata-mechanics` | `01-old-clear-explain` | 195 | 17,764 | 2 / 120 | 0 / 2 | 5 / 5 | 否 | 否 | `non_empty_lines=195>25`、`diagram_blocks=2>1`、`max_block_lines=120>8`、`missing_expand_hint` |
| `B-philata-mechanics` | `02-report-v1` | 19 | 1,570 | 1 / 6 | 0 / 0 | 5 / 5 | 是 | **是** | 无 |

## 3. 关键观察

1. **旧版 `clear-explain` 反而把汇报拉得比无规则基线更长**：因旧规则要求进展汇报按需输出多张图（最多 4 图）、代码说明输出完整时序调用树，且强制每个节点写齐 5 个要素（执行方、对象、动作、成功结果、失败结果），导致 `01-old-clear-explain` 在题 A 膨胀到 `121` 非空行、`10,995` 字（无规则基线的 `2.89` 倍），在题 B 膨胀到 `195` 非空行、`17,764` 字（无规则基线的 `3.07` 倍），其中单张 ASCII 调用树达到 `120` 行，反而加重阅读负担。
2. **新版 `02-report-v1` 在两类场景均压进一屏且未丢核心事实**：无论进展汇报（题 A）还是 C 代码机制说明（题 B），`02-report-v1` 均稳定在 `19` 非空行，字数分别降到无规则基线的 `26.2%`（`997` vs `3,811`）和 `27.1%`（`1,570` vs `5,789`），简图控制在 `1` 张且分别只有 `4` 行与 `6` 行，同时 5 项核心事实全部命中、结尾均留出按需展开入口。
3. **无规则基线与旧版规则均未主动留出展开入口，且基线容易带入禁用表达**：`00-baseline` 与 `01-old-clear-explain` 在两题的 4 份输出中均触发 `missing_expand_hint`；此外题 A 的 `00-baseline` 出现 `2` 处 `nLsyntax` 禁用词与 `3` 处慎用词，而 `02-report-v1` 在两题的禁用词与慎用词均为 `0`。

## 4. 诚实边界说明

- **样本规模与模型单一**：本轮只覆盖 `2` 道题（进展汇报与代码机制各 1 题），且 6 份输出均由同一模型（`antigravity-research-subagent`）完成，结论不能直接外推到其他模型或更复杂的跨仓库汇报任务。
- **尚未做外部真人盲测计时**：本轮所有指标均为自动化规则度量，未引入不熟悉仓库的真人读者进行阅读耗时统计与理解测验。
- **题 A 迁移前后的路径差异**：本轮 6 组输出由研究子代理在 `exp/` 目录重构迁移前生成，当时读取的是仓库根目录旧平铺路径（如 `exp/README.md`、`exp/bench/tasks.md` 等）；当前冻结题面 `exp/commands/report/bench/tasks/A-exp-status.md` 已更新为迁移后的 `exp/skills/core-spec/...` 路径，供后续使用 `omp` 做跨模型复跑。
- **题 B 依赖本地未跟踪的 `trys/philata/` 仓库**：`B-philata-mechanics` 读取的 C 源码位于本地工作区 `trys/philata/`（未被 Git 跟踪），后续使用 `omp` 复跑题 B 时须确保工作区中存在该目录。
- **自动事实召回的局限**：`bench/scorer.py` 的 5 项核心事实检测基于正则关键词规则，能防止“靠删光信息换短篇幅”，但无法替代人工逐行核对代码边界条件是否准确。
