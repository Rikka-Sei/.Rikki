from __future__ import annotations

import importlib.util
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

import schema  # noqa: E402


def _load_exp_cli():
    # Running `unittest exp/sys/tests/test_exp.py` from repo root binds
    # sys.modules["exp"] to the top-level `exp/` namespace package first.
    spec = importlib.util.spec_from_file_location("exp_sys_cli", EXP_SYS / "exp.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


exp_cli = _load_exp_cli()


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

    def test_schema_handles_unhashable_fields_and_invalid_score_counts(self) -> None:
        meta_errs = schema.validate_meta(
            {
                "schema_version": "1.0",
                "category": "commands",
                "name": "demo",
                "target": ".claude/commands/demo.md",
                "status": ["active"],
                "created": "2026-12-01",
            },
            "commands",
            "demo",
        )
        self.assertTrue(any("status" in e for e in meta_errs))

        cand_mode_errs = schema.validate_candidate(
            {"id": "00-base", "label": "base", "mode": ["omp"]},
            "00-base",
        )
        self.assertTrue(any("mode" in e for e in cand_mode_errs))

        cand_ws_errs = schema.validate_candidate(
            {
                "id": "00-base",
                "label": "base",
                "mode": "omp",
                "workspace_mode": {"kind": "readonly"},
            },
            "00-base",
        )
        self.assertTrue(any("workspace_mode" in e for e in cand_ws_errs))

        score_bool_errs = schema.validate_scores(
            {
                "schema_version": "1.0",
                "experiment": "commands/demo",
                "run_id": "r1",
                "runner": "test",
                "summary": {"total_cases": True, "passed_cases": -1},
                "results": [],
            }
        )
        self.assertTrue(any("total_cases" in e for e in score_bool_errs))
        self.assertTrue(any("passed_cases" in e for e in score_bool_errs))

    def test_new_rejects_invalid_created_date(self) -> None:
        with self.assertRaises(ValueError):
            exp_cli.create_experiment(self.exp_root, "skills", "bad-date", created="2026/12/01")
        with self.assertRaises(ValueError):
            exp_cli.create_experiment(self.exp_root, "skills", "bad-date-2", created="not-a-date")


if __name__ == "__main__":
    unittest.main()
