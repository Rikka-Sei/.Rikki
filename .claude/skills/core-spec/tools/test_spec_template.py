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

import spec_inventory
import spec_review

SHARED_TOOLS = pathlib.Path(__file__).resolve().parent
TEMPLATES = SHARED_TOOLS.parent / "templates"


def filled_template() -> str:
    template = (TEMPLATES / "spec.md").read_text(encoding="utf-8")
    body = re.sub(r"<!--.*?-->", "", template, flags=re.DOTALL)
    return re.sub(r"\[[^\]\n]+\]", "示例", body).replace(
        "AC-001 示例", "AC-001 核对 REQ-001 的结果")


class SpecTemplateTest(unittest.TestCase):
    def test_copied_template_runs_from_spec_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            spec_dir = root / "docs" / "specs" / "example"
            tools = spec_dir / "tools"
            shutil.copytree(TEMPLATES / "tools", tools, ignore=shutil.ignore_patterns("__pycache__"))
            body = filled_template()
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

    def test_dialect_forms_agree_across_copied_audit_inventory_and_review(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            spec_dir = root / "docs" / "specs" / "example"
            tools = spec_dir / "tools"
            shutil.copytree(TEMPLATES / "tools", tools, ignore=shutil.ignore_patterns("__pycache__"))
            spec_file = spec_dir / "spec.md"
            body = filled_template().replace("**状态:** Draft", "**状态**：Draft").replace(
                "### 1.0 设计图景\n\n示例\n\n示例", (
                    "  ###\t1.0\t设计图景 ###\n\n~~~~text\n入口\n+-- 返回结果\n~~~~~"
                )
            ).replace("- REQ-001 示例\n  示例\n  示例", (
                "| 需求 | 契约 |\n| --- | --- |\n| REQ-001 | 返回结果 |"
            ))
            body = re.sub(r"^## (.+)$", r"## \1 ##", body, flags=re.MULTILINE)
            example = (
                "---\ntitle: 示例\nstatus: Authoritative\n---\n\n"
                "> <!-- ORACLE:quoted BEGIN -->\n> ~~~haskell\n> module Oracle where\n"
                "> ~~~\n> <!-- ORACLE:quoted END -->\n\n"
                "~~~~markdown\n## 示例\n**状态:** Authoritative\n"
                "```mermaid\nstateDiagram-v2\n[*] --> Idle\n```\n~~~~\n"
            )
            model = (
                "\n<!-- ORACLE:current BEGIN -->\n~~~haskell\nmodule Oracle where\n"
                "-- 行内 ``` 留在注释里\nvalue = True\n~~~~\n<!-- ORACLE:current END -->\n"
                "~~~ORACLE-LABEL:current\nstate Idle = 初始\n~~~~\n"
                "<!-- RENDERED-ORACLE:current BEGIN -->\n~~~mermaid \n"
                "stateDiagram-v2\n[*] --> Idle\n~~~~\n<!-- RENDERED-ORACLE:current END -->\n"
            )
            spec_file.write_bytes((example + body + model).replace("\n", "\r\n").encode("utf-8"))

            audit = subprocess.run([sys.executable, "tools/audit_spec.py"], cwd=spec_dir,
                                   capture_output=True, text=True, check=False)
            self.assertEqual(audit.returncode, 0, audit.stdout + audit.stderr)
            row, = spec_inventory.collect(root)
            self.assertEqual(row["status"], "Draft")
            self.assertTrue(row["design_view"])
            document = spec_file.read_text(encoding="utf-8")
            machines = spec_review.machine_blocks(document, "Oracle")
            self.assertEqual(list(machines), ["current"])
            self.assertIn("value = True", machines["current"])
            self.assertIn("返回结果", spec_review.design_view(document))
