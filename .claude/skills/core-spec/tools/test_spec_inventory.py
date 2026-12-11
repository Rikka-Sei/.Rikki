#!/usr/bin/env python3
"""Inventory behavior tests over neutral temporary directory fixtures."""
import json
import pathlib
import tempfile
import unittest
from unittest import mock

import spec_inventory


class InventoryTest(unittest.TestCase):
    def test_reports_zero_specs_before_specs_directory_exists(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            self.assertEqual(spec_inventory.collect(root), [])
            with self.assertRaisesRegex(FileNotFoundError, "项目目录不存在"):
                spec_inventory.collect(root / "unknown")

    def test_reports_invalid_manifest_without_skipping_other_specs(self):
        with tempfile.TemporaryDirectory() as tmp:
            specs = pathlib.Path(tmp) / "docs" / "specs"
            for name, manifest in (("alpha", "[]"), ("beta", '{"audit_baseline": "base-1"}')):
                spec = specs / name
                (spec / "tools").mkdir(parents=True)
                (spec / "spec.md").write_text("**版本:** 1.0\n", encoding="utf-8")
                (spec / "tools" / "audit_manifest.json").write_text(manifest, encoding="utf-8")
            alpha, beta = spec_inventory.collect(pathlib.Path(tmp))
            self.assertEqual(alpha["audit_baseline"], "invalid-manifest")
            self.assertEqual(beta["audit_baseline"], "base-1")

    def test_unreadable_spec_and_tool_do_not_hide_other_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            alpha = root / "docs" / "specs" / "alpha"
            beta = alpha.parent / "beta"
            alpha.mkdir(parents=True)
            beta.mkdir()
            (alpha / "spec.md").write_bytes(b"\xff")
            (beta / "spec.md").write_text("**版本:** 1.0", encoding="utf-8")
            fingerprint = spec_inventory.fingerprint

            def unreadable_tool(path):
                if path == alpha / "tools" / "audit_spec.py":
                    raise PermissionError(path)
                return fingerprint(path)

            with mock.patch.object(spec_inventory, "fingerprint", side_effect=unreadable_tool):
                bad, good = spec_inventory.collect(root)
            self.assertEqual(bad["spec_file_status"], "unreadable")
            self.assertEqual(bad["audit_spec.py"], "unreadable")
            self.assertTrue(any("无法读取工具指纹" in line for line in bad["diagnostics"]))
            self.assertEqual(good["spec_version"], "1.0")

    def test_reports_retired_directories_with_spec_artifacts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            specs = root / "docs" / "specs"
            (specs / "retired" / "reviews").mkdir(parents=True)
            (specs / "retired" / "history").mkdir()
            (specs / "retired" / "reviews" / "old.review.md").write_text("结论", encoding="utf-8")
            (specs / "unrelated").mkdir()
            row, = spec_inventory.collect(root)
            self.assertEqual(row["name"], "retired")
            self.assertEqual(row["spec_file_status"], "missing")
            self.assertTrue(row["orphaned"])
            self.assertEqual(row["retained_dirs"], ["reviews", "history"])

    def test_reports_historical_manifest_paths_and_accepts_external_configuration(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as external:
            root = pathlib.Path(tmp)
            external = pathlib.Path(external)
            external_spec = external / "forwarded.md"
            external_spec.write_text("# 外部规格", encoding="utf-8")
            specs = root / "docs" / "specs"
            older = specs / "legacy" / "tools"
            custom = specs / "custom" / "tools"
            older.mkdir(parents=True)
            custom.mkdir(parents=True)
            (older.parent / "spec.md").write_text("**版本:** 1.0", encoding="utf-8")
            (older / "spec.md").write_text("**版本:** 0.3", encoding="utf-8")
            for tool_dir, manifest in ((older, {"audit_baseline": "g0-design-v2", "spec_file": "spec.md",
                                               "repo_root": "../.."}),
                                       (custom, {"spec_file": str(external_spec), "repo_root": str(external)})):
                (tool_dir / "audit_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

            external_row, legacy_row = spec_inventory.collect(root)
            self.assertEqual(legacy_row["spec_version"], "1.0")
            self.assertEqual(legacy_row["manifest_paths"], {
                "spec_file": str(older / "spec.md"), "repo_root": str(specs),
            })
            self.assertTrue(any("与标准入口" in line for line in legacy_row["diagnostics"]))
            self.assertFalse(external_row["orphaned"])
            self.assertEqual(external_row["manifest_paths"]["spec_file"], str(external_spec))
            self.assertEqual(external_row["audit_baseline"], "unmarked")
            self.assertFalse(any("目标不存在" in line for line in external_row["diagnostics"]))

    def test_lists_spec_versions_and_local_tool_differences_without_writing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            specs = root / "docs" / "specs"
            templates = root / ".claude" / "skills" / "core-spec" / "templates" / "tools"
            templates.mkdir(parents=True)
            (templates / "audit_spec.py").write_text("template", encoding="utf-8")
            (specs / "alpha" / "tools").mkdir(parents=True)
            (specs / "alpha" / "spec.md").write_text(
                "**版本:** 1.2（决策基线）\n**状态:** Draft（待接线）\n"
                "## 1. 背景与目标\n### 1.0 设计图景\n入口\n", encoding="utf-8")
            (specs / "alpha" / "tools" / "audit_spec.py").write_text(
                "custom", encoding="utf-8")
            (specs / "beta").mkdir(parents=True)
            (specs / "beta" / "spec.md").write_text(
                "**状态:** Authoritative\n", encoding="utf-8")
            (specs / "not-a-spec.md").write_text("hello", encoding="utf-8")
            before = sorted((str(p.relative_to(root)), p.read_bytes())
                            for p in root.rglob("*") if p.is_file())
            result = spec_inventory.collect(root)
            after = sorted((str(p.relative_to(root)), p.read_bytes())
                           for p in root.rglob("*") if p.is_file())
            self.assertEqual(before, after)
            self.assertEqual([r["name"] for r in result], ["alpha", "beta"])
            self.assertEqual(result[0]["spec_version"], "1.2")
            self.assertEqual(result[0]["status"], "Draft")
            self.assertEqual(result[0]["audit_spec.py"], "different")
            self.assertTrue(result[0]["design_view"])
            self.assertEqual(result[1]["spec_version"], "unmarked")
            self.assertEqual(result[1]["audit_spec.py"], "missing")
            self.assertFalse(result[1]["design_view"])

    def test_reports_independent_audit_baselines(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            template = root / ".claude" / "skills" / "core-spec" / "templates" / "tools"
            local = root / "docs" / "specs" / "alpha" / "tools"
            template.mkdir(parents=True)
            local.mkdir(parents=True)
            (local.parent / "spec.md").write_text("**版本:** 0.4", encoding="utf-8")
            (template / "audit_manifest.json").write_text(json.dumps({"audit_baseline": "template-1"}), encoding="utf-8")
            (local / "audit_manifest.json").write_text(json.dumps({"audit_baseline": "baseline-0"}), encoding="utf-8")
            row, = spec_inventory.collect(root)
            self.assertEqual(row["spec_version"], "0.4")
            self.assertEqual(row["audit_baseline"], "baseline-0")
            self.assertEqual(row["template_audit_baseline"], "template-1")

    def test_empty_design_view_is_not_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            spec = root / "docs" / "specs" / "beta" / "spec.md"
            spec.parent.mkdir(parents=True)
            spec.write_text("## 1. 背景与目标\n### 1.0 设计图景\n\n### 1.1 目标\n", encoding="utf-8")
            row, = spec_inventory.collect(root)
            self.assertFalse(row["design_view"])

    def test_design_view_is_located_under_the_first_chapter(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            spec = root / "docs" / "specs" / "alpha" / "spec.md"
            spec.parent.mkdir(parents=True)
            spec.write_text("## 1. 项目背景\n入口说明。\n## 5. 错误模型\n"
                            "### 1.0 设计图景\n入口到结果。\n", encoding="utf-8")
            row, = spec_inventory.collect(root)
            self.assertFalse(row["design_view"])
            spec.write_text("## 1. 项目背景\n### 1.0 设计图景\n入口到结果。\n", encoding="utf-8")
            row, = spec_inventory.collect(root)
            self.assertTrue(row["design_view"])

    def test_metadata_comes_from_visible_preamble_and_design_uses_markdown_boundaries(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            spec = root / "docs" / "specs" / "beta" / "spec.md"
            spec.parent.mkdir(parents=True)
            spec.write_bytes((
                "<!--\n**版本:** 77.0\n**状态:** Authoritative\n-->\n"
                "~~~~markdown\n## 示例\n**版本:** 99.0\n**状态:** Authoritative\n"
                "### 1.0 设计图景\n示例正文\n~~~~\n"
                "- 示例元数据\n  **版本:** 66.0\n  **状态:** Authoritative\n\n"
                "**版本**：1.2.3-rc.1+linux\n  **状态**：Draft（待验证）\n"
                "## 1. 背景与目标 ##\n"
                "### 1.0 设计图景 ###\n"
                "~~~text\n入口\n+-- 返回结果\n~~~~\n"
                "### 1.1 目标\n**状态:** Authoritative\n"
            ).replace("\n", "\r\n").encode("utf-8"))
            row, = spec_inventory.collect(root)
            self.assertEqual(row["spec_version"], "1.2.3-rc.1+linux")
            self.assertEqual(row["status"], "Draft")
            self.assertTrue(row["design_view"])

    def test_comments_and_front_matter_do_not_supply_spec_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            spec = root / "docs" / "specs" / "beta" / "spec.md"
            spec.parent.mkdir(parents=True)
            spec.write_text(
                "---\nstatus: Draft\nexample: |\n  **版本:** 0.2\n  **状态:** Draft\n---\n"
                "# 示例\n## 1. 背景与目标\n### 1.0 设计图景\n<!-- 待补 -->\n"
                "### 1.1 目标\n- 一个目标。\n",
                encoding="utf-8",
            )
            row, = spec_inventory.collect(root)
            self.assertEqual(row["spec_version"], "unmarked")
            self.assertEqual(row["status"], "unmarked")
            self.assertFalse(row["design_view"])

    def test_identical_template_and_missing_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            templates = root / ".claude" / "skills" / "core-spec" / "templates" / "tools"
            templates.mkdir(parents=True)
            (templates / "audit_spec.py").write_text("same", encoding="utf-8")
            path = root / "docs" / "specs" / "gamma"
            (path / "tools").mkdir(parents=True)
            (path / "spec.md").write_text("# alpha", encoding="utf-8")
            (path / "tools" / "audit_spec.py").write_text("same", encoding="utf-8")
            (templates / "spec_markdown.py").write_text("scanner", encoding="utf-8")
            row, = spec_inventory.collect(root)
            self.assertEqual(row["audit_spec.py"], "same")
            self.assertEqual(row["test_audit_spec.py"], "missing")
            self.assertEqual(row["spec_markdown.py"], "missing")
            self.assertEqual(row["spec_markdown.py_template_hash"],
                             spec_inventory.fingerprint(templates / "spec_markdown.py"))


if __name__ == "__main__":
    unittest.main()
