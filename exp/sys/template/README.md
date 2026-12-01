# 实验：`{{CATEGORY}}/{{NAME}}`

- **目标对象**：`{{TARGET}}`
- **创建时间**：`{{CREATED}}`
- **目的**：说明本实验要验证的核心问题与对照变量。

## 目录结构

- `bench/tasks/`：发给被测方的原始题面（不含评分细则）。
- `bench/rubric.json`：机器可读的指标定义与通过条件。
- `bench/scorer.py`：独立确定性评分脚本（支持 `--run-dir` 与 `--self-test`）。
- `candidates/`：对照候选登记表与变量配置文件（`*.json`）。
- `runs/`：按日期批次归档的原始输出、量化分数与评测报告。
- `.work/`：本地缓存、临时 worktree 与原始轨迹（被 `.gitignore` 忽略）。

## 常用命令

```bash
make -C exp run EXP={{CATEGORY}}/{{NAME}} RUN={{CREATED}}-demo DRY_RUN=1
make -C exp score EXP={{CATEGORY}}/{{NAME}} RUN={{CREATED}}-demo
```
