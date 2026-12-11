#!/usr/bin/env python3
"""core-spec 验收屏障运行器模板。

用法：python barriers.py [path/to/audit_manifest.json]

逐个执行 manifest.barriers 中的命令；任一屏障失败立即停止并返回非零。
spec 为 authoritative 状态时，本命令必须全绿；draft 状态允许为空。
"""
from __future__ import annotations

import argparse
import pathlib
import subprocess
import sys

from audit_spec import DEFAULT_MANIFEST, check_acceptance_evidence, load_audit_inputs


def run_barriers(manifest_path: str | pathlib.Path) -> int:
    manifest_path = pathlib.Path(manifest_path).resolve()
    try:
        manifest, spec_text, repo_root = load_audit_inputs(manifest_path)
    except ValueError as exc:
        for error in str(exc).splitlines():
            print(f"[FAIL] {error}", file=sys.stderr)
        return 1
    errors, _ = check_acceptance_evidence(manifest, spec_text, repo_root)
    if errors:
        for error in errors:
            print(f"[FAIL] {error}", file=sys.stderr)
        return 1
    barriers = manifest["barriers"]
    if not barriers:
        print("[SKIP] draft 规格未声明验收屏障")
        return 0
    for barrier in barriers:
        name = barrier["name"]
        print(f"[BARRIER] {name}", flush=True)
        try:
            completed = subprocess.run(barrier["command"], cwd=repo_root, check=False)
        except (OSError, ValueError) as exc:
            print(f"[FAIL] 屏障 '{name}' 无法启动: {exc}", file=sys.stderr)
            return 1
        if completed.returncode != 0:
            print(f"[FAIL] 屏障 '{name}' 退出码 {completed.returncode}", file=sys.stderr)
            return completed.returncode or 1
        print(f"[PASS] {name}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="core-spec 验收屏障运行器")
    parser.add_argument("manifest", nargs="?", default=None,
                        help=f"manifest 路径（默认脚本同目录 {DEFAULT_MANIFEST}）")
    args = parser.parse_args(argv)
    manifest_path = args.manifest or str(pathlib.Path(__file__).with_name(DEFAULT_MANIFEST))
    return run_barriers(manifest_path)


if __name__ == "__main__":
    sys.exit(main())
