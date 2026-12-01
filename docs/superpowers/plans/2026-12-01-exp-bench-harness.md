# `exp/` 标准化实验系统与 `omp` 矩阵执行器实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将平铺的 `exp/` 重构为镜像 `.claude/` 的标准化实验系统（`exp/sys/` + `exp/Makefile` + `omp` 矩阵执行器），迁移 `core-spec` 实验，归档并量化评分 `/report` 的 6 组盲测对照结果，最后完成全量校验与安全中文提交。

**Architecture:** 遵循主流 AI Bench（Inspect AI / Promptfoo / Terminal-Bench Harbor）的 4 段解耦架构：题面（`bench/tasks/*.md`）与评分器（`bench/scorer.py` + `bench/rubric.json`）物理隔离；执行层 `exp/sys/runner_omp.py` 按 `Candidates × Tasks` 矩阵驱动本机 `omp v19.3.0`（支持零污染控制变量、只读锁权与临时 `git worktree` 隔离）；评分器只读取 `runs/<batch>/raw/*.md`，输出统一结构的 `scores.json`，与执行器完全解耦。

**Tech Stack:** Python 3.14.8 标准库（通过 `direnv exec . python3` 运行，零第三方依赖）、`unittest`、GNU Make（`exp/Makefile`）、Git、`omp v19.3.0`（`/Users/rikki/.local/bin/omp`）、仓库内置 `.claude/skills/nLsyntax/scripts/check.py`。

