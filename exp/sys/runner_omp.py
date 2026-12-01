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
        elif (
            isinstance(evt.get("delta"), str)
            and isinstance(evt.get("type"), str)
            and evt["type"].endswith("text_delta")
        ):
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
    proc = subprocess.run(
        ["git", "-C", str(repo_root), "worktree", "remove", "--force", str(wt_path)],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        detail = proc.stderr.strip() or proc.stdout.strip() or f"exit={proc.returncode}"
        print(f"WARNING: 清理临时 worktree 失败 ({wt_path}): {detail}", file=sys.stderr)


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
