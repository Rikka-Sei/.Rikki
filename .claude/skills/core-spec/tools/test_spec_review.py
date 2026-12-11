#!/usr/bin/env python3
"""评审材料与留档新鲜度回归测试。"""
import contextlib
import io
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