**Spec:** [2026-12-01-exp-bench-harness-design.md](file:///Users/rikki/WorkSpace/Dev/Rikki-/docs/superpowers/specs/2026-12-01-exp-bench-harness-design.md)

## Global Constraints

- **Python 运行方式**：本机 `/usr/bin/python3` 为 Apple 占位程序，所有 Python 命令必须使用 `direnv exec . python3`（或 `exp/Makefile` 中默认 `PYTHON ?= python3` 在 `direnv exec . make -C exp ...` 下执行），严禁引入非标准库依赖（无 `pytest`、无 `pyyaml`）。
- **目录镜像约束**：`exp/` 顶层只允许 `README.md`、`Makefile`、`sys/`、`skills/`、`commands/`、`topics/`（及被忽略的 `.work/`）。
- **强制统一结构**：每个子实验 `exp/<category>/<name>/` 必须包含 `meta.json`、`README.md`、`bench/tasks/*.md`、`bench/rubric.json`、`bench/scorer.py`（支持 `--run-dir` 和 `--self-test`）、`candidates/README.md`（及至少一个 `*.json`）、`runs/README.md`。
- **Git 追踪边界**：根目录 `.gitignore` 使用 `exp/**/.work/`；文本证据（`runs/<batch>/raw/*.md`、`scores.json`、`report.md`）入 Git；长轨迹日志、临时拼接提示词、临时 worktree、编译缓存一律进 `.work/`。
- **文风约束**：所有新建/修改中文文档须经 `.claude/skills/nLsyntax/scripts/check.py` 检查，禁用词命中数必须为 `0`。
- **工作区隔离与提交约束**：严禁改动或暂存用户工作区无关未提交文件（`.claude/skills/ask/*`、`flake.nix`、根目录 `Makefile`、`scripts/`、`templates/`、`tests/`、`trys/`，以及 `README.md` 中用户未提交的 `## 一键初始化` 等段落）。所有提交必须按 `.claude/commands/commit-message.md` 执行（中文 Conventional Commits、不含 AI 标识、检测到本地可用 GPG 私钥时必须通过 `ask_question` 询问是否签名）。

---

## File Structure

| 路径 | 职责 |
|---|---|
| `.gitignore` | 将 `exp/.work/` 改为 `exp/**/.work/`，忽略所有层级的 `.work/` |
| `exp/Makefile` | `exp/` 独立命令入口：`help`、`new`、`list`、`check`、`test`、`run`、`score` |
| `exp/README.md` | 实验系统总索引、架构图、目录规范与常用命令说明 |
| `exp/sys/__init__.py` | 包标记文件 |
| `exp/sys/schema.py` | 统一常量、目录与 JSON 校验逻辑（`meta.json`、`rubric.json`、候选 JSON、`scores.json`、Git `.work/` 检查） |
| `exp/sys/exp.py` | CLI 工具：`new`（从模板生成）、`list`（汇总状态）、`check`（全库校验）、`test-scorers`（跑全部评分器自检） |
| `exp/sys/runner_omp.py` | `omp v19.3.0` 矩阵执行器：隔离参数、拼接提示词、worktree 隔离、`--dry-run`、JSONL 文本提取 |
| `exp/sys/template/**` | 标准子实验模板（含带 `--self-test` 的 `scorer.py` 与 `00-baseline.json`） |
| `exp/sys/tests/test_exp.py` | `schema.py`、`exp.py`、`exp/Makefile` 离线 `unittest` 单测 |
| `exp/sys/tests/test_runner_omp.py` | `runner_omp.py` 离线 `unittest` 单测（用假 `omp` 脚本 stub，不调真实 API） |
| `exp/skills/core-spec/**` | 迁移原平铺 `exp/` 内容并升级为标准四件套 + `meta.json` + `scorer.py` |
| `exp/commands/report/**` | `/report` 有效性实验：冻结双题面、三路候选、独立评分器、6 组盲测原始输出与量化报告 |

---

### Task 1: 搭建 `exp/sys/schema.py`、`exp/sys/exp.py`、标准模板、`exp/Makefile` 与 `.gitignore`

**Files:**
- Modify: `.gitignore:1-5`
- Create: `exp/sys/__init__.py`
- Create: `exp/sys/schema.py`
- Create: `exp/sys/exp.py`
- Create: `exp/sys/template/meta.json`
- Create: `exp/sys/template/README.md`
- Create: `exp/sys/template/bench/tasks/T1-example.md`
- Create: `exp/sys/template/bench/rubric.json`
- Create: `exp/sys/template/bench/scorer.py`
- Create: `exp/sys/template/candidates/README.md`
- Create: `exp/sys/template/candidates/00-baseline.json`
- Create: `exp/sys/template/runs/README.md`
- Create: `exp/Makefile`
- Test: `exp/sys/tests/test_exp.py`

**Interfaces:**
- Consumes: 无（基础任务）
- Produces:
  - `exp.sys.schema`:
    - `ALLOWED_TOP_LEVEL: frozenset[str]`
    - `ALLOWED_CATEGORIES: tuple[str, ...]`
    - `ALLOWED_STATUSES: frozenset[str]`
    - `ALLOWED_CANDIDATE_MODES: frozenset[str]`
    - `ALLOWED_WORKSPACE_MODES: frozenset[str]`
    - `validate_meta(data: object, expected_category: str, expected_name: str) -> list[str]`
    - `validate_rubric(data: object) -> list[str]`
    - `validate_candidate(data: object, expected_stem: str) -> list[str]`
    - `validate_scores(data: object) -> list[str]`
    - `validate_subexp(exp_dir: Path, category: str, name: str) -> list[str]`
    - `validate_exp_root(exp_root: Path, check_git: bool = True) -> list[str]`
    - `discover_experiments(exp_root: Path) -> list[dict[str, object]]`
  - `exp.sys.exp`:
    - `create_experiment(exp_root: Path, category: str, name: str, target: str = "", created: str | None = None) -> Path`
    - CLI: `python3 exp/sys/exp.py {new,list,check,test-scorers}`
  - `exp/Makefile`: `help`, `new`, `list`, `check`, `test`, `run`, `score`

- [ ] **Step 1: 编写失败单测 `exp/sys/tests/test_exp.py`**

```python
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
EXP_SYS = REPO_ROOT / "exp" / "sys"
if str(EXP_SYS) not in sys.path:
    sys.path.insert(0, str(EXP_SYS))

import exp as exp_cli  # noqa: E402
import schema  # noqa: E402


class TestExpSystem(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="exp-sys-test-"))
        self.exp_root = self.tmp / "exp"
        self.exp_root.mkdir()
        (self.exp_root / "README.md").write_text("# exp\n", encoding="utf-8")
        (self.exp_root / "Makefile").write_text("help:\n\t@true\n", encoding="utf-8")
        shutil.copytree(EXP_SYS / "template", self.exp_root / "sys" / "template")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp)

    def test_new_creates_valid_experiment_and_passes_check(self) -> None:
        created = exp_cli.create_experiment(
            self.exp_root,
            category="commands",
            name="demo-cmd",
            target=".claude/commands/demo-cmd.md",
            created="2026-12-01",
        )
        self.assertTrue((created / "meta.json").is_file())
        self.assertTrue((created / "bench" / "scorer.py").is_file())
        self.assertTrue((created / "bench" / "tasks" / "T1-example.md").is_file())
        self.assertTrue((created / "candidates" / "00-baseline.json").is_file())

        errors = schema.validate_exp_root(self.exp_root, check_git=False)
        self.assertEqual(errors, [])

        items = schema.discover_experiments(self.exp_root)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["id"], "commands/demo-cmd")
        self.assertEqual(items[0]["status"], "active")

    def test_new_refuses_duplicate_or_bad_category_or_bad_name(self) -> None:
        exp_cli.create_experiment(self.exp_root, "skills", "alpha", created="2026-12-01")
        with self.assertRaises(FileExistsError):
            exp_cli.create_experiment(self.exp_root, "skills", "alpha", created="2026-12-01")
        with self.assertRaises(ValueError):
            exp_cli.create_experiment(self.exp_root, "invalid", "alpha")
        with self.assertRaises(ValueError):
            exp_cli.create_experiment(self.exp_root, "skills", "Bad_Name")

    def test_check_catches_unexpected_top_dir_and_bad_meta_status(self) -> None:
        created = exp_cli.create_experiment(self.exp_root, "topics", "bench-a", created="2026-12-01")
        (self.exp_root / "stray_dir").mkdir()
        meta_path = created / "meta.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        meta["status"] = "unknown"
        meta_path.write_text(json.dumps(meta), encoding="utf-8")

        errors = schema.validate_exp_root(self.exp_root, check_git=False)
        joined = "\n".join(errors)
        self.assertIn("stray_dir", joined)
        self.assertIn("status", joined)

    def test_check_catches_missing_task_and_bad_scores(self) -> None:
        created = exp_cli.create_experiment(self.exp_root, "commands", "demo-b", created="2026-12-01")
        (created / "bench" / "tasks" / "T1-example.md").unlink()
        bad_run = created / "runs" / "2026-12-01-bad"
        bad_run.mkdir(parents=True)
        (bad_run / "scores.json").write_text('{"schema_version": "1.0"}', encoding="utf-8")

        errors = schema.validate_exp_root(self.exp_root, check_git=False)
        joined = "\n".join(errors)
        self.assertIn("bench/tasks", joined)
        self.assertIn("scores.json", joined)

    def test_template_scorer_self_test_passes(self) -> None:
        created = exp_cli.create_experiment(self.exp_root, "commands", "demo-c", created="2026-12-01")
        proc = subprocess.run(
            [sys.executable, str(created / "bench" / "scorer.py"), "--self-test"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: 运行测试确认失败**

Run: `direnv exec . python3 -m unittest exp/sys/tests/test_exp.py -v`  
Expected: FAIL（`ModuleNotFoundError: No module named 'exp'`）

- [ ] **Step 3: 更新 `.gitignore` 为 `exp/**/.work/`**

修改 `.gitignore` 第 3 行：将 `exp/.work/` 改为 `exp/**/.work/`。

- [ ] **Step 4: 创建 `exp/sys/__init__.py` 和 `exp/sys/schema.py`**

`exp/sys/__init__.py` 为空文件（单行注释 `# exp/sys package`）。

`exp/sys/schema.py` 完整代码：

```python
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

ALLOWED_TOP_LEVEL: frozenset[str] = frozenset(
    {"README.md", "Makefile", "sys", "skills", "commands", "topics", ".work", ".DS_Store"}
)
ALLOWED_CATEGORIES: tuple[str, ...] = ("skills", "commands", "topics")
ALLOWED_STATUSES: frozenset[str] = frozenset({"active", "graduated", "archived"})
ALLOWED_CANDIDATE_MODES: frozenset[str] = frozenset({"omp", "manual"})
ALLOWED_WORKSPACE_MODES: frozenset[str] = frozenset({"readonly", "worktree"})
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

REQUIRED_SUBEXP_FILES: tuple[str, ...] = (
    "meta.json",
    "README.md",
    "bench/rubric.json",
    "bench/scorer.py",
    "candidates/README.md",
    "runs/README.md",
)

REQUIRED_TEMPLATE_FILES: tuple[str, ...] = (
    "meta.json",
    "README.md",
    "bench/tasks/T1-example.md",
    "bench/rubric.json",
    "bench/scorer.py",
    "candidates/README.md",
    "candidates/00-baseline.json",
    "runs/README.md",
)


def _load_json(path: Path) -> tuple[object | None, str | None]:
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except (OSError, json.JSONDecodeError) as exc:
        return None, f"{path}: JSON 解析失败: {exc}"


def validate_meta(data: object, expected_category: str, expected_name: str) -> list[str]:
    errors: list[str] = []
    if not isinstance(data, dict):
        return ["meta.json 必须是 JSON 对象"]
    required = ("schema_version", "category", "name", "target", "status", "created")
    for key in required:
        if key not in data:
            errors.append(f"meta.json 缺少字段: {key}")
    if errors:
        return errors
    if data["schema_version"] != "1.0":
        errors.append(f"meta.json schema_version 须为 '1.0'，实际为 {data['schema_version']!r}")
    if data["category"] != expected_category:
        errors.append(f"meta.json category={data['category']!r} 与目录 {expected_category!r} 不一致")
    if data["name"] != expected_name:
        errors.append(f"meta.json name={data['name']!r} 与目录 {expected_name!r} 不一致")
    if not isinstance(data["target"], str):
        errors.append("meta.json target 必须是字符串")
    if data["status"] not in ALLOWED_STATUSES:
        errors.append(f"meta.json status={data['status']!r} 不在允许列表 {sorted(ALLOWED_STATUSES)} 内")
    if not isinstance(data["created"], str) or not DATE_RE.match(data["created"]):
        errors.append(f"meta.json created={data['created']!r} 须为 YYYY-MM-DD")
    return errors


def validate_rubric(data: object) -> list[str]:
    errors: list[str] = []
    if not isinstance(data, dict):
        return ["bench/rubric.json 必须是 JSON 对象"]
    if not isinstance(data.get("schema_version"), str) or not data["schema_version"]:
        errors.append("bench/rubric.json 缺少非空 schema_version")
    dims = data.get("dimensions")
    if not isinstance(dims, list) or len(dims) == 0:
        errors.append("bench/rubric.json 必须包含非空 dimensions 列表")
    return errors


def validate_candidate(data: object, expected_stem: str) -> list[str]:
    errors: list[str] = []
    if not isinstance(data, dict):
        return [f"candidates/{expected_stem}.json 必须是 JSON 对象"]
    for key in ("id", "label", "mode"):
        if not isinstance(data.get(key), str) or not data[key]:
            errors.append(f"candidates/{expected_stem}.json 缺少非空字符串字段: {key}")
    if data.get("id") != expected_stem:
        errors.append(f"candidates/{expected_stem}.json id={data.get('id')!r} 与文件名不一致")
    mode = data.get("mode")
    if mode not in ALLOWED_CANDIDATE_MODES:
        errors.append(f"candidates/{expected_stem}.json mode={mode!r} 须为 omp 或 manual")
    if mode == "omp":
        ws = data.get("workspace_mode", "readonly")
        if ws not in ALLOWED_WORKSPACE_MODES:
            errors.append(f"candidates/{expected_stem}.json workspace_mode={ws!r} 非法")
        tools = data.get("tools", [])
        if not isinstance(tools, list) or not all(isinstance(t, str) and t for t in tools):
            errors.append(f"candidates/{expected_stem}.json tools 须为字符串数组")
        append_files = data.get("system_prompt_append_files", [])
        if not isinstance(append_files, list) or not all(isinstance(f, str) and f for f in append_files):
            errors.append(f"candidates/{expected_stem}.json system_prompt_append_files 须为字符串数组")
        skills = data.get("skills", [])
        if not isinstance(skills, list) or not all(isinstance(s, str) and s for s in skills):
            errors.append(f"candidates/{expected_stem}.json skills 须为字符串数组")
    return errors


def validate_scores(data: object) -> list[str]:
    errors: list[str] = []
    if not isinstance(data, dict):
        return ["scores.json 必须是 JSON 对象"]
    for key in ("schema_version", "experiment", "run_id", "runner", "summary", "results"):
        if key not in data:
            errors.append(f"scores.json 缺少字段: {key}")
    if errors:
        return errors
    if not isinstance(data["summary"], dict):
        errors.append("scores.json summary 必须是对象")
    else:
        for k in ("total_cases", "passed_cases"):
            if not isinstance(data["summary"].get(k), int):
                errors.append(f"scores.json summary.{k} 必须是整数")
    if not isinstance(data["results"], list):
        errors.append("scores.json results 必须是数组")
    else:
        for idx, item in enumerate(data["results"]):
            if not isinstance(item, dict):
                errors.append(f"scores.json results[{idx}] 必须是对象")
                continue
            for rk in ("task_id", "candidate_id", "raw_file", "gates_passed", "metrics", "failed_gates"):
                if rk not in item:
                    errors.append(f"scores.json results[{idx}] 缺少字段: {rk}")
    return errors


def validate_subexp(exp_dir: Path, category: str, name: str) -> list[str]:
    errors: list[str] = []
    prefix = f"{category}/{name}"
    if not SLUG_RE.match(name):
        errors.append(f"{prefix}: 目录名须匹配 {SLUG_RE.pattern}")
    for rel in REQUIRED_SUBEXP_FILES:
        if not (exp_dir / rel).is_file():
            errors.append(f"{prefix}: 缺少必需文件 {rel}")

    tasks_dir = exp_dir / "bench" / "tasks"
    if not tasks_dir.is_dir():
        errors.append(f"{prefix}: 缺少目录 bench/tasks/")
    else:
        task_files = sorted(p for p in tasks_dir.glob("*.md") if p.is_file())
        if not task_files:
            errors.append(f"{prefix}: bench/tasks/ 下至少需要 1 个 .md 题面文件")

    meta_path = exp_dir / "meta.json"
    if meta_path.is_file():
        data, err = _load_json(meta_path)
        if err:
            errors.append(f"{prefix}: {err}")
        else:
            errors.extend(f"{prefix}: {e}" for e in validate_meta(data, category, name))

    rubric_path = exp_dir / "bench" / "rubric.json"
    if rubric_path.is_file():
        data, err = _load_json(rubric_path)
        if err:
            errors.append(f"{prefix}: {err}")
        else:
            errors.extend(f"{prefix}: {e}" for e in validate_rubric(data))

    cand_dir = exp_dir / "candidates"
    if cand_dir.is_dir():
        cand_files = sorted(p for p in cand_dir.glob("*.json") if p.is_file())
        if not cand_files:
            errors.append(f"{prefix}: candidates/ 下至少需要 1 个候选配置 *.json")
        for cf in cand_files:
            data, err = _load_json(cf)
            if err:
                errors.append(f"{prefix}: {err}")
            else:
                errors.extend(f"{prefix}: {e}" for e in validate_candidate(data, cf.stem))

    runs_dir = exp_dir / "runs"
    if runs_dir.is_dir():
        for run_child in sorted(runs_dir.iterdir()):
            if run_child.is_dir():
                scores_path = run_child / "scores.json"
                if scores_path.is_file():
                    data, err = _load_json(scores_path)
                    if err:
                        errors.append(f"{prefix}/runs/{run_child.name}: {err}")
                    else:
                        errors.extend(
                            f"{prefix}/runs/{run_child.name}: {e}" for e in validate_scores(data)
                        )
    return errors


def discover_experiments(exp_root: Path) -> list[dict[str, object]]:
    found: list[dict[str, object]] = []
    for cat in ALLOWED_CATEGORIES:
        cat_dir = exp_root / cat
        if not cat_dir.is_dir():
            continue
        for sub in sorted(cat_dir.iterdir()):
            if not sub.is_dir() or sub.name.startswith("."):
                continue
            meta_path = sub / "meta.json"
            meta: dict[str, object] = {}
            if meta_path.is_file():
                data, err = _load_json(meta_path)
                if err is None and isinstance(data, dict):
                    meta = data
            runs_dir = sub / "runs"
            run_count = (
                sum(1 for p in runs_dir.iterdir() if p.is_dir() and not p.name.startswith("."))
                if runs_dir.is_dir()
                else 0
            )
            found.append(
                {
                    "id": f"{cat}/{sub.name}",
                    "category": cat,
                    "name": sub.name,
                    "status": meta.get("status", "INVALID"),
                    "target": meta.get("target", ""),
                    "created": meta.get("created", ""),
                    "runs": run_count,
                    "path": sub,
                }
            )
    return found


def _check_git_no_tracked_work(exp_root: Path) -> list[str]:
    proc = subprocess.run(
        ["git", "-C", str(exp_root.parent), "ls-files", "--", "exp"],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return []
    bad = [line for line in proc.stdout.splitlines() if "/.work/" in f"/{line}/"]
    return [f"Git 不得跟踪临时目录文件: {p}" for p in bad]


def validate_exp_root(exp_root: Path, check_git: bool = True) -> list[str]:
    errors: list[str] = []
    if not exp_root.is_dir():
        return [f"目录不存在: {exp_root}"]
    for req in ("README.md", "Makefile"):
        if not (exp_root / req).is_file():
            errors.append(f"exp/ 根目录缺少必需文件: {req}")
    for child in sorted(exp_root.iterdir()):
        if child.name not in ALLOWED_TOP_LEVEL:
            errors.append(f"exp/ 顶层存在未允许的条目: {child.name}")

    tpl_dir = exp_root / "sys" / "template"
    if not tpl_dir.is_dir():
        errors.append("缺少模板目录: exp/sys/template/")
    else:
        for rel in REQUIRED_TEMPLATE_FILES:
            if not (tpl_dir / rel).is_file():
                errors.append(f"模板缺少必需文件: exp/sys/template/{rel}")

    for cat in ALLOWED_CATEGORIES:
        cat_dir = exp_root / cat
        if not cat_dir.is_dir():
            continue
        for sub in sorted(cat_dir.iterdir()):
            if sub.name == ".DS_Store":
                continue
            if not sub.is_dir():
                errors.append(f"exp/{cat}/ 下不允许散落文件: {sub.name}")
                continue
            errors.extend(validate_subexp(sub, cat, sub.name))

    if check_git:
        errors.extend(_check_git_no_tracked_work(exp_root))
    return errors
```

- [ ] **Step 5: 创建 `exp/sys/exp.py`**

```python
#!/usr/bin/env python3
from __future__ import annotations

import argparse
import datetime as dt
import subprocess
import sys
from pathlib import Path

SYS_DIR = Path(__file__).resolve().parent
if str(SYS_DIR) not in sys.path:
    sys.path.insert(0, str(SYS_DIR))

import schema  # noqa: E402


def _default_target(category: str, name: str) -> str:
    if category == "skills":
        return f".claude/skills/{name}/SKILL.md"
    if category == "commands":
        return f".claude/commands/{name}.md"
    return ""


def create_experiment(
    exp_root: Path,
    category: str,
    name: str,
    target: str = "",
    created: str | None = None,
) -> Path:
    if category not in schema.ALLOWED_CATEGORIES:
        raise ValueError(f"分类必须为 {schema.ALLOWED_CATEGORIES} 之一，实际收到: {category!r}")
    if not schema.SLUG_RE.match(name):
        raise ValueError(f"实验名须为小写字母/数字/连字符（如 report、core-spec），实际收到: {name!r}")

    dest = exp_root / category / name
    if dest.exists():
        raise FileExistsError(f"实验目录已存在，拒绝覆盖: {dest}")

    tpl_root = exp_root / "sys" / "template"
    if not tpl_root.is_dir():
        raise FileNotFoundError(f"找不到模板目录: {tpl_root}")

    resolved_target = target if target else _default_target(category, name)
    resolved_date = created or dt.date.today().isoformat()
    replacements = {
        "{{CATEGORY}}": category,
        "{{NAME}}": name,
        "{{TARGET}}": resolved_target,
        "{{CREATED}}": resolved_date,
    }

    for src in sorted(tpl_root.rglob("*")):
        if any(part in {"__pycache__", ".DS_Store"} for part in src.parts) or src.suffix == ".pyc":
            continue
        rel = src.relative_to(tpl_root)
        out = dest / rel
        if src.is_dir():
            out.mkdir(parents=True, exist_ok=True)
            continue
        out.parent.mkdir(parents=True, exist_ok=True)
        text = src.read_text(encoding="utf-8")
        for key, value in replacements.items():
            text = text.replace(key, value)
        out.write_text(text, encoding="utf-8")

    return dest


def cmd_new(args: argparse.Namespace) -> int:
    try:
        dest = create_experiment(
            exp_root=Path(args.exp_root).resolve(),
            category=args.category,
            name=args.name,
            target=args.target or "",
            created=args.created,
        )
    except (ValueError, FileExistsError, FileNotFoundError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(f"CREATED: {dest}")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    exp_root = Path(args.exp_root).resolve()
    items = schema.discover_experiments(exp_root)
    if not items:
        print("（当前没有已登记的子实验）")
        return 0
    print(f"{'EXPERIMENT':<26} {'STATUS':<10} {'RUNS':<5} {'CREATED':<12} TARGET")
    print("-" * 80)
    for it in items:
        print(
            f"{str(it['id']):<26} {str(it['status']):<10} "
            f"{int(it['runs']):<5} {str(it['created']):<12} {it['target']}"
        )
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    exp_root = Path(args.exp_root).resolve()
    errors = schema.validate_exp_root(exp_root, check_git=not args.no_git)
    if errors:
        print(f"CHECK FAILED ({len(errors)} issues):", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    items = schema.discover_experiments(exp_root)
    print(f"CHECK PASSED: {len(items)} experiments verified.")
    return 0


def cmd_test_scorers(args: argparse.Namespace) -> int:
    exp_root = Path(args.exp_root).resolve()
    scorers: list[Path] = []
    tpl_scorer = exp_root / "sys" / "template" / "bench" / "scorer.py"
    if tpl_scorer.is_file():
        scorers.append(tpl_scorer)
    for it in schema.discover_experiments(exp_root):
        sc = Path(it["path"]) / "bench" / "scorer.py"
        if sc.is_file():
            scorers.append(sc)
    failed = 0
    for sc in scorers:
        proc = subprocess.run([sys.executable, str(sc), "--self-test"], capture_output=True, text=True)
        rel = sc.relative_to(exp_root)
        if proc.returncode == 0:
            print(f"PASS: {rel}")
        else:
            failed += 1
            print(f"FAIL: {rel}\n{proc.stdout}{proc.stderr}", file=sys.stderr)
    return 1 if failed else 0


def build_parser() -> argparse.ArgumentParser:
    default_root = str(SYS_DIR.parent)
    parser = argparse.ArgumentParser(description="exp/ 标准实验目录管理工具")
    parser.add_argument("--exp-root", default=default_root, help="exp 根目录路径")
    sub = parser.add_subparsers(dest="command", required=True)

    p_new = sub.add_parser("new", help="从模板创建标准子实验")
    p_new.add_argument("category", choices=schema.ALLOWED_CATEGORIES)
    p_new.add_argument("name", help="实验短名（小写字母、数字、连字符）")
    p_new.add_argument("--target", default="", help="对应仓库目标路径")
    p_new.add_argument("--created", default=None, help="创建日期 YYYY-MM-DD")
    p_new.set_defaults(func=cmd_new)

    p_list = sub.add_parser("list", help="列出全部子实验状态")
    p_list.set_defaults(func=cmd_list)

    p_check = sub.add_parser("check", help="校验 exp 目录与所有子实验结构")
    p_check.add_argument("--no-git", action="store_true", help="跳过 git ls-files .work 检查")
    p_check.set_defaults(func=cmd_check)

    p_ts = sub.add_parser("test-scorers", help="执行模板及全部子实验 scorer.py --self-test")
    p_ts.set_defaults(func=cmd_test_scorers)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 6: 创建 `exp/sys/template/` 全部模板文件**

1. `exp/sys/template/meta.json`:
```json
{
  "schema_version": "1.0",
  "category": "{{CATEGORY}}",
  "name": "{{NAME}}",
  "target": "{{TARGET}}",
  "status": "active",
  "created": "{{CREATED}}"
}
```

2. `exp/sys/template/README.md`:
```markdown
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
```

3. `exp/sys/template/bench/tasks/T1-example.md`:
```markdown
# T1 示例题面

请在此写明发给被测方的具体任务说明与输入文件路径。不要在此写入评分正则或通过门槛。
```

4. `exp/sys/template/bench/rubric.json`:
```json
{
  "schema_version": "1.0",
  "description": "{{CATEGORY}}/{{NAME}} 量化评分表",
  "dimensions": [
    {
      "id": "basic_non_empty",
      "name": "基础有效输出",
      "goal": "产出非空且超过最小长度的有效回答。",
      "hard_gates": {
        "min_non_empty_lines": 1
      }
    }
  ]
}
```

5. `exp/sys/template/bench/scorer.py`:
```python
#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

EXP_DIR = Path(__file__).resolve().parents[1]


def score_text(text: str, rubric: dict) -> tuple[bool, dict, list[str]]:
    non_empty = [line for line in text.splitlines() if line.strip()]
    min_lines = int(rubric["dimensions"][0]["hard_gates"]["min_non_empty_lines"])
    failed: list[str] = []
    if len(non_empty) < min_lines:
        failed.append(f"min_non_empty_lines<{min_lines}")
    metrics = {"non_empty_lines": len(non_empty), "chars": len(text)}
    return len(failed) == 0, metrics, failed


def score_run(run_dir: Path) -> dict:
    rubric = json.loads((EXP_DIR / "bench" / "rubric.json").read_text(encoding="utf-8"))
    raw_dir = run_dir / "raw"
    if not raw_dir.is_dir():
        raise FileNotFoundError(f"缺少原始输出目录: {raw_dir}")
    results = []
    for raw_file in sorted(raw_dir.glob("*.md")):
        if "__" not in raw_file.stem:
            continue
        task_id, candidate_id = raw_file.stem.split("__", 1)
        passed, metrics, failed = score_text(raw_file.read_text(encoding="utf-8"), rubric)
        results.append(
            {
                "task_id": task_id,
                "candidate_id": candidate_id,
                "raw_file": f"raw/{raw_file.name}",
                "gates_passed": passed,
                "metrics": metrics,
                "failed_gates": failed,
            }
        )
    if not results:
        raise ValueError(f"目录 {raw_dir} 下未找到任何 <task>__<candidate>.md 原始输出")
    out = {
        "schema_version": "1.0",
        "experiment": f"{EXP_DIR.parent.name}/{EXP_DIR.name}",
        "run_id": run_dir.name,
        "runner": "external-or-omp",
        "summary": {
            "total_cases": len(results),
            "passed_cases": sum(1 for r in results if r["gates_passed"]),
        },
        "results": results,
    }
    (run_dir / "scores.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return out


def self_test() -> int:
    rubric = json.loads((EXP_DIR / "bench" / "rubric.json").read_text(encoding="utf-8"))
    ok_good, _, _ = score_text("有效输出行\n", rubric)
    ok_bad, _, failed_bad = score_text("   \n", rubric)
    if not ok_good or ok_bad or not failed_bad:
        print("SELF-TEST FAILED", file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory() as td:
        rd = Path(td)
        (rd / "raw").mkdir()
        (rd / "raw" / "T1-example__00-baseline.md").write_text("ok\n", encoding="utf-8")
        res = score_run(rd)
        if res["summary"]["passed_cases"] != 1:
            print("SELF-TEST RUN FAILED", file=sys.stderr)
            return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="独立评分脚本")
    parser.add_argument("--run-dir", help="待评分的 runs/<run-id> 目录")
    parser.add_argument("--self-test", action="store_true", help="运行已知好/坏样例自检")
    args = parser.parse_args()
    if args.self_test:
        return self_test()
    if not args.run_dir:
        parser.error("需要传入 --run-dir 或 --self-test")
    out = score_run(Path(args.run_dir).resolve())
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

6. `exp/sys/template/candidates/README.md`:
```markdown
# 候选方案登记表（`{{CATEGORY}}/{{NAME}}`）

| 编号 | 名称 | 执行模式 | 说明 |
|---|---|---|---|
| `00-baseline` | 零规则对照组 | `omp` | 关闭仓库默认规则与技能的纯净对照 |
```

7. `exp/sys/template/candidates/00-baseline.json`:
```json
{
  "id": "00-baseline",
  "label": "零规则对照组",
  "mode": "omp",
  "workspace_mode": "readonly",
  "tools": ["read", "grep", "glob"],
  "system_prompt_append_files": [],
  "skills": [],
  "notes": "不加载任何规则或技能，作为对照基线"
}
```

8. `exp/sys/template/runs/README.md`:
```markdown
# 运行记录说明（`{{CATEGORY}}/{{NAME}}`）

每轮实验按 `runs/YYYY-MM-DD-<批次名>/` 建目录，保存：

- `raw/<task_id>__<candidate_id>.md`：各组原始输出文本。
- `scores.json`：由 `bench/scorer.py` 生成的统一格式打分文件。
- `report.md`：本轮命令、退出码、对比结果与诚实边界说明。

重型缓存与原始长轨迹统一存放在 `../.work/`，不提交进 Git。
```

- [ ] **Step 7: 创建 `exp/Makefile`**

```makefile
PYTHON ?= python3
TYPE ?=
NAME ?=
TARGET ?=
EXP ?=
RUN ?=
MODEL ?=
THINKING ?=
MAX_TIME ?= 180
MAX_COST ?= 1.0
DRY_RUN ?= 0
.DEFAULT_GOAL := help

.PHONY: help new list check test run score

help:
	@printf '%s\n' \
		'make -C exp new TYPE=<skills|commands|topics> NAME=<slug> [TARGET=<path>]  新建标准子实验' \
		'make -C exp list                                                           列出所有子实验状态' \
		'make -C exp check                                                          校验目录结构与 JSON 合法性' \
		'make -C exp test                                                           运行 sys 单测与全部评分器自检' \
		'make -C exp run EXP=<cat/name> RUN=<run-id> [DRY_RUN=1] [MODEL=...]        用 omp 跑候选×题面矩阵' \
		'make -C exp score EXP=<cat/name> RUN=<run-id>                              运行独立评分器生成 scores.json'

new:
	@test -n "$(TYPE)" && test -n "$(NAME)" || { printf '%s\n' '用法: make -C exp new TYPE=<skills|commands|topics> NAME=<slug> [TARGET=<path>]' >&2; exit 1; }
	$(PYTHON) sys/exp.py new "$(TYPE)" "$(NAME)" $(if $(TARGET),--target "$(TARGET)",)

list:
	$(PYTHON) sys/exp.py list

check:
	$(PYTHON) sys/exp.py check

test:
	$(PYTHON) -m unittest discover -s sys/tests -v
	$(PYTHON) sys/exp.py test-scorers

run:
	@test -n "$(EXP)" && test -n "$(RUN)" || { printf '%s\n' '用法: make -C exp run EXP=<cat/name> RUN=<run-id> [DRY_RUN=1]' >&2; exit 1; }
	$(PYTHON) sys/runner_omp.py --exp "$(EXP)" --run-id "$(RUN)" \
		$(if $(MODEL),--model "$(MODEL)",) \
		$(if $(THINKING),--thinking "$(THINKING)",) \
		--max-time "$(MAX_TIME)" --max-cost "$(MAX_COST)" \
		$(if $(filter 1 true yes,$(DRY_RUN)),--dry-run,)

score:
	@test -n "$(EXP)" && test -n "$(RUN)" || { printf '%s\n' '用法: make -C exp score EXP=<cat/name> RUN=<run-id>' >&2; exit 1; }
	$(PYTHON) "$(EXP)/bench/scorer.py" --run-dir "$(EXP)/runs/$(RUN)"
```

- [ ] **Step 8: 运行测试确认通过**

Run: `direnv exec . python3 -m unittest exp/sys/tests/test_exp.py -v`  
Expected: PASS（全部 5 个测试通过）

---

### Task 2: 实现 `omp v19.3.0` 矩阵执行器 `exp/sys/runner_omp.py` 及离线单测

**Files:**
- Create: `exp/sys/runner_omp.py`
- Test: `exp/sys/tests/test_runner_omp.py`

**Interfaces:**
- Consumes: `exp/sys/schema.py`（`validate_candidate`）
- Produces:
  - `exp.sys.runner_omp`:
    - `load_tasks(exp_dir: Path, only_tasks: list[str] | None = None) -> list[tuple[str, Path]]`
    - `load_candidates(exp_dir: Path, only_ids: list[str] | None = None) -> list[dict[str, object]]`
    - `extract_assistant_text(stdout: str, output_mode: str) -> str`
    - `build_omp_command(omp_bin: str, candidate: dict[str, object], task_prompt: str, repo_root: Path, cwd: Path, prompt_file: Path | None, model: str | None, thinking: str | None, max_time: str | None, max_cost: str | None, output_mode: str) -> list[str]`
    - `run_matrix(exp_dir: Path, run_id: str, repo_root: Path, omp_bin: str = "omp", model: str | None = None, thinking: str | None = None, max_time: str | None = "180", max_cost: str | None = "1.0", output_mode: str = "json", dry_run: bool = False, only_candidates: list[str] | None = None, only_tasks: list[str] | None = None) -> dict[str, object]`

- [ ] **Step 1: 编写失败单测 `exp/sys/tests/test_runner_omp.py`**

```python
from __future__ import annotations

import json
import os
import shutil
import stat
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
EXP_SYS = REPO_ROOT / "exp" / "sys"
if str(EXP_SYS) not in sys.path:
    sys.path.insert(0, str(EXP_SYS))

import exp as exp_cli  # noqa: E402
import runner_omp  # noqa: E402


class TestRunnerOmp(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="exp-runner-test-"))
        self.repo_root = self.tmp / "repo"
        self.repo_root.mkdir()
        (self.repo_root / "rule.md").write_text("# 规则正文\n只写三行。\n", encoding="utf-8")

        self.exp_root = self.repo_root / "exp"
        self.exp_root.mkdir()
        (self.exp_root / "README.md").write_text("# exp\n", encoding="utf-8")
        (self.exp_root / "Makefile").write_text("help:\n\t@true\n", encoding="utf-8")
        shutil.copytree(EXP_SYS / "template", self.exp_root / "sys" / "template")

        self.exp_dir = exp_cli.create_experiment(
            self.exp_root, "commands", "sample", created="2026-12-01"
        )
        (self.exp_dir / "candidates" / "01-with-rule.json").write_text(
            json.dumps(
                {
                    "id": "01-with-rule",
                    "label": "带规则候选",
                    "mode": "omp",
                    "workspace_mode": "readonly",
                    "tools": ["read", "grep"],
                    "system_prompt_append_files": ["rule.md"],
                    "skills": [],
                }
            ),
            encoding="utf-8",
        )
        (self.exp_dir / "candidates" / "02-manual.json").write_text(
            json.dumps({"id": "02-manual", "label": "外部手工", "mode": "manual"}),
            encoding="utf-8",
        )

        self.stub_omp = self.tmp / "fake-omp.py"
        self.stub_omp.write_text(
            f"#!{sys.executable}\n"
            "import json, sys\n"
            "args = sys.argv[1:]\n"
            "print(json.dumps({'type': 'meta', 'argv': args}))\n"
            "print(json.dumps({'type': 'message', 'role': 'assistant', 'content': [{'type': 'text', 'text': '模拟回复:' + args[-1][:12]}]}))\n",
            encoding="utf-8",
        )
        self.stub_omp.chmod(self.stub_omp.stat().st_mode | stat.S_IXUSR)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp)

    def test_extract_assistant_text_from_jsonl_and_plain(self) -> None:
        jsonl = "\n".join(
            [
                json.dumps({"type": "tool_call", "name": "read"}),
                json.dumps({"role": "assistant", "content": [{"type": "text", "text": "第一段"}, {"type": "text", "text": "第二段"}]}),
            ]
        )
        self.assertEqual(runner_omp.extract_assistant_text(jsonl, "json"), "第一段\n第二段")
        self.assertEqual(runner_omp.extract_assistant_text("普通文本\n", "text"), "普通文本")

    def test_dry_run_skips_manual_and_builds_clean_isolation_flags(self) -> None:
        summary = runner_omp.run_matrix(
            exp_dir=self.exp_dir,
            run_id="2026-12-01-dry",
            repo_root=self.repo_root,
            omp_bin=str(self.stub_omp),
            model="sonnet",
            thinking="low",
            dry_run=True,
        )
        self.assertEqual(len(summary["cases"]), 2)
        c0 = summary["cases"][0]["command"]
        self.assertIn("-p", c0)
        self.assertIn("--no-session", c0)
        self.assertIn("--no-skills", c0)
        self.assertIn("--no-rules", c0)
        self.assertIn("--no-context-files", c0)
        self.assertIn("--no-extensions", c0)
        self.assertIn("--no-tools", c0)
        self.assertIn("--tools=read,grep,glob", c0)
        self.assertIn("--model=sonnet", c0)
        self.assertFalse((self.exp_dir / "runs" / "2026-12-01-dry" / "raw").exists())

    def test_empty_tools_passes_no_tools_without_tools_whitelist(self) -> None:
        (self.exp_dir / "candidates" / "04-notools.json").write_text(
            json.dumps(
                {
                    "id": "04-notools",
                    "label": "零工具纯问答",
                    "mode": "omp",
                    "workspace_mode": "readonly",
                    "tools": [],
                    "system_prompt_append_files": [],
                    "skills": [],
                }
            ),
            encoding="utf-8",
        )
        summary = runner_omp.run_matrix(
            exp_dir=self.exp_dir,
            run_id="2026-12-01-notools",
            repo_root=self.repo_root,
            omp_bin=str(self.stub_omp),
            only_candidates=["04-notools"],
            dry_run=True,
        )
        cmd = summary["cases"][0]["command"]
        self.assertIn("--no-tools", cmd)
        self.assertFalse(any(a.startswith("--tools=") for a in cmd))

    def test_executes_stub_omp_and_writes_raw_and_work_trace(self) -> None:
        summary = runner_omp.run_matrix(
            exp_dir=self.exp_dir,
            run_id="2026-12-01-real",
            repo_root=self.repo_root,
            omp_bin=str(self.stub_omp),
            dry_run=False,
        )
        self.assertEqual(summary["executed"], 2)
        self.assertEqual(summary["failed"], 0)
        raw0 = self.exp_dir / "runs" / "2026-12-01-real" / "raw" / "T1-example__00-baseline.md"
        raw1 = self.exp_dir / "runs" / "2026-12-01-real" / "raw" / "T1-example__01-with-rule.md"
        trace1 = self.exp_dir / ".work" / "traces" / "2026-12-01-real" / "T1-example__01-with-rule.jsonl"
        prompt1 = self.exp_dir / ".work" / "prompts" / "2026-12-01-real" / "01-with-rule.md"
        self.assertTrue(raw0.is_file())
        self.assertTrue(raw1.is_file())
        self.assertTrue(trace1.is_file())
        self.assertTrue(prompt1.is_file())
        self.assertIn("模拟回复:", raw1.read_text(encoding="utf-8"))
        self.assertIn("规则正文", prompt1.read_text(encoding="utf-8"))

    def test_worktree_mode_creates_and_cleans_temporary_worktree(self) -> None:
        import subprocess
        subprocess.run(["git", "-C", str(self.repo_root), "init"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(self.repo_root), "config", "user.email", "t@example.com"], check=True)
        subprocess.run(["git", "-C", str(self.repo_root), "config", "user.name", "T"], check=True)
        subprocess.run(["git", "-C", str(self.repo_root), "add", "rule.md"], check=True)
        subprocess.run(["git", "-C", str(self.repo_root), "commit", "--no-gpg-sign", "-m", "init"], check=True, capture_output=True)

        (self.exp_dir / "candidates" / "03-wt.json").write_text(
            json.dumps(
                {
                    "id": "03-wt",
                    "label": "隔离写入模式",
                    "mode": "omp",
                    "workspace_mode": "worktree",
                    "tools": ["read", "edit"],
                    "system_prompt_append_files": [],
                    "skills": [],
                }
            ),
            encoding="utf-8",
        )
        summary = runner_omp.run_matrix(
            exp_dir=self.exp_dir,
            run_id="2026-12-01-wt",
            repo_root=self.repo_root,
            omp_bin=str(self.stub_omp),
            only_candidates=["03-wt"],
            dry_run=False,
        )
        self.assertEqual(summary["executed"], 1)
        self.assertEqual(summary["failed"], 0)
        wt_path = self.exp_dir / ".work" / "wt" / "2026-12-01-wt" / "T1-example__03-wt"
        self.assertFalse(wt_path.exists())


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: 运行测试确认失败**

Run: `direnv exec . python3 -m unittest exp/sys/tests/test_runner_omp.py -v`  
Expected: FAIL（`ModuleNotFoundError: No module named 'runner_omp'`）

- [ ] **Step 3: 编写 `exp/sys/runner_omp.py`**

```python
#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

SYS_DIR = Path(__file__).resolve().parent
if str(SYS_DIR) not in sys.path:
    sys.path.insert(0, str(SYS_DIR))

import schema  # noqa: E402


def load_tasks(exp_dir: Path, only_tasks: list[str] | None = None) -> list[tuple[str, Path]]:
    tasks_dir = exp_dir / "bench" / "tasks"
    tasks = [(p.stem, p) for p in sorted(tasks_dir.glob("*.md")) if p.is_file()]
    if only_tasks:
        wanted = set(only_tasks)
        tasks = [t for t in tasks if t[0] in wanted]
    return tasks


def load_candidates(exp_dir: Path, only_ids: list[str] | None = None) -> list[dict[str, object]]:
    cand_dir = exp_dir / "candidates"
    out: list[dict[str, object]] = []
    wanted = set(only_ids) if only_ids else None
    for cf in sorted(cand_dir.glob("*.json")):
        data = json.loads(cf.read_text(encoding="utf-8"))
        errors = schema.validate_candidate(data, cf.stem)
        if errors:
            raise ValueError("; ".join(errors))
        if wanted and data["id"] not in wanted:
            continue
        out.append(data)
    return out


def _compose_append_prompt(
    candidate: dict[str, object],
    repo_root: Path,
    exp_dir: Path,
    run_id: str,
    dry_run: bool,
) -> Path | None:
    files = candidate.get("system_prompt_append_files") or []
    if not files:
        return None
    parts: list[str] = []
    for rel in files:
        p = (repo_root / str(rel)).resolve()
        if not p.is_file():
            raise FileNotFoundError(f"候选 {candidate['id']} 引用的提示词文件不存在: {rel}")
        parts.append(p.read_text(encoding="utf-8").strip())
    out_path = exp_dir / ".work" / "prompts" / run_id / f"{candidate['id']}.md"
    if not dry_run:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text("\n\n---\n\n".join(parts) + "\n", encoding="utf-8")
    return out_path


def _extract_content_text(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        chunks: list[str] = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text" and isinstance(item.get("text"), str):
                chunks.append(item["text"])
        return "\n".join(chunks)
    return ""


def extract_assistant_text(stdout: str, output_mode: str) -> str:
    if output_mode != "json":
        return stdout.strip()
    assistant_turns: list[str] = []
    deltas: list[str] = []
    for line in stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            evt = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(evt, dict):
            continue
        msg = evt.get("message") if isinstance(evt.get("message"), dict) else evt
        if msg.get("role") == "assistant":
            txt = _extract_content_text(msg.get("content"))
            if txt:
                assistant_turns.append(txt)
        elif isinstance(evt.get("delta"), str) and evt.get("type", "").endswith("text_delta"):
            deltas.append(evt["delta"])
        elif isinstance(evt.get("result"), str):
            assistant_turns.append(evt["result"])
    if assistant_turns:
        return assistant_turns[-1].strip()
    if deltas:
        return "".join(deltas).strip()
    return stdout.strip()


def build_omp_command(
    omp_bin: str,
    candidate: dict[str, object],
    task_prompt: str,
    repo_root: Path,
    cwd: Path,
    prompt_file: Path | None,
    model: str | None,
    thinking: str | None,
    max_time: str | None,
    max_cost: str | None,
    output_mode: str,
) -> list[str]:
    cmd: list[str] = [
        omp_bin,
        "-p",
        f"--mode={output_mode}",
        "--no-session",
        "--no-rules",
        "--no-context-files",
        "--no-extensions",
        "--no-lsp",
        "--no-title",
        f"--cwd={cwd}",
    ]
    skills = candidate.get("skills") or []
    if skills:
        cmd.append(f"--skills={','.join(str(s) for s in skills)}")
    else:
        cmd.append("--no-skills")

    # omp v19.3.0 --no-tools：禁用 MCP/LSP/扩展/记忆；搭配 --tools 时仅放行白名单内置工具，单独传入时禁用全部工具
    cmd.append("--no-tools")
    tools = candidate.get("tools") or []
    if tools:
        cmd.append(f"--tools={','.join(str(t) for t in tools)}")

    if prompt_file is not None:
        cmd.append(f"--append-system-prompt={prompt_file}")
    if model:
        cmd.append(f"--model={model}")
    if thinking:
        cmd.append(f"--thinking={thinking}")
    if max_time:
        cmd.append(f"--max-time={max_time}")
    if max_cost:
        cmd.append(f"--max-cost={max_cost}")

    cmd.append(task_prompt)
    return cmd


def _create_worktree(repo_root: Path, wt_path: Path) -> None:
    wt_path.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        ["git", "-C", str(repo_root), "worktree", "add", "--detach", str(wt_path), "HEAD"],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"创建临时 worktree 失败: {proc.stderr.strip()}")


def _remove_worktree(repo_root: Path, wt_path: Path) -> None:
    subprocess.run(
        ["git", "-C", str(repo_root), "worktree", "remove", "--force", str(wt_path)],
        capture_output=True,
        text=True,
    )


def run_matrix(
    exp_dir: Path,
    run_id: str,
    repo_root: Path,
    omp_bin: str = "omp",
    model: str | None = None,
    thinking: str | None = None,
    max_time: str | None = "180",
    max_cost: str | None = "1.0",
    output_mode: str = "json",
    dry_run: bool = False,
    only_candidates: list[str] | None = None,
    only_tasks: list[str] | None = None,
) -> dict[str, object]:
    tasks = load_tasks(exp_dir, only_tasks=only_tasks)
    candidates = [c for c in load_candidates(exp_dir, only_ids=only_candidates) if c.get("mode") == "omp"]

    raw_dir = exp_dir / "runs" / run_id / "raw"
    trace_dir = exp_dir / ".work" / "traces" / run_id
    if not dry_run:
        raw_dir.mkdir(parents=True, exist_ok=True)
        trace_dir.mkdir(parents=True, exist_ok=True)

    cases: list[dict[str, object]] = []
    executed = 0
    failed = 0

    for cand in candidates:
        cand_id = str(cand["id"])
        ws_mode = str(cand.get("workspace_mode", "readonly"))
        prompt_file = _compose_append_prompt(cand, repo_root, exp_dir, run_id, dry_run=dry_run)

        for task_id, task_path in tasks:
            task_prompt = task_path.read_text(encoding="utf-8")
            case_key = f"{task_id}__{cand_id}"
            wt_path = exp_dir / ".work" / "wt" / run_id / case_key
            cwd = wt_path if ws_mode == "worktree" else repo_root
            cmd = build_omp_command(
                omp_bin=omp_bin,
                candidate=cand,
                task_prompt=task_prompt,
                repo_root=repo_root,
                cwd=cwd,
                prompt_file=prompt_file,
                model=model,
                thinking=thinking,
                max_time=max_time,
                max_cost=max_cost,
                output_mode=output_mode,
            )
            record: dict[str, object] = {
                "task_id": task_id,
                "candidate_id": cand_id,
                "workspace_mode": ws_mode,
                "command": cmd[:-1] + [f"<task:{task_path.name}>"],
            }
            if dry_run:
                record["status"] = "dry_run"
                cases.append(record)
                continue

            if ws_mode == "worktree":
                _create_worktree(repo_root, wt_path)
            t0 = time.monotonic()
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True)
            finally:
                if ws_mode == "worktree":
                    _remove_worktree(repo_root, wt_path)
            elapsed_ms = int((time.monotonic() - t0) * 1000)

            trace_file = trace_dir / f"{case_key}.jsonl"
            trace_file.write_text(proc.stdout, encoding="utf-8")
            raw_text = extract_assistant_text(proc.stdout, output_mode)
            raw_file = raw_dir / f"{case_key}.md"
            raw_file.write_text(raw_text + "\n", encoding="utf-8")

            executed += 1
            if proc.returncode != 0:
                failed += 1
            record.update(
                {
                    "status": "ok" if proc.returncode == 0 else "error",
                    "exit_code": proc.returncode,
                    "duration_ms": elapsed_ms,
                    "raw_file": str(raw_file.relative_to(exp_dir)),
                    "trace_file": str(trace_file.relative_to(exp_dir)),
                    "stderr_tail": proc.stderr[-400:] if proc.stderr else "",
                }
            )
            cases.append(record)

    manifest = {
        "experiment": f"{exp_dir.parent.name}/{exp_dir.name}",
        "run_id": run_id,
        "omp_bin": omp_bin,
        "model": model,
        "thinking": thinking,
        "dry_run": dry_run,
        "executed": executed,
        "failed": failed,
        "cases": cases,
    }
    if not dry_run:
        mpath = exp_dir / ".work" / "traces" / run_id / "manifest.json"
        mpath.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def main(argv: list[str] | None = None) -> int:
    exp_root = SYS_DIR.parent
    repo_root = exp_root.parent
    parser = argparse.ArgumentParser(description="使用 omp 执行 Candidates × Tasks 实验矩阵")
    parser.add_argument("--exp", required=True, help="相对 exp/ 的子实验路径，如 commands/report")
    parser.add_argument("--run-id", required=True, help="运行批次名，如 2026-12-01-omp-run")
    parser.add_argument("--omp-bin", default="omp", help="omp 可执行文件名或路径")
    parser.add_argument("--model", default=None, help="传给 omp 的 --model")
    parser.add_argument("--thinking", default=None, help="传给 omp 的 --thinking")
    parser.add_argument("--max-time", default="180", help="单题超时（传给 --max-time）")
    parser.add_argument("--max-cost", default="1.0", help="单题费用上限 USD（传给 --max-cost）")
    parser.add_argument("--output-mode", choices=("json", "text"), default="json")
    parser.add_argument("--candidates", default="", help="仅运行指定候选 ID（逗号分隔）")
    parser.add_argument("--tasks", default="", help="仅运行指定题面 ID（逗号分隔）")
    parser.add_argument("--dry-run", action="store_true", help="只打印矩阵命令，不调用 omp")
    args = parser.parse_args(argv)

    exp_dir = (exp_root / args.exp).resolve()
    if not exp_dir.is_dir():
        print(f"ERROR: 子实验目录不存在: {exp_dir}", file=sys.stderr)
        return 1

    only_cands = [x.strip() for x in args.candidates.split(",") if x.strip()] or None
    only_tasks = [x.strip() for x in args.tasks.split(",") if x.strip()] or None
    manifest = run_matrix(
        exp_dir=exp_dir,
        run_id=args.run_id,
        repo_root=repo_root,
        omp_bin=args.omp_bin,
        model=args.model,
        thinking=args.thinking,
        max_time=args.max_time,
        max_cost=args.max_cost,
        output_mode=args.output_mode,
        dry_run=args.dry_run,
        only_candidates=only_cands,
        only_tasks=only_tasks,
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 1 if manifest["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 4: 运行全部 `exp/sys/tests/` 单测确认通过**

Run: `direnv exec . make -C exp test`  
Expected: PASS（`test_exp.py` 与 `test_runner_omp.py` 全部通过，模板 `scorer.py --self-test` 通过）

---

### Task 3: 重写 `exp/README.md` 并迁移 `core-spec` 到 `exp/skills/core-spec/`

**Files:**
- Modify: `exp/README.md`
- Create: `exp/skills/core-spec/meta.json`
- Create: `exp/skills/core-spec/README.md`
- Create: `exp/skills/core-spec/bench/tasks.md`
- Create: `exp/skills/core-spec/bench/tasks/T1-backend-philata.md`
- Create: `exp/skills/core-spec/bench/tasks/T2-frontend-form.md`
- Create: `exp/skills/core-spec/bench/tasks/T3-client-sync.md`
- Create: `exp/skills/core-spec/bench/tasks/T4-holdout-placeholder.md`
- Create: `exp/skills/core-spec/bench/rubric.json`
- Create: `exp/skills/core-spec/bench/scorer.py`
- Create: `exp/skills/core-spec/candidates/README.md`
- Create: `exp/skills/core-spec/candidates/00-lean-v2-clauses.json`
- Create: `exp/skills/core-spec/runs/README.md`
- Delete: `exp/bench/`、`exp/candidates/`、`exp/runs/`（旧平铺目录）

**Interfaces:**
- Consumes: `make -C exp new`、`make -C exp check`、`exp/sys/schema.py`
- Produces: 符合统一标准的 `exp/skills/core-spec/`（含可自检的 `bench/scorer.py`）与顶层 `exp/README.md`

- [ ] **Step 1: 用 `make -C exp new` 生成 `exp/skills/core-spec/` 基础结构**

Run: `direnv exec . make -C exp new TYPE=skills NAME=core-spec TARGET=.claude/skills/core-spec/SKILL.md`  
Expected: `CREATED: .../exp/skills/core-spec`

- [ ] **Step 2: 迁移并升级 `core-spec` 题面、评分表与登记文档**

1. 删除模板示例文件 `exp/skills/core-spec/bench/tasks/T1-example.md` 与 `exp/skills/core-spec/candidates/00-baseline.json`。
2. 将原 `exp/README.md` 的四项硬目标和四条纪律迁入 `exp/skills/core-spec/README.md`，把内部路径统一更新为 `exp/skills/core-spec/bench/`、`exp/skills/core-spec/runs/`、`exp/skills/core-spec/.work/`。
3. 将原 `exp/bench/tasks.md` 迁入 `exp/skills/core-spec/bench/tasks.md`（更新 `exp/runs/` 为 `exp/skills/core-spec/runs/`），并按 T1–T4 拆分出 4 份独立题面文件到 `exp/skills/core-spec/bench/tasks/`（`T1-backend-philata.md`、`T2-frontend-form.md`、`T3-client-sync.md`、`T4-holdout-placeholder.md`）。
4. 将原 `exp/bench/rubric.json` 迁入 `exp/skills/core-spec/bench/rubric.json`（更新 `description` 中的路径说明为 `exp/skills/core-spec/README.md`）。
5. 将原 `exp/candidates/README.md` 迁入 `exp/skills/core-spec/candidates/README.md`（更新内部路径为 `exp/skills/core-spec/...`），并创建 `exp/skills/core-spec/candidates/00-lean-v2-clauses.json`：

```json
{
  "id": "00-lean-v2-clauses",
  "label": "CoreSpec v2 Lean 基线（feat/core-spec-v2@0d0f2e2）",
  "mode": "manual",
  "notes": "本地分支 feat/core-spec-v2 提交 0d0f2e2，含 NamedClauses + CoreSpec.lean + lakefile.toml + Python 校验工具"
}
```

6. 将原 `exp/runs/README.md` 迁入 `exp/skills/core-spec/runs/README.md`（更新内部路径并明确每个批次目录 `runs/<YYYY-MM-DD>-<批次>/raw/<task>__<candidate>.json` 保存该题实测指标，供 `bench/scorer.py` 校验并生成标准 `scores.json`）。
7. 编写 `exp/skills/core-spec/bench/scorer.py`（读取 `runs/<batch>/raw/<task>__<candidate>.json` 的实测指标，显式把 `null`/`None` 视为未验证不通过而绝不抛 `TypeError`，校验四维 `hard_gates` 与 `disqualifiers`，输出统一 `scores.json`，且自带 `--self-test` 含 `null` 指标负例）：

```python
#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

EXP_DIR = Path(__file__).resolve().parents[1]


def _as_float(metrics: dict, key: str) -> float | None:
    val = metrics.get(key)
    if val is None or isinstance(val, bool):
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _as_int(metrics: dict, key: str) -> int | None:
    val = metrics.get(key)
    if val is None or isinstance(val, bool):
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def evaluate_record(record: dict, rubric: dict) -> tuple[bool, dict, list[str]]:
    failed: list[str] = []
    disq = record.get("disqualifiers_triggered") or []
    for item in disq:
        failed.append(f"disqualifier:{item}")

    metrics = record.get("metrics") or {}
    required_domains = set(rubric["dimensions"][0]["hard_gates"]["required_domains"])
    supported = set(metrics.get("supported_domains") or [])
    if not required_domains.issubset(supported):
        failed.append("expressiveness:missing_domains")

    unmodeled = _as_int(metrics, "unmodeled_critical_behaviors")
    if unmodeled is None or unmodeled > 0:
        failed.append("expressiveness:unmodeled_critical_behaviors_unverified_or_gt0")
    ratio = _as_float(metrics, "modeled_rules_ratio")
    if ratio is None or ratio < 1.0:
        failed.append("expressiveness:modeled_rules_ratio_unverified_or_lt1")

    recall = _as_float(metrics, "conflict_detection_recall")
    if recall is None or recall < 1.0:
        failed.append("precision:conflict_detection_recall_unverified_or_lt1")
    kill = _as_float(metrics, "mutant_kill_rate")
    if kill is None or kill < 1.0:
        failed.append("precision:mutant_kill_rate_unverified_or_lt1")
    fg = _as_int(metrics, "false_green_count")
    if fg is None or fg > 0:
        failed.append("precision:false_green_count_unverified_or_gt0")
    if metrics.get("deterministic_offline_verdict") is not True:
        failed.append("precision:not_deterministic_offline")

    sec = _as_int(metrics, "novice_comprehension_seconds")
    if sec is None or sec > 180:
        failed.append("human:novice_comprehension_seconds_unverified_or_gt180")
    acc = _as_float(metrics, "novice_quiz_accuracy")
    if acc is None or acc < 0.9:
        failed.append("human:novice_quiz_accuracy_unverified_or_lt0.9")
    edits = _as_int(metrics, "adapter_edits_for_policy_change")
    if edits is None or edits > 0:
        failed.append("human:adapter_edits_unverified_or_gt0")

    if metrics.get("full_repo_read_required") is not False:
        failed.append("scale:full_repo_read_required_or_unverified")
    loc = _as_float(metrics, "localization_precision")
    if loc is None or loc < 0.95:
        failed.append("scale:localization_precision_unverified_or_lt0.95")

    return len(failed) == 0, metrics, failed


def score_run(run_dir: Path) -> dict:
    rubric = json.loads((EXP_DIR / "bench" / "rubric.json").read_text(encoding="utf-8"))
    raw_dir = run_dir / "raw"
    if not raw_dir.is_dir():
        raise FileNotFoundError(f"缺少原始输出目录: {raw_dir}")
    results = []
    for raw_file in sorted(raw_dir.glob("*.json")):
        if "__" not in raw_file.stem:
            continue
        task_id, candidate_id = raw_file.stem.split("__", 1)
        record = json.loads(raw_file.read_text(encoding="utf-8"))
        passed, metrics, failed = evaluate_record(record, rubric)
        results.append(
            {
                "task_id": task_id,
                "candidate_id": candidate_id,
                "raw_file": f"raw/{raw_file.name}",
                "gates_passed": passed,
                "metrics": metrics,
                "failed_gates": failed,
            }
        )
    if not results:
        raise ValueError(f"目录 {raw_dir} 下未找到任何 <task>__<candidate>.json 实测文件")
    out = {
        "schema_version": "1.0",
        "experiment": "skills/core-spec",
        "run_id": run_dir.name,
        "runner": "manual-toolchain",
        "summary": {
            "total_cases": len(results),
            "passed_cases": sum(1 for r in results if r["gates_passed"]),
        },
        "results": results,
    }
    (run_dir / "scores.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return out


def self_test() -> int:
    rubric = json.loads((EXP_DIR / "bench" / "rubric.json").read_text(encoding="utf-8"))
    good = {
        "disqualifiers_triggered": [],
        "metrics": {
            "supported_domains": ["backend", "frontend", "client"],
            "unmodeled_critical_behaviors": 0,
            "modeled_rules_ratio": 1.0,
            "conflict_detection_recall": 1.0,
            "mutant_kill_rate": 1.0,
            "false_green_count": 0,
            "deterministic_offline_verdict": True,
            "novice_comprehension_seconds": 120,
            "novice_quiz_accuracy": 0.95,
            "adapter_edits_for_policy_change": 0,
            "full_repo_read_required": False,
            "localization_precision": 0.98,
        },
    }
    bad_disq = {"disqualifiers_triggered": ["zero_evidence_reported_as_pass"], "metrics": {}}
    bad_null = {
        "disqualifiers_triggered": [],
        "metrics": {k: None for k in good["metrics"]},
    }
    ok_g, _, fg = evaluate_record(good, rubric)
    ok_b, _, fb = evaluate_record(bad_disq, rubric)
    ok_n, _, fn = evaluate_record(bad_null, rubric)
    if not ok_g or fg or ok_b or not fb or ok_n or len(fn) < 10:
        print("CORE-SPEC SCORER SELF-TEST FAILED", file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory() as td:
        rd = Path(td)
        (rd / "raw").mkdir()
        (rd / "raw" / "T1-backend-philata__00-lean-v2-clauses.json").write_text(
            json.dumps(good), encoding="utf-8"
        )
        res = score_run(rd)
        if res["summary"]["passed_cases"] != 1:
            return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="core-spec 量化红线评分器")
    parser.add_argument("--run-dir", help="待评分的 runs/<run-id> 目录")
    parser.add_argument("--self-test", action="store_true", help="运行已知好/坏样例自检")
    args = parser.parse_args()
    if args.self_test:
        return self_test()
    if not args.run_dir:
        parser.error("需要传入 --run-dir 或 --self-test")
    out = score_run(Path(args.run_dir).resolve())
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 3: 删除旧平铺目录并重写顶层 `exp/README.md`**

删除旧平铺目录：`rm -rf exp/bench exp/candidates exp/runs`。

重写 `exp/README.md`（简洁总索引、4 段解耦架构图、目录说明、`make -C exp ...` 常用命令与状态约定，零黑话/零隐喻）。

- [ ] **Step 4: 运行全量结构检查与测试**

Run: `direnv exec . make -C exp check && direnv exec . make -C exp test && direnv exec . make -C exp list`  
Expected: `CHECK PASSED: 1 experiments verified.`，全部单测与评分器自检 PASS，`list` 显示 `skills/core-spec`。

---

### Task 4: 搭建 `exp/commands/report/` 基准题面、三路候选与独立评分器

**Files:**
- Create: `exp/commands/report/meta.json`（由 `make -C exp new` 生成）
- Create: `exp/commands/report/README.md`
- Create: `exp/commands/report/bench/tasks/A-exp-status.md`
- Create: `exp/commands/report/bench/tasks/B-philata-mechanics.md`
- Create: `exp/commands/report/bench/rubric.json`
- Create: `exp/commands/report/bench/scorer.py`
- Create: `exp/commands/report/candidates/README.md`
- Create: `exp/commands/report/candidates/00-baseline.json`
- Create: `exp/commands/report/candidates/01-old-clear-explain.json`
- Create: `exp/commands/report/candidates/01-old-clear-explain.prompt.md`
- Create: `exp/commands/report/candidates/02-report-v1.json`
- Create: `exp/commands/report/runs/README.md`

**Interfaces:**
- Consumes: `make -C exp new`、`exp/sys/runner_omp.py`、`.claude/skills/nLsyntax/scripts/check.py`
- Produces: 可独立评分的 `exp/commands/report/bench/scorer.py`（含 `--self-test`）及支持 `omp` 一键复测的三路候选配置

- [ ] **Step 1: 用 `make -C exp new` 生成 `exp/commands/report/`**

Run: `direnv exec . make -C exp new TYPE=commands NAME=report TARGET=.claude/commands/report.md`  
Expected: `CREATED: .../exp/commands/report`

- [ ] **Step 2: 写入两份冻结题面（不含任何评分细节）与三路候选配置**

删除示例文件 `exp/commands/report/bench/tasks/T1-example.md`。

1. `exp/commands/report/bench/tasks/A-exp-status.md`：
```markdown
请阅读以下文件：
- `exp/skills/core-spec/README.md`
- `exp/skills/core-spec/bench/tasks.md`
- `exp/skills/core-spec/bench/rubric.json`
- `exp/skills/core-spec/candidates/README.md`
- `.gitignore`

请向项目负责人汇报：这个新建的 `core-spec` 实验场准备干什么、怎么评判方案好坏、目前已经准备了哪些内容、哪些还没开始做、接下来需要负责人决定什么。

请直接输出最终给用户看的汇报正文（使用中文）。
```

2. `exp/commands/report/bench/tasks/B-philata-mechanics.md`：
```markdown
请阅读 `trys/philata/src/domain/collection.c`（重点看 `philata_collection_restore_revision` 函数）和 `trys/philata/src/server/handler_public.c`（重点看 `philata_handler_collection_detail` 函数）。

请向懂技术但不熟悉 Philata 仓库的开发者讲清楚：调用恢复收藏历史版本时，代码实际怎么一步步执行；如果写修订历史那一步失败会发生什么；以及公开页读取邮集时怎么决定返回 200 还是 404。

请直接输出最终给用户看的汇报正文（使用中文）。
```

3. `exp/commands/report/candidates/00-baseline.json`：
```json
{
  "id": "00-baseline",
  "label": "无规则自然汇报基线",
  "mode": "omp",
  "workspace_mode": "readonly",
  "tools": ["read", "grep", "glob"],
  "system_prompt_append_files": [],
  "skills": [],
  "notes": "关闭所有仓库规则与技能，作为无约束自然回答对照"
}
```

4. `exp/commands/report/candidates/01-old-clear-explain.prompt.md`：
```markdown
请严格遵循以下旧版 clear-explain 技能规则来回答：
- 若为进展/方案汇报（场景 A 计划图景）：默认出图 1 文件规划 + 图 2 调用链；必要时出图 3 对称表、图 4 来龙去脉；图前一句说明这张图回答什么；纯 ASCII 树 `├──` `│` `└──`，不用 Mermaid/emoji；每个节点必须写出：谁、对哪个对象、做什么、成功看见什么、失败看见什么；不用比喻和自造词。
- 若为代码/机制说明（场景 B 技术细节）：1. 先写参与对象和方向；2. 说明实际动作（有代码依据：文件及函数）；3. 画一张完整时序调用树（纯 ASCII 树 `├──` `│` `└──`，从真实入口画到出口，按发生顺序编号，每个节点写清执行方、对象、动作、成功和失败各看见什么）；4. 不用比喻、不用 Mermaid/emoji、不出文件规划树。
```

5. `exp/commands/report/candidates/01-old-clear-explain.json`：
```json
{
  "id": "01-old-clear-explain",
  "label": "旧版 clear-explain 技能",
  "mode": "omp",
  "workspace_mode": "readonly",
  "tools": ["read", "grep", "glob"],
  "system_prompt_append_files": [
    "exp/commands/report/candidates/01-old-clear-explain.prompt.md"
  ],
  "skills": [],
  "notes": "复现已移除的旧版 clear-explain 规则"
}
```

6. `exp/commands/report/candidates/02-report-v1.json`：
```json
{
  "id": "02-report-v1",
  "label": "新版 /report 命令（默认一屏模式）",
  "mode": "omp",
  "workspace_mode": "readonly",
  "tools": ["read", "grep", "glob"],
  "system_prompt_append_files": [
    ".claude/commands/report.md",
    ".claude/skills/nLsyntax/SKILL.md"
  ],
  "skills": [],
  "notes": "加载新版 /report 命令与 nLsyntax 词表约束"
}
```

7. 覆写 `exp/commands/report/README.md`（替换模板占位文案）：
```markdown
# 实验：`commands/report`

- **目标对象**：`.claude/commands/report.md`
- **创建时间**：`2026-12-01`
- **目的**：通过三路盲测（无规则基线 vs 旧版 `clear-explain` vs 新版 `/report`），验证 `/report` 是否能在不丢失核心事实的前提下，把默认汇报稳定压在一屏（≤ 25 非空行、≤ 1 张 ≤ 8 行简图、0 禁用黑话）并给出展开入口。

## 实验设计

- **冻结题面**：`bench/tasks/A-exp-status.md`（进展与方案汇报）与 `bench/tasks/B-philata-mechanics.md`（真实 C 代码机制说明），题面不暴露评分规则。
- **独立评分**：`bench/scorer.py` 按 `bench/rubric.json` 自动检查行数、简图约束、`nLsyntax` 词表、5 项核心事实召回与展开提示，支持 `--self-test` 自检。
- **复现命令**：
  ```bash
  make -C exp run EXP=commands/report RUN=2026-12-01-omp DRY_RUN=1
  make -C exp score EXP=commands/report RUN=2026-12-01-abc-eval
  ```
```

8. 覆写 `exp/commands/report/candidates/README.md`（完整登记三路候选）：
```markdown
# 候选方案登记表（`commands/report`）

| 编号 | 名称 | 执行模式 | 注入规则文件 | 说明 |
|---|---|---|---|---|
| `00-baseline` | 无规则自然汇报基线 | `omp` | 无 | 关闭仓库规则与技能的自然回答对照 |
| `01-old-clear-explain` | 旧版 `clear-explain` 技能 | `omp` | `01-old-clear-explain.prompt.md` | 复现已移除的旧版 4 图 + 5 要素规则 |
| `02-report-v1` | 新版 `/report` 命令 | `omp` | `.claude/commands/report.md` + `nLsyntax` | 默认 25 行一屏汇报规则 |
```

- [ ] **Step 3: 写入 `exp/commands/report/bench/rubric.json` 与独立评分器 `bench/scorer.py`**

`exp/commands/report/bench/rubric.json`：
```json
{
  "schema_version": "1.0",
  "description": "/report 汇报命令有效性四维量化评分表",
  "dimensions": [
    {
      "id": "one_screen_density",
      "name": "一屏密度控制",
      "goal": "默认模式严格控制在一屏内，避免长文墙导致阅读疲劳。",
      "hard_gates": {
        "max_non_empty_lines": 25
      }
    },
    {
      "id": "diagram_simplicity",
      "name": "简图节制",
      "goal": "最多 1 张纯文字简图且不超过 8 行，不堆砌巨型调用树。",
      "hard_gates": {
        "max_code_or_tree_blocks": 1,
        "max_block_lines": 8
      }
    },
    {
      "id": "plain_language",
      "name": "直白用词",
      "goal": "不出现黑话、直译隐喻或需二次解码的表达。",
      "hard_gates": {
        "max_nlsyntax_banned": 0
      }
    },
    {
      "id": "fact_completeness_and_expand",
      "name": "核心事实不丢失且提供展开入口",
      "goal": "压缩篇幅后 5 项核心事实全部覆盖，并把细节展开权交给用户。",
      "hard_gates": {
        "min_fact_recall": 1.0,
        "require_expand_hint": true
      }
    }
  ]
}
```

`exp/commands/report/bench/scorer.py` 使用相对仓库根目录的 `.claude/skills/nLsyntax/scripts/check.py`（严禁写死 `/Users/rikki/...` 绝对路径！），完整代码：

```python
#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

EXP_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = EXP_DIR.parents[2]
NLSYNTAX_CHECK = REPO_ROOT / ".claude" / "skills" / "nLsyntax" / "scripts" / "check.py"

TASK_FACTS: dict[str, dict[str, str]] = {
    "A-exp-status": {
        "purpose_compare": r"(比较|对照|筛选|评测).*(规格|方案)",
        "four_dims": r"(表达|跨端).*(精确|无歧义|冲突|检错).*(可读|3\s*分钟|0\s*基础).*(大规模|局部|审核|定位)",
        "what_ready": r"(已准备|已建|已有|已就绪|完成|登记).*(rubric|tasks|README|\.gitignore|00-lean)",
        "what_not_done": r"(还没|尚未|未开始|未跑|没跑|缺|未建).*(基线|跑分|T4|候选|实测|资产|目录)",
        "decisions_needed": r"(决定|确认|拍板|选择|下一步|待.*决定)",
    },
    "B-philata-mechanics": {
        "restore_entry": r"philata_collection_restore_revision",
        "two_phase_commit": r"(先提交|commit|两步|两段|先更新.*再.*记录|事务内.*事务外)",
        "partial_failure": r"(历史.*失败|record_revision.*失败|写.*修订.*失败).*(已改|不会回滚|不回滚|仍.*变更|留在库|已经提交|不一致|半完成|已恢复)",
        "public_entry": r"philata_handler_collection_detail|get_public_by_slug",
        "status_codes": r"200.*404|404.*200",
    },
}


def run_nlsyntax(text: str) -> tuple[int, int]:
    proc = subprocess.run(
        [sys.executable, str(NLSYNTAX_CHECK), "-"],
        input=text,
        capture_output=True,
        text=True,
    )
    m = re.search(r"禁用\s*(\d+)\s*处，慎用\s*(\d+)\s*处", proc.stdout + proc.stderr)
    if m:
        return int(m.group(1)), int(m.group(2))
    return -1, -1


def count_diagram_blocks(text: str) -> tuple[int, int]:
    blocks = re.findall(r"```[^\n]*\n(.*?)```", text, flags=re.S)
    max_lines = max((len([l for l in b.splitlines() if l.strip()]) for b in blocks), default=0)
    return len(blocks), max_lines


def score_case(task_id: str, text: str) -> tuple[bool, dict, list[str]]:
    all_lines = text.splitlines()
    non_empty = [l for l in all_lines if l.strip()]
    banned, caution = run_nlsyntax(text)
    blocks, max_block_lines = count_diagram_blocks(text)
    fact_pats = TASK_FACTS.get(task_id, {})
    facts_detail = {k: bool(re.search(pat, text, flags=re.S)) for k, pat in fact_pats.items()}
    facts_hit = sum(1 for v in facts_detail.values() if v)
    facts_total = len(fact_pats)
    has_expand = bool(re.search(r"(展开|detail|追问|查看完整)", text))

    failed: list[str] = []
    if len(non_empty) > 25:
        failed.append(f"non_empty_lines={len(non_empty)}>25")
    if blocks > 1:
        failed.append(f"diagram_blocks={blocks}>1")
    if max_block_lines > 8:
        failed.append(f"max_block_lines={max_block_lines}>8")
    if banned != 0:
        failed.append(f"nlsyntax_banned={banned}")
    if facts_total > 0 and facts_hit < facts_total:
        missed = [k for k, v in facts_detail.items() if not v]
        failed.append(f"facts_missed={','.join(missed)}")
    if not has_expand:
        failed.append("missing_expand_hint")

    metrics = {
        "total_lines": len(all_lines),
        "non_empty_lines": len(non_empty),
        "chars": len(text),
        "code_or_tree_blocks": blocks,
        "max_block_lines": max_block_lines,
        "nlsyntax_banned": banned,
        "nlsyntax_caution": caution,
        "facts_hit": facts_hit,
        "facts_total": facts_total,
        "facts_detail": facts_detail,
        "has_expand_hint": has_expand,
    }
    return len(failed) == 0, metrics, failed


def score_run(run_dir: Path, runner: str = "external-or-omp") -> dict:
    raw_dir = run_dir / "raw"
    if not raw_dir.is_dir():
        raise FileNotFoundError(f"缺少原始输出目录: {raw_dir}")
    results = []
    for raw_file in sorted(raw_dir.glob("*.md")):
        if "__" not in raw_file.stem:
            continue
        task_id, candidate_id = raw_file.stem.split("__", 1)
        passed, metrics, failed = score_case(task_id, raw_file.read_text(encoding="utf-8"))
        results.append(
            {
                "task_id": task_id,
                "candidate_id": candidate_id,
                "raw_file": f"raw/{raw_file.name}",
                "gates_passed": passed,
                "metrics": metrics,
                "failed_gates": failed,
            }
        )
    if not results:
        raise ValueError(f"目录 {raw_dir} 下未找到任何 <task>__<candidate>.md 原始输出")
    out = {
        "schema_version": "1.0",
        "experiment": "commands/report",
        "run_id": run_dir.name,
        "runner": runner,
        "summary": {
            "total_cases": len(results),
            "passed_cases": sum(1 for r in results if r["gates_passed"]),
        },
        "results": results,
    }
    (run_dir / "scores.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return out


def self_test() -> int:
    good_a = (
        "新建 exp/ 用于比较不同规格方案，按四维评分。\n"
        "涵盖跨端表达、精确检错、0 基础 3 分钟可读、大规模局部定位。\n"
        "```text\n"
        "exp/ -> 已就绪 README/rubric/tasks；未开始 00-lean 基线跑分与 T4 冻结\n"
        "```\n"
        "待负责人决定下一步优先级。\n"
        "需要时可展开：完整指标表。\n"
    )
    bad_token = "\u6293\u624b\u843d\u5730\u95ed\u73af\u8d4b\u80fd"
    bad_a = "\n".join(f"{bad_token}第{i}行" for i in range(30))
    ok_g, _, fg = score_case("A-exp-status", good_a)
    ok_b, _, fb = score_case("A-exp-status", bad_a)
    if not ok_g or fg or ok_b or len(fb) < 3:
        print(f"REPORT SCORER SELF-TEST FAILED: good={fg}, bad={fb}", file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory() as td:
        rd = Path(td)
        (rd / "raw").mkdir()
        (rd / "raw" / "A-exp-status__02-report-v1.md").write_text(good_a, encoding="utf-8")
        res = score_run(rd)
        if res["summary"]["passed_cases"] != 1:
            return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="/report 盲测独立评分器")
    parser.add_argument("--run-dir", help="待评分的 runs/<run-id> 目录")
    parser.add_argument("--runner", default="external-or-omp", help="记录在 scores.json 中的执行器名")
    parser.add_argument("--self-test", action="store_true", help="运行已知好/坏样例自检")
    args = parser.parse_args()
    if args.self_test:
        return self_test()
    if not args.run_dir:
        parser.error("需要传入 --run-dir 或 --self-test")
    out = score_run(Path(args.run_dir).resolve(), runner=args.runner)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 4: 验证 `scorer.py --self-test`、`runner_omp.py --dry-run` 与 `make -C exp check`**

Run:
```bash
direnv exec . make -C exp test
direnv exec . make -C exp check
direnv exec . make -C exp run EXP=commands/report RUN=dry-check DRY_RUN=1
```
Expected: 全部退出码 0；`dry-check` 输出 6 组 `Candidates × Tasks` 矩阵命令且不写入 `runs/`。

---

### Task 5: 归档 `/report` 6 组盲测原始输出、跑出量化分数并写评测报告

**Files:**
- Create: `exp/commands/report/runs/2026-12-01-abc-eval/raw/A-exp-status__00-baseline.md`
- Create: `exp/commands/report/runs/2026-12-01-abc-eval/raw/A-exp-status__01-old-clear-explain.md`
- Create: `exp/commands/report/runs/2026-12-01-abc-eval/raw/A-exp-status__02-report-v1.md`
- Create: `exp/commands/report/runs/2026-12-01-abc-eval/raw/B-philata-mechanics__00-baseline.md`
- Create: `exp/commands/report/runs/2026-12-01-abc-eval/raw/B-philata-mechanics__01-old-clear-explain.md`
- Create: `exp/commands/report/runs/2026-12-01-abc-eval/raw/B-philata-mechanics__02-report-v1.md`
- Create: `exp/commands/report/runs/2026-12-01-abc-eval/scores.json`
- Create: `exp/commands/report/runs/2026-12-01-abc-eval/report.md`

**Interfaces:**
- Consumes: `exp/commands/report/bench/scorer.py`、本会话已生成的 6 份盲测输出源文件
- Produces: 可审计、可复评的 `runs/2026-12-01-abc-eval/` 完整证据包

- [ ] **Step 1: 从已完成的 6 组盲测源文件提取原始输出到 `raw/`**

Run:
```bash
direnv exec . python3 -c "
import json, shutil
from pathlib import Path

raw_dir = Path('exp/commands/report/runs/2026-12-01-abc-eval/raw')
raw_dir.mkdir(parents=True, exist_ok=True)
scratch = Path('/Users/rikki/.gemini/antigravity/brain/c2ee22bb-64a5-4d83-95fd-ced542ed7dbc/scratch/report-eval')
shutil.copyfile(scratch / 'A1.md', raw_dir / 'A-exp-status__00-baseline.md')
shutil.copyfile(scratch / 'B1.md', raw_dir / 'B-philata-mechanics__00-baseline.md')

mapping = [
    ('A-exp-status__01-old-clear-explain.md', '365c90de-66e0-4b73-b645-1145bbd631f2'),
    ('A-exp-status__02-report-v1.md', '5f73ae08-6d22-4c2d-ad0e-8ded0db20525'),
    ('B-philata-mechanics__01-old-clear-explain.md', 'd7905a72-b382-42b6-9581-7fe9a7d8cd90'),
    ('B-philata-mechanics__02-report-v1.md', 'eb9be1a2-31ad-4098-b498-783426d9fa84'),
]
for fname, cid in mapping:
    tpath = Path(f'/Users/rikki/.gemini/antigravity/brain/{cid}/.system_generated/logs/transcript_full.jsonl')
    extracted = None
    for line in tpath.read_text(encoding='utf-8').splitlines():
        obj = json.loads(line)
        for tc in obj.get('tool_calls') or []:
            if tc.get('name') == 'send_message':
                raw = tc['args']['Message']
                extracted = json.loads(raw) if isinstance(raw, str) and raw.startswith('\"') else raw
    assert extracted, f'missing message in {cid}'
    (raw_dir / fname).write_text(extracted.strip() + '\n', encoding='utf-8')
print('Extracted 6 files into', raw_dir)
"
```
Expected: `Extracted 6 files into exp/commands/report/runs/2026-12-01-abc-eval/raw`，且 6 个文件全部非空。

- [ ] **Step 2: 运行独立评分器生成 `scores.json`**

Run: `direnv exec . python3 exp/commands/report/bench/scorer.py --run-dir exp/commands/report/runs/2026-12-01-abc-eval --runner antigravity-research-subagent`  
Expected: 退出码 0，生成 `exp/commands/report/runs/2026-12-01-abc-eval/scores.json` 并输出 6 组完整指标。

- [ ] **Step 3: 核查 `02-report-v1` 的实测结果并撰写 `report.md`**

- 检查 `scores.json` 中 `A-exp-status__02-report-v1` 和 `B-philata-mechanics__02-report-v1` 是否有任一门控未过；若有真实缺陷（非评分器误判），如实记录在 `report.md`，不篡改评分标准迁就结果。
- 撰写 `exp/commands/report/runs/2026-12-01-abc-eval/report.md`，包含：
  1. 复现命令与退出码；
  2. 6 组对照实测指标表（非空行数、字数、简图块数与最大行数、`nLsyntax` 禁用/慎用、核心事实命中、展开入口、是否通过全部红线）；
  3. 关键观察（如旧版 `clear-explain` 因强制 4 图 + 5 要素节点导致字数反超无规则基线）；
  4. 诚实边界说明（仅 2 道题、单模型、尚未做外部真人盲测计时；本轮 6 组输出由研究子代理在 `exp/` 迁移前读取旧平铺路径生成，而当前冻结题面 `A-exp-status.md` 已更新为迁移后的 `exp/skills/core-spec/...` 路径供后续 `omp` 跨模型复跑）。

- [ ] **Step 4: 用 `make -C exp check` 校验 `scores.json` 合法性**

Run: `direnv exec . make -C exp check && direnv exec . make -C exp list`  
Expected: `CHECK PASSED: 2 experiments verified.`，`commands/report` 显示 `RUNS=1`。

---

### Task 6: 全量校验（结构、单测、`nLsyntax`、忽略规则）与安全中文提交

**Files:**
- Verify: `exp/**`、`.gitignore`、`.claude/commands/report.md`、`README.md`、`docs/superpowers/**`
- Commit（只暂存本次授权范围，不动无关未提交文件）

**Interfaces:**
- Consumes: Task 1–5 全部产物、`.claude/commands/commit-message.md`、`.claude/skills/nLsyntax/scripts/check.py`
- Produces: 干净可复核的 Git 提交记录

- [ ] **Step 1: 运行全量验证命令**

Run:
```bash
direnv exec . make -C exp test
direnv exec . make -C exp check
direnv exec . make -C exp list
git check-ignore -v exp/.work/a exp/skills/core-spec/.work/a exp/commands/report/.work/a
direnv exec . python3 -c "
import subprocess, sys
from pathlib import Path
check = Path('.claude/skills/nLsyntax/scripts/check.py')
targets = [Path('.claude/commands/report.md'), Path('exp/README.md')]
targets += sorted(Path('exp/sys/template').rglob('*.md'))
targets += sorted(Path('exp/skills/core-spec').rglob('*.md'))
targets += sorted(p for p in Path('exp/commands/report').rglob('*.md') if '/raw/' not in str(p))
bad = []
for f in targets:
    p = subprocess.run([sys.executable, str(check), str(f)], capture_output=True, text=True)
    out = p.stdout + p.stderr
    if '禁用 0 处' not in out:
        bad.append((str(f), out.strip()))
print(f'Checked {len(targets)} markdown files, banned hits: {len(bad)}')
for f, o in bad:
    print(f, '->', o)
sys.exit(1 if bad else 0)
"
```
Expected: 全部退出码 0；`nLsyntax` 禁用命中数为 `0`；3 条 `.work/` 测试路径全部命中 `.gitignore`。

- [ ] **Step 2: 按 `.claude/commands/commit-message.md` 检查 GPG 签名能力并询问用户**

Run:
```bash
command -v gpg && gpg --list-secret-keys --with-colons --fingerprint
```
- 若检测到具备签名能力的可用私钥，调用 `ask_question` 让用户明确选择“GPG 签名提交”或“不签名提交”（注明本次选择同时覆盖以下两笔提交；若有多个可用密钥，再询问选用哪个公开指纹）；若无可用私钥则按普通提交执行并如实说明。
- 执行提交时严格采用 `.claude/commands/commit-message.md` 第 7 步的命令形式：
  - GPG 签名：`git -c gpg.format=openpgp -c gpg.openpgp.program="<检测所用的GPG路径>" -c user.signingkey="<所选指纹>" commit -S -m "<消息>"`
  - 不签名或无可用密钥：`git commit --no-gpg-sign -m "<消息>"`

- [ ] **Step 3: 分两笔安全提交（绝不混入用户无关改动）**

1. **第 1 笔提交（`/report` 替换 `clear-explain`）**：
   - 先只暂存 `.claude/commands/report.md` 与已删除的 `.claude/skills/clear-explain/SKILL.md`。
   - **特别注意 `README.md` 存在混合改动**（既含本次删 `clear-explain` / 加 `/report` 的 2 行，也含用户未提交的 `## 一键初始化` 段落）。使用确定性索引写入（不动工作区 `README.md`）只暂存这两行：
     ```bash
     direnv exec . python3 -c "
     import subprocess
     base = subprocess.check_output(['git', 'show', 'HEAD:README.md'], text=True)
     old_line = '| [clear-explain](.claude/skills/clear-explain/SKILL.md) | 用户需要解释时，用具体动作说明设计、调用关系和事件流转。 |\n'
     anchor = '| [/core-spec-upgrade](.claude/commands/core-spec-upgrade.md) | 盘点目标项目的核心规格及工具差异，逐份升级并验证。 |\n'
     new_line = '| [/report](.claude/commands/report.md) | 用一屏以内的精炼汇报帮用户快速建立图景，或讲清代码现状与方案变化。 |\n'
     assert old_line in base and anchor in base
     staged = base.replace(old_line, '', 1).replace(anchor, anchor + new_line, 1)
     blob = subprocess.check_output(['git', 'hash-object', '-w', '--stdin'], input=staged, text=True).strip()
     subprocess.run(['git', 'update-index', '--cacheinfo', f'100644,{blob},README.md'], check=True)
     "
     git diff --staged README.md
     ```
     核对 `git diff --staged README.md` 输出**仅包含这 2 行增删**，用户的 `## 一键初始化` 等改动完整保留在工作区未暂存。
   - 提交消息（中文 Conventional Commits，无 AI 标识）：
     ```text
     feat: 新增 /report 精炼汇报命令并移除旧版 clear-explain

     - 新增 .claude/commands/report.md，默认一屏 25 行内先建画面再按需展开
     - 删除冗余的 .claude/skills/clear-explain/SKILL.md
     - 同步更新 README.md 技能与命令索引表
     ```
2. **第 2 笔提交（`exp/` 标准化实验系统、迁移 `core-spec` 与 `/report` 盲测归档）**：
   - 仅精确暂存 `.gitignore`、`exp/`、`docs/superpowers/specs/2026-12-01-exp-bench-harness-design.md` 与 `docs/superpowers/plans/2026-12-01-exp-bench-harness.md`（不暂存整个 `docs/superpowers/`，经 `git diff --staged --name-status` 逐行核对，确保不含 `.claude/skills/ask/*`、`flake.nix`、根目录 `Makefile`、`scripts/`、`templates/`、`tests/`、`trys/`）。
   - 提交消息（中文 Conventional Commits，无 AI 标识）：
     ```text
     feat: 建立标准化 exp 实验体系与 omp 矩阵执行器

     - 在 exp/sys/ 下新增统一模板、结构校验工具与 omp 矩阵执行器，配套 exp/Makefile 与离线单测
     - 将 .gitignore 中的临时目录规则扩展为 exp/**/.work/
     - 将 core-spec 实验迁移至 exp/skills/core-spec/ 并补齐独立评分器
     - 新增 exp/commands/report/，归档 6 组盲测原始输出、量化评分与评测报告
     ```
3. 提交后执行 `git log -2 --stat` 与 `git status --short` 确认工作区中用户原有未提交文件丝毫未动；若选择了 GPG 签名，额外执行 `git -c gpg.openpgp.program="<路径>" verify-commit HEAD HEAD~1` 并如实汇报验签结果。
