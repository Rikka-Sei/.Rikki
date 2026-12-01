# `exp/` 标准化实验系统与 `omp` 执行器设计规格

**日期**：2026-12-01  
**范围**：重构仓库根目录 `exp/`，引入 `exp/sys/` 标准模板与校验工具、`exp/Makefile`、基于 `omp v19.3.0` 的矩阵执行器，迁移 `core-spec` 实验，并归档 `/report` 的 6 组盲测对照结果。

---

## 1. 设计目标与全局约束

1. **目录镜像 `.claude/`**：`exp/` 顶层固定分为 `sys/`、`skills/<名>/`、`commands/<名>/`、`topics/<名>/`（按需新建），根目录只保留 `README.md` 与 `Makefile`。
2. **统一子实验结构，不搞例外**：所有子实验必须包含 `meta.json`、`README.md`、`bench/tasks/`、`bench/rubric.json`、`bench/scorer.py`、`candidates/README.md`（及至少一份候选配置 `*.json`）、`runs/README.md`；临时产物统一放该实验的 `.work/`。
3. **对齐主流 AI Bench 4 段解耦架构**：
   - **题面与判分物理隔离**（参照 Terminal-Bench / Harbor）：`bench/tasks/*.md` 只写发给被测方的原始题面，不含评分细则；`bench/scorer.py` 与 `bench/rubric.json` 独立存放，且 `scorer.py` 必须提供 `--self-test` 自检（已知合规样例必过、已知缺陷样例必败）。
   - **矩阵执行与统一评分表**（参照 Promptfoo / Inspect AI）：按 `Candidates × Tasks` 笛卡尔积执行，所有实验的评分结果统一落盘为相同顶层结构的 `runs/<日期>-<批次>/scores.json`。
   - **执行器可插拔**：`exp/sys/runner_omp.py` 默认调用本机 `omp` 生成输出，但 `scorer.py` 只读取 `runs/<批次>/raw/<task>__<candidate>.md`，不依赖 `omp` 进程，离线或其他代理产出的文本均可直接复评。
4. **Git 追踪边界**：文本证据（`runs/<批次>/raw/*.md`、`scores.json`、`report.md`）纳入 Git；编译缓存、临时库、临时 worktree 与原始长轨迹日志统一放入 `.work/`，由根目录 `.gitignore` 中的 `exp/**/.work/` 忽略。
5. **状态与生命周期**：每个子实验通过 `meta.json` 记录 `category`、`name`、`target`、`status`（`active` / `graduated` / `archived`）、`created`。实验结项后原地保留并更新 `status`，不删除历史证据。
6. **技术栈与零依赖约束**：
   - Python 3.10+ 标准库（本机环境 `direnv exec . python3`，实测为 Python 3.14.8，无第三方测试框架，所有单测使用 `unittest`）。
   - GNU Make（仅新增 `exp/Makefile`，不改动仓库根目录 `Makefile`）。
   - 本机 `omp v19.3.0`（`/Users/rikki/.local/bin/omp`），实查 `omp --help` 已确认支持 `-p`、`--mode=json`、`--no-session`、`--no-skills`、`--no-rules`、`--no-context-files`、`--no-extensions`、`--no-lsp`、`--no-title`、`--no-tools`（与 `--tools` 组合时仅放行白名单内置工具且关闭 MCP/LSP/扩展/记忆；单独传入时禁用全部工具）、`--tools`、`--append-system-prompt`、`--skills`、`--model`、`--thinking`、`--cwd`、`--max-time`、`--max-cost`。
7. **文风与提交约束**：
   - 所有中文文档遵循 `.claude/skills/nLsyntax/SKILL.md`（`check.py` 禁用词 0 命中）。
   - 提交严格遵循 `.claude/commands/commit-message.md`（中文 Conventional Commits、不含 AI 标识、检测到本地可用 GPG 私钥时必须通过 `ask_question` 询问是否签名）。
   - 严禁修改或暂存用户工作区中无关的未提交文件（`.claude/skills/ask/*`、`flake.nix`、根目录 `Makefile`、`scripts/`、`templates/`、`tests/`、`trys/`，以及 `README.md` 中不属于本次 `/report` 替换 `clear-explain` 的未提交段落）。

---

## 2. 统一数据协议

### 2.1 `meta.json`
```json
{
  "schema_version": "1.0",
  "category": "commands",
  "name": "report",
  "target": ".claude/commands/report.md",
  "status": "active",
  "created": "2026-12-01"
}
```
允许的 `category`：`skills`、`commands`、`topics`。  
允许的 `status`：`active`、`graduated`、`archived`。  
`category` 与 `name` 必须与目录路径 `exp/<category>/<name>/` 严格一致。

### 2.2 候选配置文件 `candidates/<编号>-<代号>.json`
```json
{
  "id": "02-report-v1",
  "label": "新版 /report 命令",
  "mode": "omp",
  "workspace_mode": "readonly",
  "tools": ["read", "grep", "glob"],
  "system_prompt_append_files": [
    ".claude/commands/report.md",
    ".claude/skills/nLsyntax/SKILL.md"
  ],
  "skills": [],
  "notes": "加载 /report 与 nLsyntax，关闭仓库其余默认规则与技能"
}
```
- `mode`：`omp`（可由 `runner_omp.py` 直接运行）或 `manual`（外部工具链如 Lean/C 手动或自定义脚本运行）。
- `workspace_mode`：`readonly`（只读工具，直接在目标仓库根目录或指定 `--cwd` 运行）或 `worktree`（在 `.work/wt/<run>/<task>__<candidate>` 建临时 `git worktree` 隔离写入，跑完清理）。

### 2.3 统一输出命名与 `scores.json`
- 原始输出文件：`runs/<batch>/raw/<task_id>__<candidate_id>.md`
- 轨迹日志（不进 Git）：`.work/traces/<batch>/<task_id>__<candidate_id>.jsonl`
- `runs/<batch>/scores.json` 顶层字段：
```json
{
  "schema_version": "1.0",
  "experiment": "commands/report",
  "run_id": "2026-12-01-abc-eval",
  "runner": "antigravity-research-subagent",
  "summary": {
    "total_cases": 6,
    "passed_cases": 2
  },
  "results": [
    {
      "task_id": "A-exp-status",
      "candidate_id": "02-report-v1",
      "raw_file": "raw/A-exp-status__02-report-v1.md",
      "gates_passed": true,
      "metrics": {},
      "failed_gates": []
    }
  ]
}
```

---

## 3. `exp/Makefile` 接口

- `make -C exp help`：打印可用命令。
- `make -C exp new TYPE=<skills|commands|topics> NAME=<slug> [TARGET=<path>]`：从 `exp/sys/template/` 生成标准子实验，已存在则拒绝覆盖。
- `make -C exp list`：汇总全部子实验的分类、名称、状态、目标路径与 `runs/` 批次数。
- `make -C exp check`：校验顶层结构、模板完整性、每个子实验必备文件、`meta.json`/`rubric.json`/候选 JSON 合法性、以及 Git 未跟踪任何 `.work/` 路径。
- `make -C exp test`：运行 `exp/sys/tests/` 全部 `unittest` 与所有子实验 `bench/scorer.py --self-test`。
- `make -C exp run EXP=<cat/name> RUN=<run-id> [DRY_RUN=1] [MODEL=...] [MAX_TIME=120] [MAX_COST=0.5]`：调用 `exp/sys/runner_omp.py` 执行矩阵。
- `make -C exp score EXP=<cat/name> RUN=<run-id>`：调用对应子实验的 `bench/scorer.py --run-dir ...` 生成 `scores.json`。
