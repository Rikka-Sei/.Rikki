from __future__ import annotations

import importlib.util
import json
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
EXP_SYS = REPO_ROOT / "exp" / "sys"
if str(EXP_SYS) not in sys.path:
    sys.path.insert(0, str(EXP_SYS))


def _load_exp_cli():
    # Running `unittest exp/sys/tests/test_runner_omp.py` from repo root binds
    # sys.modules["exp"] to the top-level `exp/` namespace package first.
    spec = importlib.util.spec_from_file_location("exp_sys_cli", EXP_SYS / "exp.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


exp_cli = _load_exp_cli()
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

    def test_extract_assistant_text_handles_null_type_and_remove_worktree_warns(self) -> None:
        jsonl = json.dumps({"type": None, "delta": "chunk"})
        self.assertEqual(runner_omp.extract_assistant_text(jsonl, "json"), jsonl)

        import io
        from contextlib import redirect_stderr

        buf = io.StringIO()
        with redirect_stderr(buf):
            runner_omp._remove_worktree(self.repo_root, self.repo_root / "nonexistent-wt")
        self.assertTrue(buf.getvalue().strip())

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
