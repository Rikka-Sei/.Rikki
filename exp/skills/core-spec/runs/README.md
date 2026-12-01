# 实验运行记录格式（`exp/skills/core-spec/runs/`）

每次对某个候选选手跑完一轮评测，必须在本目录留下一份可复现记录，严禁只口头汇报结论。

## 批次目录与文件命名

每轮评测建立独立批次目录 `exp/skills/core-spec/runs/<YYYY-MM-DD>-<批次>/`，包含以下文件：

- 实测原始指标：`raw/<task>__<candidate>.json`（例如 `raw/T1-backend-philata__00-lean-v2-clauses.json`），记录该题实测 `metrics` 与 `disqualifiers_triggered`，供 `exp/skills/core-spec/bench/scorer.py` 自动校验红线。
- 机器可读汇总：`scores.json`，由 `make -C exp score EXP=skills/core-spec RUN=<YYYY-MM-DD>-<批次>` 调用 `bench/scorer.py` 生成。
- 人类可读报告：`report.md`（或按 `<YYYY-MM-DD>-<candidate-id>-<split>.md` 归档，其中 `<split>` 取 `dev` 或 `holdout`）。

中间产物、编译目录与临时数据库一律放在 `exp/skills/core-spec/.work/`，不放进 `runs/`。

## 必填内容模板

```markdown
# <日期> <candidate-id>（<dev|holdout>）评测记录

- **选手**：`<candidate-id>`（分支 / 提交 SHA）
- **题集**：`T1, T2, T3`（或 `T4`），对应 `exp/skills/core-spec/bench/tasks.md` 与 `exp/skills/core-spec/bench/rubric.json`（v1.0）
- **环境**：操作系统、工具链版本（如 Lean / Python / 求解器版本）

## 1. 复现命令与退出码

列出实际运行的命令与原始退出码。

## 2. 四维量化指标（对照 `exp/skills/core-spec/bench/rubric.json`）

| 维度 | 得分（0-5） | 关键指标实测值 | 红线结果 |
|---|---|---|---|
| 跨端表达能力 | | | 通过 / 未通过 |
| 精确无歧义与机器检冲突 | | | 通过 / 未通过 |
| 0 基础可读性与同步改动成本 | | | 通过 / 未通过 |
| 大规模机械局部审核指标 | | | 通过 / 未通过 |

## 3. 暴露出的问题与反例

列出每项失败条文、幸存变异体、阅读卡壳点或同步遗漏。

## 4. 结论

写明是否触发一票否决项，以及下一轮建议改进点。
```

## 记录纪律

- 未实际测量的指标统一填 `UNVERIFIED`（JSON 中填 `null`，`bench/scorer.py` 会把 `null` 显式判为未验证不通过），不得凭印象估分。
- `dev` 调优题与 `holdout` 盲测题分批记录，不得合并算总分。
