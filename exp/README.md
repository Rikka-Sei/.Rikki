# 实验场总索引（`exp/`）

本目录集中管理仓库内所有技能、命令与专题的对照实验，统一目录规范、运行入口与评分格式，所有结论必须对应可复现的原始输出和量化分数。

## 四段解耦架构

```text
[1. 题面与变量]           [2. 独立执行]               [3. 原始归档]                    [4. 确定性评分]
bench/tasks/*.md     ──▶  sys/runner_omp.py      ──▶  runs/<run-id>/raw/          ──▶  bench/scorer.py
candidates/*.json         或手工工具链（manual）        <task>__<candidate>.md/.json     读取 bench/rubric.json
（对被测方隐藏评分细则）    （隔离工作区与系统提示词）      （保留原样输出与实测指标）          输出标准 scores.json
```

四段职责相互分离：

1. **题面与变量分离**：`bench/tasks/` 只放发给被测方的原始题目；候选差异统一写在 `candidates/*.json`。
2. **执行与采集分离**：`omp` 模式由 `exp/sys/runner_omp.py` 在隔离环境下跑矩阵；`manual` 模式由对应工具链离线运行并写入 `runs/<run-id>/raw/`。
3. **原始输出只读归档**：原始输出留在 `runs/<run-id>/raw/`，编译缓存、临时 worktree 与长轨迹写入 `.work/`（被 `.gitignore` 忽略）。
4. **独立确定性评分**：`bench/scorer.py` 不参与生成阶段，只对照 `bench/rubric.json` 检查门禁并生成统一格式的 `scores.json`。

## 目录结构

```text
exp/
├── README.md        # 总索引与架构说明（本文件）
├── Makefile         # 统一入口（new / list / check / test / run / score）
├── sys/             # 共享管理工具、schema 校验、omp 运行器、模板与单元测试
├── skills/          # 对应 .claude/skills/<name>/ 的技能实验
├── commands/        # 对应 .claude/commands/<name>.md 的命令实验
├── topics/          # 跨模块或探索性专题实验
└── .work/           # 顶层临时缓存目录（被 .gitignore 忽略）
```

每个子实验位于 `exp/<skills|commands|topics>/<slug>/`，包含固定结构：`meta.json`、`README.md`、`bench/{tasks/,rubric.json,scorer.py}`、`candidates/`、`runs/` 与本地 `.work/`。

## 常用命令

```bash
make -C exp help                                                            # 查看命令说明
make -C exp new TYPE=<skills|commands|topics> NAME=<slug> [TARGET=<path>]   # 新建标准子实验
make -C exp list                                                            # 列出全部子实验状态
make -C exp check                                                           # 校验目录结构、meta/rubric/candidate/scores JSON 与 .work 忽略规则
make -C exp test                                                            # 运行 exp/sys 单元测试与全部 scorer.py --self-test
make -C exp run EXP=<cat/name> RUN=<run-id> [DRY_RUN=1] [MODEL=...]         # 用 omp 跑候选×题面矩阵
make -C exp score EXP=<cat/name> RUN=<run-id>                               # 调用独立评分器生成 scores.json
```

## 状态约定

子实验 `meta.json` 中的 `status` 仅允许三个取值：

- `active`：正在进行对照测试或迭代。
- `graduated`：实验结论已采纳并合入目标技能、命令或代码，保留记录备查。
- `archived`：方案放弃或已过时，停止继续运行，仅留作历史对照。

## 当前子实验索引

| 实验路径 | 目标对象 | 状态 | 说明 |
|---|---|---|---|
| `exp/skills/core-spec/` | `.claude/skills/core-spec/SKILL.md` | `active` | 前沿规格形式四维对比（T1–T3 调优题，T4 留出盲测占位） |
| `exp/commands/report/` | `.claude/commands/report.md` | `active` | `/report` 三路盲测（无规则基线 vs 旧版 `clear-explain` vs 新版 `/report`） |
