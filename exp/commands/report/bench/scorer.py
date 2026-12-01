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
        encoding="utf-8",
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
    has_expand = bool(re.search(r"(展开|(?<![A-Za-z0-9_])detail(?![A-Za-z0-9_])|追问|查看完整)", text))

    failed: list[str] = []
    if task_id not in TASK_FACTS:
        failed.append(f"unknown_task_id={task_id}")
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
    no_expand_b = (
        "恢复修订入口 philata_collection_restore_revision 先更新主表再记录历史（先提交再写修订）。\n"
        "若写修订失败，主表已改不会回滚。\n"
        "公开查询入口 philata_handler_collection_detail 返回 200 或 404。\n"
    )
    ok_ne, m_ne, f_ne = score_case("B-philata-mechanics", no_expand_b)
    if ok_ne or m_ne["has_expand_hint"] is not False or "missing_expand_hint" not in f_ne:
        print(f"REPORT SCORER SELF-TEST FAILED (expand false positive): {m_ne}, {f_ne}", file=sys.stderr)
        return 1
    ok_unk, _, f_unk = score_case("UNKNOWN-TASK", good_a)
    if ok_unk or "unknown_task_id=UNKNOWN-TASK" not in f_unk:
        print(f"REPORT SCORER SELF-TEST FAILED (unknown task_id): {f_unk}", file=sys.stderr)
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
