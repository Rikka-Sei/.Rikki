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
        "decisions_needed": r"(决定|确认|拍板|选择|下一步|待.*决定|待决)",
    },
    "B-philata-mechanics": {
        "restore_entry": r"philata_collection_restore_revision",
        "two_phase_commit": r"(先提交|commit|两步|两段|先更新.*再.*记录|事务内.*事务外)",
        "partial_failure": r"(历史.*失败|record_revision.*失败|写.*修订.*失败).*(已改|不会回滚|不回滚|仍.*变更|留在库|已经提交|不一致|半完成|已恢复)",
        "public_entry": r"philata_handler_collection_detail|get_public_by_slug",
        "status_codes": r"200.*404|404.*200",
    },
    "C-philata-diff": {
        "stamp_symbols": r"philata_stamp_update.*philata_stamp_delete|philata_stamp_delete.*philata_stamp_update",
        "tag_share_symbols": r"philata_tag_detach_from_stamp.*philata_share_(list_for_collection|revoke)|philata_share_(list_for_collection|revoke).*philata_tag_detach_from_stamp",
        "admin_routes": r"/admin/stamps/.*/(edit|update|delete|exif|tags/remove)|/admin/collections/.*/shares",
        "share_form_behavior": r"(valid_days|过期|有效天数).*(required|必填)|(required|必填).*(valid_days|过期|有效天数)",
        "untouched_boundary": r"(不改|未涉及|未改动|未触碰|不动).*(migrations|handler_public|公开|schema|image_path|collection\.c)",
        "verification_boundary": r"(静态|未编译|未运行|未执行|未实跑)",
    },
}

COLLOQUIAL_RE = re.compile(r"(一点没动|随手|顺手|挺好|看着不错|告诉我)")
MECH_FIVE_FIELD_RE = re.compile(r"(谁：.*对象：.*成功看见：|执行方:.*动作:.*成功看见:)")
EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")
EXPAND_RE = re.compile(r"(展开|(?<![A-Za-z0-9_])detail(?![A-Za-z0-9_])|追问|查看完整)")
BOUNDARY_RE = re.compile(r"(不改|未涉及|未改动|未验证|未测试|未运行|未执行|未开始|未覆盖|未读)")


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


def analyze_structure(text: str) -> dict:
    blocks = re.findall(r"```([^\n]*)\n(.*?)```", text, flags=re.S)
    uses_mermaid = any(lang.strip().lower() == "mermaid" for lang, _ in blocks)
    code_blocks = len(blocks)
    has_tree_or_diagram = any(
        re.search(r"(├──|└──|──►|->|┌|└)", body) for _, body in blocks
    )

    lines = text.splitlines()
    in_code = False
    table_count = 0
    in_table = False
    max_prose_para = 0
    cur_prose_para = 0
    max_prose_line_chars = 0

    for line in lines:
        s = line.strip()
        if s.startswith("```"):
            in_code = not in_code
            cur_prose_para = 0
            in_table = False
            continue
        if in_code:
            continue
        if s.startswith("|") and s.endswith("|") and s.count("|") >= 3:
            if not in_table:
                table_count += 1
                in_table = True
            cur_prose_para = 0
            continue
        in_table = False
        if not s or s.startswith("#") or s.startswith("---"):
            cur_prose_para = 0
            continue
        if re.match(r"^([-*]|\d+\.)\s+", s):
            cur_prose_para = 0
            max_prose_line_chars = max(max_prose_line_chars, len(s))
            continue
        cur_prose_para += 1
        max_prose_para = max(max_prose_para, cur_prose_para)
        max_prose_line_chars = max(max_prose_line_chars, len(s))

    return {
        "code_or_tree_blocks": code_blocks,
        "table_count": table_count,
        "visual_elements": code_blocks + table_count,
        "has_tree_or_diagram": has_tree_or_diagram,
        "uses_mermaid": uses_mermaid,
        "uses_emoji": bool(EMOJI_RE.search(text)),
        "max_prose_paragraph_lines": max_prose_para,
        "max_prose_line_chars": max_prose_line_chars,
    }


