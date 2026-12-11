#!/usr/bin/env python3
"""评审材料与留档新鲜度回归测试。"""
import contextlib
import io
import json
import pathlib
import re
import tempfile
import unittest
from unittest import mock

import spec_review


SPEC = """## 1. 背景与目标
### 1.0 设计图景
入口 -> 操作者检查对象 -> 返回结果
## 3. 系统模型与状态机
<!-- SEMANTICS:alpha BEGIN -->
```haskell
module Semantics where
```
<!-- SEMANTICS:alpha END -->
```LABEL:alpha
state Idle = 空闲
```
"""


class ReviewDesignTest(unittest.TestCase):
    def setUp(self):
        work = self.enterContext(tempfile.TemporaryDirectory())
        self.root = pathlib.Path(work)
        self.spec_dir = self.root / "docs" / "specs" / "sample"
        self.spec_dir.mkdir(parents=True)
        self.spec_file = self.spec_dir / "spec.md"
        self.spec_file.write_text(SPEC, encoding="utf-8")
        self.reviews = self.spec_dir / "reviews"
        self.findings = self.root / "findings.md"
        self.enterContext(mock.patch.object(spec_review.spec_barrier, "REPO_ROOT", self.root))
        self.enterContext(mock.patch.object(spec_review.spec_barrier, "SCRATCH_ROOT",
                                            self.root / ".tmp" / "core-spec"))

    def run_review(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            result = spec_review.main([str(self.spec_dir), *argv])
        return result, out.getvalue()

    def emit(self, oracle=False):
        result, output = self.run_review("--emit", *(["--oracle"] if oracle else []))
        self.assertEqual(result, 0, output)
        name = "alpha.oracle.prompt.md" if oracle else "alpha.prompt.md"
        return (self.reviews / name).read_text(encoding="utf-8")

    def hash_line(self, prompt):
        return re.search(r"hash: [0-9a-f]{16}", prompt)[0]

    def write_findings(self, prompt, body):
        self.findings.write_text(f"{self.hash_line(prompt)}\n{body}", encoding="utf-8")

    def test_design_change_invalidates_review_without_refreshing_old_findings(self):
        self.write_findings(self.emit(), "逐事件已核对，无阻断项。")
        self.assertEqual(self.run_review("--record", str(self.findings))[0], 0)
        self.assertEqual(self.run_review("--check")[0], 0)
        old_review = (self.reviews / "alpha.review.md").read_bytes()

        self.spec_file.write_text(SPEC.replace("返回结果", "返回错误"), encoding="utf-8")
        self.emit()
        code, output = self.run_review("--record", str(self.findings))
        self.assertNotEqual(code, 0, output)
        self.assertIn("findings 哈希已过期", output)
        self.assertEqual((self.reviews / "alpha.review.md").read_bytes(), old_review)
        self.assertNotEqual(self.run_review("--check")[0], 0)

    def test_record_requires_reviewed_hash_and_nonempty_findings(self):
        prompt = self.emit()
        for findings, message in (
            ("逐事件已核对。", "findings 首行"),
            (f"{self.hash_line(prompt)}\n \t\n", "findings 缺少评审结论"),
        ):
            with self.subTest(message=message):
                self.findings.write_text(findings, encoding="utf-8")
                code, output = self.run_review("--record", str(self.findings))
                self.assertNotEqual(code, 0, output)
                self.assertIn(message, output)
                self.assertFalse((self.reviews / "alpha.review.md").exists())

    def test_check_rejects_empty_review_and_blocking_item(self):
        prompt = self.emit()
        review_path = self.reviews / "alpha.review.md"
        review_path.write_text(f"{self.hash_line(prompt)}\n---\n \t\n", encoding="utf-8")
        code, output = self.run_review("--check")
        self.assertNotEqual(code, 0, output)
        self.assertIn("缺少评审结论", output)

        self.write_findings(prompt, "逐事件核对完成。\nBLOCKING: 缺少失败后继。")
        self.assertEqual(self.run_review("--record", str(self.findings))[0], 0)
        code, output = self.run_review("--check")
        self.assertNotEqual(code, 0, output)
        self.assertIn("缺少失败后继", output)

    def test_emit_contains_design_view(self):
        self.assertIn("操作者检查对象", self.emit())

    def test_emit_keeps_misplaced_design_view_in_the_spec_prose(self):
        spec = SPEC.replace("## 1. 背景与目标", "## 5. 错误模型")
        self.spec_file.write_text(spec, encoding="utf-8")
        prompt = self.emit()
        self.assertIn("设计图景缺失", prompt)
        self.assertIn("### 1.0 设计图景", prompt)
    def test_prune_only_removes_generated_files_for_retired_machines(self):
        oracle = (SPEC.replace("SEMANTICS:", "ORACLE:")
                  .replace("LABEL:", "ORACLE-LABEL:")
                  .replace("module Semantics where", "module Oracle where"))
        self.spec_file.write_text(SPEC + oracle, encoding="utf-8")
        for flags in ((), ("--oracle",)):
            self.write_findings(self.emit(oracle=bool(flags)), "逐事件核对完成。")
            self.assertEqual(self.run_review("--record", str(self.findings), *flags)[0], 0)
        (self.reviews / "alpha.prompt.md").write_text(
            "# 评审材料：alpha（语义哈希 0123456789abcdef）\n", encoding="utf-8")
        (self.reviews / "notes.review.md").write_text("人工笔记\n", encoding="utf-8")
        preserved = {"notes.review.md"}
        pointer = self.reviews / "pointer.review.md"
        external = self.root / "external.review.md"
        external.write_text("name: pointer\nhash: 0123456789abcdef\n---\n已评审。\n", encoding="utf-8")
        try:
            pointer.symlink_to(external)
        except OSError:
            pass  # Windows 上创建链接可能需要额外权限。
        else:
            preserved.add(pointer.name)
        self.spec_file.write_text(oracle, encoding="utf-8")

        code, output = self.run_review("--prune")
        self.assertEqual(code, 0, output)
        self.assertIn("[可清理] reviews/alpha.review.md", output)
        self.assertIn("[可清理] reviews/alpha.prompt.md", output)
        self.assertTrue((self.reviews / "alpha.review.md").is_file())

        code, output = self.run_review("--prune", "--apply")
        self.assertEqual(code, 0, output)
        self.assertEqual({path.name for path in self.reviews.iterdir()},
                         preserved | {"alpha.oracle.prompt.md", "alpha.oracle.review.md"})

        self.spec_file.write_text("# 规格\n模型已退役。\n", encoding="utf-8")
        self.assertEqual(self.run_review("--prune", "--apply")[0], 0)
        code, output = self.run_review("--prune", "--apply")
        self.assertEqual(code, 0, output)
        self.assertIn("0 份", output)
        self.assertEqual({path.name for path in self.reviews.iterdir()}, preserved)

    def test_prune_preserves_outdated_reviews_and_models_hidden_by_markdown(self):
        self.write_findings(self.emit(), "逐事件核对完成。")
        self.assertEqual(self.run_review("--record", str(self.findings))[0], 0)
        review = self.reviews / "alpha.review.md"
        previous = review.read_bytes()
        for spec in (SPEC.replace("返回结果", "返回错误"), "# 规格\n\n<pre>\n" + SPEC):
            with self.subTest(spec=spec):
                self.spec_file.write_text(spec, encoding="utf-8")
                code, output = self.run_review("--prune", "--apply")
                self.assertEqual(code, 0, output)
                self.assertEqual(review.read_bytes(), previous)

        self.spec_file.write_text(SPEC.replace("<!-- SEMANTICS:alpha END -->", ""), encoding="utf-8")
        code, output = self.run_review("--prune", "--apply")
        self.assertNotEqual(code, 0, output)
        self.assertEqual(review.read_bytes(), previous)

    def test_prune_reports_legacy_nested_files_before_and_after_renaming(self):
        group = self.reviews / "group"
        group.mkdir(parents=True)
        review = group / "machine.review.md"
        prompt = group / "machine.prompt.md"
        review.write_text("name: group/machine\nhash: 0123456789abcdef\n---\n已评审。\n", encoding="utf-8")
        prompt.write_text("# 评审材料：group/machine（语义哈希 0123456789abcdef）\n", encoding="utf-8")
        self.spec_file.write_text(SPEC.replace("alpha", "group/machine"), encoding="utf-8")
        for expected, spec in ((1, self.spec_file.read_text(encoding="utf-8")), (0, SPEC)):
            with self.subTest(expected=expected):
                self.spec_file.write_text(spec, encoding="utf-8")
                code, output = self.run_review("--prune", "--apply")
                self.assertEqual(code, expected, output)
                for path in (review, prompt):
                    self.assertIn(f"reviews/group/{path.name} 位于历史子目录", output)
                    self.assertTrue(path.is_file())

    def test_contract_changes_invalidate_both_generations(self):
        contract = ("\n## 4. 功能需求与接口契约\n\n"
                    "- REQ-001 接受请求。\n\n"
                    "~~~text\nSubmit(request: NewRequest)\n~~~~\n\n"
                    "## 5. 错误模型\n\n超时后保持等待。\n")
        for oracle in (False, True):
            with self.subTest(oracle=oracle):
                flags = ["--oracle"] if oracle else []
                spec = SPEC
                if oracle:
                    spec = (spec.replace("SEMANTICS:", "ORACLE:")
                            .replace("LABEL:", "ORACLE-LABEL:")
                            .replace("module Semantics where", "module Oracle where"))
                spec += contract
                self.spec_file.write_text(spec, encoding="utf-8")
                prompt = self.emit(oracle)
                self.assertIn("## 待评审的规格正文", prompt)
                self.assertIn("超时后保持等待。", prompt)
                self.assertIn("Submit(request: NewRequest)", prompt)
                self.write_findings(prompt, "已核对接口和错误模型。")
                self.assertEqual(self.run_review("--record", str(self.findings), *flags)[0], 0)
                self.assertEqual(self.run_review("--check", *flags)[0], 0)

                for original, replacement in (("超时后保持等待", "超时后立即终止"),
                                              ("NewRequest", "RetryRequest")):
                    with self.subTest(original=original):
                        self.spec_file.write_text(spec.replace(original, replacement),
                                                  encoding="utf-8")
                        code, output = self.run_review("--check", *flags)
                        self.assertEqual(code, 3 if oracle else 1, output)
                        self.assertIn("留档哈希过期", output)
                        self.assertNotEqual(self.hash_line(self.emit(oracle)), self.hash_line(prompt))
                        self.assertNotEqual(
                            self.run_review("--record", str(self.findings), *flags)[0], 0)

    def test_hidden_metadata_comments_and_generated_view_keep_review_fresh(self):
        spec = ("---\ntitle: 隐藏的文档元数据\n---\n\n" + SPEC
                + "\n## 5. 错误模型\n\n超时后返回 ErrTimeout。\n"
                "<!-- 隐藏的修订说明 -->\n"
                "<!-- RENDERED:alpha BEGIN -->\n"
                "~~~mermaid  \nstateDiagram-v2\n[*] --> GeneratedIdle\n~~~~\n"
                "<!-- RENDERED:alpha END -->\n")
        self.spec_file.write_text(spec, encoding="utf-8")
        prompt = self.emit()
        self.assertNotIn("隐藏的文档元数据", prompt)
        self.assertNotIn("隐藏的修订说明", prompt)
        self.assertNotIn("GeneratedIdle", prompt)
        self.write_findings(prompt, "已核对状态机。")
        self.assertEqual(self.run_review("--record", str(self.findings))[0], 0)
        edited = (spec.replace("隐藏的文档元数据", "修订后的文档元数据")
                  .replace("隐藏的修订说明", "另一段长度不同的隐藏批注\n第二行")
                  .replace("GeneratedIdle", "GeneratedReady"))
        self.spec_file.write_text(edited, encoding="utf-8")
        self.assertEqual(self.run_review("--check")[0], 0)
        self.assertEqual(self.hash_line(prompt), self.hash_line(self.emit()))

    def test_design_heading_ignores_html_comment_and_blockquote(self):
        fake_heading = ("<!--\n### 1.0 设计图景\n注释里的假图。\n-->\n"
                        "> ### 1.0 设计图景\n> 引用里的假图。\n\n")
        visible_heading = "   ###\t1.0\t设计图景 ###"
        spec = (fake_heading + SPEC.replace("### 1.0 设计图景", visible_heading)
                .replace("## 3. 系统模型与状态机", "\n系统模型与状态机\n----------------"))
        self.spec_file.write_text(spec, encoding="utf-8")
        self.assertEqual(spec_review.design_view(spec), "入口 -> 操作者检查对象 -> 返回结果\n\n")
        prompt = self.emit()
        self.assertNotIn("注释里的假图", prompt)
        self.assertIn("引用里的假图", prompt)

    def test_oracle_review_covers_design_with_markdown_fences(self):
        oracle = (SPEC.replace("SEMANTICS:", "ORACLE:").replace("```LABEL:", "```ORACLE-LABEL:")
                  .replace("module Semantics where", "module Oracle where"))
        design = "```text\n## 日志标题\n````\n入口 -> 操作者检查对象 -> 返回结果\n"
        oracle = ("~~~~markdown\n### 1.0 设计图景\n~~~\n示例章节\n~~~~\n\n"
                  + oracle.replace("入口 -> 操作者检查对象 -> 返回结果\n", design))
        self.spec_file.write_text(oracle, encoding="utf-8")
        self.assertEqual(spec_review.design_view(oracle), design)
        prompt = self.emit(oracle=True)
        self.assertIn("`````text\n" + design + "`````\n", prompt)
        design_excerpt = prompt.partition("## 待评审的规格正文")[0]
        self.assertNotIn("示例章节", design_excerpt)
        self.write_findings(prompt, "逐事件已核对。")
        self.assertEqual(self.run_review("--record", str(self.findings), "--oracle")[0], 0)
        self.assertEqual(self.run_review("--check", "--oracle")[0], 0)

        self.spec_file.write_text(oracle.replace("返回结果", "返回错误"), encoding="utf-8")
        code, output = self.run_review("--check", "--oracle")
        self.assertNotEqual(code, 0, output)
        self.assertIn("留档哈希过期", output)

    def test_oracle_review_rejects_unsafe_machine_name_before_writing(self):
        invalid_name = "group/machine"
        oracle = (SPEC.replace("SEMANTICS:alpha", f"ORACLE:{invalid_name}")
                  .replace("module Semantics where", "module Oracle where"))
        self.spec_file.write_text(oracle, encoding="utf-8")
        for args in (("--emit",), ("--record", str(self.findings))):
            with self.subTest(args=args):
                code, output = self.run_review("--oracle", *args)
                self.assertNotEqual(code, 0, output)
                self.assertIn("安全的单个文件名", output)
                self.assertFalse(self.reviews.exists())

    def test_semantics_review_rejects_unsafe_machine_name_at_all_entry_points(self):
        self.findings.write_text("hash: 0123456789abcdef\n已评审。\n", encoding="utf-8")
        for invalid_name in ("group/machine", "group\\machine", "NUL", "machine."):
            self.spec_file.write_text(SPEC.replace("alpha", invalid_name), encoding="utf-8")
            for args in (("--emit",), ("--record", str(self.findings)), ("--check",)):
                with self.subTest(name=invalid_name, args=args):
                    code, output = self.run_review(*args)
                    self.assertEqual(code, 1, output)
                    self.assertIn("安全的单个文件名", output)
                    self.assertFalse(self.reviews.exists())

    def test_internal_review_inputs_bind_root_and_dependencies_to_the_snapshot(self):
        dependency = self.spec_dir.parent / "dependency" / "spec.md"
        dependency.parent.mkdir()
        old_dependency = SPEC.replace("alpha", "leaf").replace("module Semantics where\n", (
            "module Semantics where\nanswer = False\n"
        ))
        new_dependency = old_dependency.replace("answer = False", "answer = True")
        dependency.write_text(new_dependency, encoding="utf-8")
        new_root = SPEC.replace("module Semantics where\n", (
            "module Semantics where\ncorespec import dependency leaf as Leaf\nanswer = Leaf.answer\n"
        ))
        old_root = new_root.replace("返回结果", "返回错误")
        self.spec_file.write_text(new_root, encoding="utf-8")
        self.write_findings(self.emit(), "已核对叶子模块及根规格。")
        code, output = self.run_review("--record", str(self.findings))
        self.assertEqual(code, 0, output)
        self.assertEqual(self.run_review("--check")[0], 0)

        for root_text, dependency_text in ((old_root, new_dependency), (new_root, old_dependency)):
            payload = json.dumps({str(self.spec_file): root_text, str(dependency): dependency_text})
            with self.subTest(root_changed=root_text == old_root), mock.patch("sys.stdin", io.StringIO(payload)):
                code, output = self.run_review("--check", "--input-snapshot")
                self.assertEqual(code, 1, output)
                self.assertIn("留档哈希过期", output)

        with mock.patch("sys.stdin", io.StringIO(json.dumps({str(self.spec_file): new_root}))):
            code, output = self.run_review("--check", "--input-snapshot")
            self.assertEqual(code, 1, output)
            self.assertIn("输入快照中缺少规格", output)

    def test_transitive_dependency_change_invalidates_review_for_both_generations(self):
        for generation in ("Semantics", "Oracle"):
            with self.subTest(generation=generation):
                self._check_dependency_change(generation)

    def _check_dependency_change(self, generation):
        oracle = generation == "Oracle"
        marker = "ORACLE" if oracle else "SEMANTICS"
        flag = ["--oracle"] if oracle else []
        root = SPEC.replace("module Semantics where\n", (
            f"module {generation} where\n"
            "corespec import intermediate middle as Middle\n"
            "answer = Middle.value\n"
        )).replace("SEMANTICS:", f"{marker}:").replace("LABEL:", "ORACLE-LABEL:" if oracle else "LABEL:")
        self.spec_file.write_text(root, encoding="utf-8")

        def write_dependency(spec, machine, code):
            path = self.spec_dir.parent / spec / "spec.md"
            path.parent.mkdir(exist_ok=True)
            path.write_text(
                f"<!-- {marker}:{machine} BEGIN -->\n"
                f"```haskell\nmodule {generation} where\n{code}\n```\n"
                f"<!-- {marker}:{machine} END -->\n",
                encoding="utf-8")

        write_dependency("intermediate", "middle", "corespec import dependency leaf as Leaf\nvalue = Leaf.answer")
        write_dependency("dependency", "leaf", "answer = True")
        prompt = self.emit(oracle)
        self.assertIn("module Middle where\nimport qualified Leaf", prompt)
        self.assertIn("module Leaf where\nanswer = True", prompt)
        self.write_findings(prompt, "已核对 Middle 和 Leaf。")
        self.assertEqual(self.run_review("--record", str(self.findings), *flag)[0], 0)
        self.assertEqual(self.run_review("--check", *flag)[0], 0)

        write_dependency("dependency", "leaf", "answer = False")
        code, output = self.run_review("--check", *flag)
        self.assertNotEqual(code, 0, output)
        self.assertIn("留档哈希过期", output)
        self.assertNotEqual(self.hash_line(prompt), self.hash_line(self.emit(oracle)))
        self.assertNotEqual(self.run_review("--record", str(self.findings), *flag)[0], 0)


if __name__ == "__main__":
    unittest.main()
