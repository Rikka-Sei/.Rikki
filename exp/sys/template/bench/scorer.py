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