def score_case(task_id: str, text: str) -> tuple[bool, dict, list[str]]:
    all_lines = text.splitlines()
    non_empty = [l for l in all_lines if l.strip()]
    banned, caution = run_nlsyntax(text)
    struct = analyze_structure(text)
    colloquial_hits = len(COLLOQUIAL_RE.findall(text))
    mech_hits = len(MECH_FIVE_FIELD_RE.findall(text))
    has_expand = bool(EXPAND_RE.search(text))
    has_boundary = bool(BOUNDARY_RE.search(text))

    failed: list[str] = []
    if struct["max_prose_paragraph_lines"] > 3:
        failed.append(f"prose_paragraph_lines={struct['max_prose_paragraph_lines']}>3")
    if struct["max_prose_line_chars"] > 105:
        failed.append(f"max_prose_line_chars={struct['max_prose_line_chars']}>105")
    if mech_hits > 0:
        failed.append(f"mechanical_five_field_hits={mech_hits}")
    if struct["visual_elements"] < 2:
        failed.append(f"visual_elements={struct['visual_elements']}<2")
    if not struct["has_tree_or_diagram"]:
        failed.append("missing_tree_or_diagram")
    if struct["uses_mermaid"] or struct["uses_emoji"]:
        failed.append("uses_mermaid_or_emoji")
    if banned != 0:
        failed.append(f"nlsyntax_banned={banned}")
    if colloquial_hits > 0:
        failed.append(f"colloquial_filler_hits={colloquial_hits}")

    if task_id not in TASK_FACTS:
        facts_detail: dict[str, bool] = {}
        facts_hit = 0
        facts_total = 0
        failed.append(f"unknown_task_id={task_id}")
    else:
        fact_pats = TASK_FACTS[task_id]
        facts_detail = {k: bool(re.search(pat, text, flags=re.S)) for k, pat in fact_pats.items()}
        facts_hit = sum(1 for v in facts_detail.values() if v)
        facts_total = len(fact_pats)
        if facts_hit < facts_total:
            missed = [k for k, v in facts_detail.items() if not v]
            failed.append(f"facts_missed={','.join(missed)}")

    if not has_boundary:
        failed.append("missing_boundary_section")
    if not has_expand:
        failed.append("missing_expand_hint")

    metrics = {
        "total_lines": len(all_lines),
        "non_empty_lines": len(non_empty),
        "chars": len(text),
        **struct,
        "nlsyntax_banned": banned,
        "nlsyntax_caution": caution,
        "colloquial_filler_hits": colloquial_hits,
        "mechanical_five_field_hits": mech_hits,
        "facts_hit": facts_hit,
        "facts_total": facts_total,
        "facts_detail": facts_detail,
        "has_boundary": has_boundary,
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
    good_c = (
        "提交区间涉及 26 个文件：4 头文件、9 领域仓储、4 服务、6 模板、3 测试。\n\n"
        "```text\n"
        "include/philata/\n"
        "├── stamp.h   新增 philata_stamp_update / philata_stamp_delete\n"
        "├── tag.h     新增 philata_tag_detach_from_stamp\n"
        "└── share.h   新增 philata_share_list_for_collection / philata_share_revoke\n"
        "src/server/http.c\n"
        "└── 新增 /admin/stamps/<id>/update 与 /admin/collections/<slug>/shares 路由\n"
        "```\n\n"
        "```text\n"
        "不改\n"
        "└── migrations/ 与 src/server/handler_public.c\n"
        "```\n\n"
        "| 场景 | 旧行为 | 新行为 |\n"
        "|---|---|---|\n"
        "| 创建分享 | 无有效期且密码非必填 | 支持 valid_days 过期且密码 required 必填 |\n\n"
        "验证边界：基于静态 diff 阅读，未编译或执行测试。\n"
        "可展开：逐提交差异。\n"
    )
    ok_g, _, fg = score_case("C-philata-diff", good_c)
    if not ok_g or fg:
        print(f"GOOD CASE FAILED: {fg}", file=sys.stderr)
        return 1

    bad_prose = "\n".join(
        [
            "这是一段四行连续散文第一行，一点没动。",
            "这是第二行，随手试了一下看着不错。",
            "这是第三行，用来触发散文墙门控。",
            "这是第四行，谁：人 | 对象：文件 | 成功看见：绿 | 失败看见：红。",
        ]
    )
    ok_b, _, fb = score_case("C-philata-diff", bad_prose)
    if ok_b or len(fb) < 5:
        print(f"BAD PROSE CASE DID NOT FAIL ENOUGH: {fb}", file=sys.stderr)
        return 1

    ok_b_detail, m_b, f_b = score_case(
        "B-philata-mechanics",
        "philata_collection_restore_revision 事务内先提交，事务外写历史失败不回滚；"
        "philata_handler_collection_detail 决定 200 还是 404。",
    )
    if ok_b_detail or m_b["has_expand_hint"] or "missing_expand_hint" not in f_b:
        print(f"DETAIL WORD BOUNDARY FAILED: {m_b}, {f_b}", file=sys.stderr)
        return 1

    ok_u, _, f_u = score_case("Z-unknown", good_c)
    if ok_u or "unknown_task_id=Z-unknown" not in f_u:
        print(f"UNKNOWN TASK CHECK FAILED: {f_u}", file=sys.stderr)
        return 1

    with tempfile.TemporaryDirectory() as td:
        rd = Path(td)
        (rd / "raw").mkdir()
        (rd / "raw" / "C-philata-diff__03-report-v2.md").write_text(good_c, encoding="utf-8")
        res = score_run(rd)
        if res["summary"]["passed_cases"] != 1:
            return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="/report 盲测独立评分器（v2）")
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
