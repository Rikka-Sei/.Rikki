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
    if not isinstance(data["status"], str) or data["status"] not in ALLOWED_STATUSES:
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
    if not isinstance(mode, str) or mode not in ALLOWED_CANDIDATE_MODES:
        errors.append(f"candidates/{expected_stem}.json mode={mode!r} 须为 omp 或 manual")
    if mode == "omp":
        ws = data.get("workspace_mode", "readonly")
        if not isinstance(ws, str) or ws not in ALLOWED_WORKSPACE_MODES:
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
            v = data["summary"].get(k)
            if not isinstance(v, int) or isinstance(v, bool) or v < 0:
                errors.append(f"scores.json summary.{k} 必须是非负整数")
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
