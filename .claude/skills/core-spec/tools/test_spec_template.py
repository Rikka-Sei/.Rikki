#!/usr/bin/env python3
"""按发布模板创建临时规格，验证文档中的三条本地命令。"""
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

TEMPLATES = pathlib.Path(__file__).resolve().parents[1] / "templates"


class SpecTemplateTest(unittest.TestCase):
    def test_copied_template_runs_from_spec_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            spec_dir = root / "docs" / "specs" / "example"
            tools = spec_dir / "tools"
            shutil.copytree(TEMPLATES / "tools", tools, ignore=shutil.ignore_patterns("__pycache__"))
            template = (TEMPLATES / "spec.md").read_text(encoding="utf-8")
            body = re.sub(r"<!--.*?-->", "", template, flags=re.DOTALL)
            body = re.sub(r"\[[^\]\n]+\]", "示例", body).replace(
                "AC-001 示例", "AC-001 核对 REQ-001 的结果")
            spec_file = spec_dir / "spec.md"
            spec_file.write_text(body, encoding="utf-8")

            def run(script):
                return subprocess.run([sys.executable, f"tools/{script}"], cwd=spec_dir,
                                      capture_output=True, text=True, check=False)

            for script in ("test_audit_spec.py", "audit_spec.py", "barriers.py"):
                with self.subTest(draft_script=script):
                    result = run(script)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("[SKIP] draft", run("barriers.py").stdout)

            source = root / "src" / "example_test.go"
            source.parent.mkdir()
            source.write_text('package example\nimport "testing"\nfunc TestExample(t *testing.T) {}\n',
                              encoding="utf-8")
            spec_file.write_text(body.replace("**状态:** Draft", "**状态:** Authoritative"), encoding="utf-8")
            manifest_path = tools / "audit_manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest.update(
                spec_status="authoritative",
                test_anchors=[{"name": "TestExample", "source_globs": ["src/*_test.go"]}],
                barriers=[{"name": "从项目根执行", "command": [
                    sys.executable, "-c",
                    "from pathlib import Path; assert Path('src/example_test.go').is_file()",
                ]}],
            )
            manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
            for script in ("audit_spec.py", "barriers.py"):
                with self.subTest(authoritative_script=script):
                    result = run(script)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

            manifest["barriers"][0]["command"] = [sys.executable, "-c", "raise SystemExit(7)"]
            manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
            result = run("barriers.py")
            self.assertEqual(result.returncode, 7, result.stdout + result.stderr)
