#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import math
import sys
import tempfile
from pathlib import Path

EXP_DIR = Path(__file__).resolve().parents[1]


def _as_float(metrics: dict, key: str) -> float | None:
    val = metrics.get(key)
    if val is None or isinstance(val, bool):
        return None
    try:
        out = float(val)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(out):
        return None
    return out


def _as_int(metrics: dict, key: str) -> int | None:
    val = metrics.get(key)
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, float) and (not math.isfinite(val) or not val.is_integer()):
        return None
    try:
        return int(val)
    except (TypeError, ValueError, OverflowError):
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
    bad_nan = {
        "disqualifiers_triggered": [],
        "metrics": {
            **good["metrics"],
            "modeled_rules_ratio": float("nan"),
            "conflict_detection_recall": float("inf"),
            "unmodeled_critical_behaviors": 0.5,
            "false_green_count": float("nan"),
        },
    }
    ok_nan, _, fnan = evaluate_record(bad_nan, rubric)
    expected_nan_gates = {
        "expressiveness:modeled_rules_ratio_unverified_or_lt1",
        "precision:conflict_detection_recall_unverified_or_lt1",
        "expressiveness:unmodeled_critical_behaviors_unverified_or_gt0",
        "precision:false_green_count_unverified_or_gt0",
    }
    if ok_nan or not expected_nan_gates.issubset(set(fnan)):
        print(f"CORE-SPEC SCORER SELF-TEST FAILED (nan/non-int): {fnan}", file=sys.stderr)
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
