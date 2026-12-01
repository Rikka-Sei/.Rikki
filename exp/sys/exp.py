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
    resolved_date = created if created is not None else dt.date.today().isoformat()
    if not isinstance(resolved_date, str) or not schema.DATE_RE.match(resolved_date):
        raise ValueError(f"创建日期须为 YYYY-MM-DD，实际收到: {resolved_date!r}")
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
