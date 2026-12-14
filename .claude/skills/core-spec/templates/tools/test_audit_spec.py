#!/usr/bin/env python3
"""core-spec 审计器负例自测模板。

用法：python test_audit_spec.py

用临时 fixture 验证 audit_spec.py 对每一类违规都会失败（G4 的“审计器自身
可信”部分）。新增检查规则时，必须同步在本文件新增一个负例。
"""
from __future__ import annotations

import contextlib
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
AUDIT = HERE / "audit_spec.py"
BARRIERS = HERE / "barriers.py"

VALID_SPEC = """# 示例系统 — 权威规格（Spec）

**状态:** Draft
**版本:** 0.1
**受众:** 开发
**范围:** 测试
**治理:** 变更先确认设计图，再归因决策日志
**变更历史:** 见 §9 决策日志与 Git。

## 1. 背景与目标
### 1.0 设计图景
入口 -> 操作者检查 spec -> 成功: 记录结论; 失败: 返回错误。
spec 是唯一权威。

### 1.1 目标

- 说明发布结果。

### 1.2 非目标（Out of Scope）

- 不定义部署方式。
- 不覆盖历史数据迁移。

## 2. 术语表
| 术语 | 定义 |
|---|---|
| spec | 权威规格 |

## 3. 系统模型与状态机
状态机文本。

## 4. 功能需求与接口契约
REQ-001 示例需求。

## 5. 错误模型
错误表。

## 6. 非功能需求（NFR）
性能数据。

## 7. 异常与边界条件
异常表。

## 8. 验收标准
AC-001 验收。

## 9. 决策日志
| ID | 已确认决策 | 主要影响章节 | 验证规则 |
|---|---|---|---|
| D01 | 示例决策 | 1 | spec 出现 |

## 10. 验证
python tools/audit_spec.py
"""


AUTHORITATIVE_SPEC = VALID_SPEC.replace("**状态:** Draft", "**状态:** Authoritative")


def _base_manifest() -> dict:
    return {
        "spec_file": "spec.md",
        "spec_status": "draft",
        "repo_root": ".",
        "required_sections": [
            "1. 背景与目标", "2. 术语表", "3. 系统模型与状态机",
            "4. 功能需求与接口契约", "5. 错误模型", "6. 非功能需求（NFR）",
            "7. 异常与边界条件", "8. 验收标准", "9. 决策日志", "10. 验证",
        ],
        "metadata_terms": ["状态:", "版本:", "受众:", "范围:", "治理:", "变更历史:"],
        "vague_terms": ["可能", "大概", "尽量", "友好", "快速"],
        "forbidden_patterns": ["（已被\\s*D\\d+\\s*取代）", "补丁标记"],
        "requirement_prefix": "REQ-",
        "min_requirements": 1,
        "decision_prefix": "D",
        "latest_decision": 1,
        "decisions": [{
            "decision_id": "D01",
            "required_terms": ["spec"],
            "obsolete_terms": [],
            "scoped_terms": [],
            "whitelist": [],
            "required_occurrences": [
                {"pattern": "spec", "count": {"min": 1}, "sections": ["1"],
                 "reason": "spec 术语必须在背景章节出现"}],
            "forbidden_occurrences": [],
        }],
        "code_contracts": [],
        "obsolete_code_contracts": [],
        "test_anchors": [],
        "barriers": [],
    }


def _write_fixture(tmp: pathlib.Path, spec_text: str, manifest: dict,
                   files: dict[str, str] | None = None) -> pathlib.Path:
    (tmp / "spec.md").write_text(spec_text, encoding="utf-8")
    manifest_path = tmp / "audit_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2),
                             encoding="utf-8")
    for relative, content in (files or {}).items():
        path = tmp / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return manifest_path


def _run(tmp: pathlib.Path, manifest_path: pathlib.Path,
         script: pathlib.Path = AUDIT) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(script), str(manifest_path)],
                          cwd=tmp, capture_output=True, text=True, check=False)


class AuditTemplateSelfTest(unittest.TestCase):
    @contextlib.contextmanager
    def _fixture(self, *, spec_text: str = VALID_SPEC, manifest=None,
                 files=None):
        tmpdir = tempfile.TemporaryDirectory()
        try:
            tmp = pathlib.Path(tmpdir.name)
            manifest = manifest if manifest is not None else _base_manifest()
            manifest_path = _write_fixture(tmp, spec_text, manifest, files)
            yield tmpdir, tmp, manifest_path
        finally:
            tmpdir.cleanup()

    def test_missing_design_view_fails(self):
        spec_text = VALID_SPEC.replace("### 1.0 设计图景\n入口 -> 操作者检查 spec -> 成功: 记录结论; 失败: 返回错误。\n", "")
        with self._fixture(spec_text=spec_text) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("1.0 设计图景", completed.stdout)

    def test_empty_design_view_fails(self):
        spec_text = VALID_SPEC.replace("入口 -> 操作者检查 spec -> 成功: 记录结论; 失败: 返回错误。\nspec 是唯一权威。", "")
        with self._fixture(spec_text=spec_text) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("设计图景", completed.stdout)

    def test_legacy_default_paths_do_not_audit_a_shadow_spec(self):
        with tempfile.TemporaryDirectory() as workspace:
            root = pathlib.Path(workspace)
            tools_dir = root / "docs/specs/sample/tools"
            tools_dir.mkdir(parents=True)
            (tools_dir.parent / "spec.md").write_text("# 缺少规格章节\n", encoding="utf-8")
            manifest = {**_base_manifest(), "audit_baseline": "g0-design-v2", "repo_root": "../.."}
            manifest_path = _write_fixture(tools_dir, VALID_SPEC, manifest)
            result = _run(root, manifest_path)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("旧模板路径", result.stdout)

            # 经明确配置的其他入口仍可使用。
            (tools_dir.parent / "project-contract.md").write_text(VALID_SPEC, encoding="utf-8")
            manifest.update(spec_file="../project-contract.md", repo_root="../../../..")
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            result = _run(root, manifest_path)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_design_view_in_another_chapter_does_not_satisfy_g0(self):
        start = VALID_SPEC.index("### 1.0 设计图景")
        end = VALID_SPEC.index("### 1.1 目标")
        misplaced = VALID_SPEC[:start] + "现行 spec 契约。\n\n" + VALID_SPEC[end:]
        misplaced = misplaced.replace("错误表。", "错误表。\n\n" + VALID_SPEC[start:end])
        with self._fixture(spec_text=misplaced) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("缺少设计图景正文: §1", completed.stdout)

    def test_g6_is_based_on_a_real_matrix_heading(self):
        for content, missing in (
            ("问题见外部输入域矩阵。", True),
            ("```md\n### 3.4 外部输入域矩阵\n```", True),
            ("> ### 3.4 外部输入域矩阵", True),
            ("### 3.4 外部输入域矩阵（有效输入）\n当前矩阵。", False),
        ):
            with self.subTest(content=content):
                spec = VALID_SPEC.replace("状态机文本。", "状态机文本。\n\n" + content)
                with self._fixture(spec_text=spec) as (_, tmp, manifest_path):
                    completed = _run(tmp, manifest_path)
                self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
                self.assertEqual("外部输入域矩阵节缺失" in completed.stdout, missing)

    def test_html_comments_cannot_supply_required_structure(self):
        design_title = "### 1.0 设计图景"
        design_body = "入口 -> 操作者检查 spec -> 成功: 记录结论; 失败: 返回错误。\nspec 是唯一权威。"
        for content, expected in (
            ("**状态:** Draft", "头部必须声明唯一状态"),
            ("**版本:** 0.1", "元信息缺失: 版本:"),
            ("## 5. 错误模型", "缺少必需章节: ## 5."),
            ("REQ-001 示例需求。", "需求 ID 至少定义 1 个，实际 0 个"),
            (design_title, "缺少设计图景正文"),
            (design_body, "缺少设计图景正文"),
        ):
            with self.subTest(content=content):
                spec = VALID_SPEC.replace(content, "<!--\n" + content + "\n-->")
                with self._fixture(spec_text=spec) as (_, tmp, manifest_path):
                    completed = _run(tmp, manifest_path)
                self.assertNotEqual(completed.returncode, 0)
                self.assertIn(expected, completed.stdout)

    def test_metadata_stays_above_real_headings(self):
        spec = VALID_SPEC.replace("**状态:** Draft", "**状态**：Draft")
        spec = ("~~~~markdown\n## 示例标题\n**状态:** Authoritative\n~~~~\n\n" + spec)
        with self._fixture(spec_text=spec) as (_, tmp, manifest_path):
            for script in (AUDIT, BARRIERS):
                with self.subTest(script=script.name):
                    completed = _run(tmp, manifest_path, script)
                    self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)

        misplaced = spec.replace("**版本:** 0.1\n", "").replace("错误表。", "**版本:** 0.1\n错误表。")
        with self._fixture(spec_text=misplaced) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("元信息缺失: 版本:", completed.stdout)

    def test_status_in_header_list_example_does_not_count(self):
        spec = VALID_SPEC.replace("**状态:** Draft", "- 示例\n  **状态:** Draft")
        with self._fixture(spec_text=spec) as (_, tmp, manifest_path):
            for script in (AUDIT, BARRIERS):
                with self.subTest(script=script.name):
                    completed = _run(tmp, manifest_path, script)
                    self.assertNotEqual(completed.returncode, 0)
                    self.assertIn("头部必须声明唯一状态", completed.stdout + completed.stderr)

    def test_scope_sections_reject_goal_ids(self):
        for item in ("- 说明发布结果。", "- 不定义部署方式。"):
            with self.subTest(item=item):
                marked = VALID_SPEC.replace(item, "- **GOAL-1** " + item[2:])
                with self._fixture(spec_text=marked) as (_, tmp, manifest_path):
                    completed = _run(tmp, manifest_path)
                self.assertNotEqual(completed.returncode, 0)
                self.assertIn("GOAL", completed.stdout)

    def test_goals_require_one_top_level_bullet_per_line(self):
        for invalid in ("说明发布结果。", "- 说明发布\n  结果。", "- - 说明发布结果。"):
            with self.subTest(goals=invalid):
                marked = VALID_SPEC.replace("- 说明发布结果。", invalid)
                with self._fixture(spec_text=marked) as (_, tmp, manifest_path):
                    completed = _run(tmp, manifest_path)
                self.assertNotEqual(completed.returncode, 0)
                self.assertIn("目标必须每行一个", completed.stdout)

    def test_non_goals_require_one_top_level_bullet_per_line(self):
        original = "- 不定义部署方式。\n- 不覆盖历史数据迁移。"
        for invalid in ("", "不定义部署方式。", "- 不定义\n  部署方式。",
                        "- 不定义部署方式。\n  - 不覆盖历史数据迁移。",
                        "```text\n- 不定义部署方式。\n```"):
            with self.subTest(non_goals=invalid):
                spec = VALID_SPEC.replace(original, invalid).replace(
                    "1.1 目标", "1.2 目标").replace("1.2 非目标", "1.3 非目标")
                with self._fixture(spec_text=spec) as (_, tmp, manifest_path):
                    completed = _run(tmp, manifest_path)
                self.assertNotEqual(completed.returncode, 0)
                self.assertIn("非目标", completed.stdout)

    def test_goal_section_after_design_fence_is_checked(self):
        spec = VALID_SPEC.replace("spec 是唯一权威。\n\n### 1.1 目标",
                                  "spec 是唯一权威。\n```text\n图示入口\n```\n### 1.1 目标")
        spec = spec.replace("- 说明发布结果。", "未列成项目的目标。")
        with self._fixture(spec_text=spec) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("目标必须每行一个", completed.stdout)

    def test_scope_headings_are_required(self):
        for title in ("### 1.1 目标", "### 1.2 非目标（Out of Scope）"):
            with self.subTest(title=title):
                spec = VALID_SPEC.replace(title, "### 1.4 其他")
                with self._fixture(spec_text=spec) as (_, tmp, manifest_path):
                    completed = _run(tmp, manifest_path)
                self.assertNotEqual(completed.returncode, 0)
                self.assertIn("缺少小节", completed.stdout)

    def test_design_view_can_contain_just_a_fenced_diagram(self):
        spec = VALID_SPEC.replace("入口 -> 操作者检查 spec -> 成功: 记录结论; 失败: 返回错误。\nspec 是唯一权威。",
                                  "```text\n入口 -> 检查发布结果\n```")
        spec = spec.replace("- 说明发布结果。", "- 说明 spec 发布结果。")
        with self._fixture(spec_text=spec) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)

    def test_valid_spec_passes(self):
        with self._fixture() as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)

    def test_occurrence_rules_reject_invalid_patterns_and_missing_sections(self):
        for key in ("required_occurrences", "forbidden_occurrences"):
            for override, expected in (
                ({"pattern": "["}, "pattern 正则非法"),
                ({"sections": ["1", "11"]}, "sections 引用不存在的章节: §11"),
            ):
                with self.subTest(key=key, override=override):
                    manifest = _base_manifest()
                    manifest["decisions"][0][key] = [{
                        "pattern": "未使用的术语", "count": {"max": 0}, "sections": ["1"],
                        "reason": "检验有效章节", **override,
                    }]
                    with self._fixture(manifest=manifest) as (_, tmp, manifest_path):
                        completed = _run(tmp, manifest_path)
                    self.assertNotEqual(completed.returncode, 0)
                    self.assertIn(f"{key}[0].{expected}", completed.stdout)

    def test_occurrence_rules_allow_explicit_sections_beyond_the_template(self):
        manifest = _base_manifest()
        manifest["decisions"][0]["forbidden_occurrences"] = [{
            "pattern": "未使用的术语", "count": {"max": 0}, "sections": ["11"],
            "reason": "检查项目补充章节",
        }]
        with self._fixture(spec_text=VALID_SPEC + "\n## 11. 项目补充\n有效内容。\n",
                           manifest=manifest) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)

    def test_malformed_code_pattern_and_absolute_test_glob_are_schema_errors(self):
        manifest = _base_manifest()
        manifest["code_contracts"] = [{"pattern": None, "source_globs": ["src/*.go"]}]
        with self._fixture(manifest=manifest) as (_, tmp, manifest_path):
            manifest["test_anchors"] = [{"name": "TestAnchor", "source_globs": [str(tmp / "*.go"), "."]}]
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            for script in (AUDIT, BARRIERS):
                with self.subTest(script=script.name):
                    completed = _run(tmp, manifest_path, script)
                    self.assertNotEqual(completed.returncode, 0)
                    output = completed.stdout + completed.stderr
                    self.assertIn("code_contracts[0].pattern 必须是字符串", output)
                    self.assertIn("test_anchors[0].source_globs[0] 必须使用相对 repo_root", output)
                    self.assertIn("test_anchors[0].source_globs[1] 必须包含相对 repo_root", output)
                    self.assertNotIn("Traceback", output)

    def test_missing_section_fails(self):
        spec = VALID_SPEC.replace("## 5. 错误模型", "")
        with self._fixture(spec_text=spec) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertNotEqual(completed.returncode, 0, completed.stdout + completed.stderr)

    def test_required_sections_are_unique_and_ordered(self):
        for spec, expected in (
            (VALID_SPEC.replace("## 5. 错误模型", "## 5. 错误模型\n\n## 5. 错误模型"), "必需章节重复"),
            (VALID_SPEC.replace("## 5. 错误模型", "## 5. 错误模型\n\n## 5. 错误附注"), "必需章节的编号重复"),
            (VALID_SPEC.replace("5. 错误模型", "6. 非功能需求（NFR）", 1)
             .replace("6. 非功能需求（NFR）\n性能数据。", "5. 错误模型\n性能数据。"), "必需章节顺序"),
        ):
            with self.subTest(expected=expected):
                with self._fixture(spec_text=spec) as (_, tmp, manifest_path):
                    completed = _run(tmp, manifest_path)
                self.assertNotEqual(completed.returncode, 0)
                self.assertIn(expected, completed.stdout)

    def test_atx_closers_and_tabs_share_section_rules(self):
        spec = (VALID_SPEC.replace("### 1.0 设计图景", "  ###\t1.0\t设计图景 ###")
                .replace("### 1.1 目标", "### 1.1 目标 ###")
                .replace("## 5. 错误模型", "## 5. 错误模型 ##"))
        with self._fixture(spec_text=spec) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)

    def test_vague_term_fails(self):
        spec = VALID_SPEC.replace("状态机文本。", "状态机可能快速切换。")
        with self._fixture(spec_text=spec) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertNotEqual(completed.returncode, 0, completed.stdout + completed.stderr)

    def test_patch_marker_fails(self):
        spec = VALID_SPEC.replace("| D01 | 示例决策 | 1 | spec 出现 |",
                                  "| D01 | 示例决策（已被 D99 取代） | 1 | spec 出现 |")
        with self._fixture(spec_text=spec) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertNotEqual(completed.returncode, 0, completed.stdout + completed.stderr)

    def test_duplicate_requirement_fails(self):
        spec = VALID_SPEC.replace("REQ-001 示例需求。", "- REQ-001 需求 A\n- REQ-001 需求 B")
        with self._fixture(spec_text=spec) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertNotEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertIn("需求 ID 重复定义: REQ-001", completed.stdout)

    def test_requirement_can_be_referenced_in_acceptance_criteria(self):
        spec = VALID_SPEC.replace("AC-001 验收。", "AC-001 验收 §4 的 REQ-001，并关联 REQ-001 的测试。")
        with self._fixture(spec_text=spec) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)

    def test_requirement_reference_does_not_count_as_definition(self):
        spec = VALID_SPEC.replace("REQ-001 示例需求。", "参见 REQ-001。")
        spec = spec.replace("AC-001 验收。", "AC-001 验收 REQ-001。")
        with self._fixture(spec_text=spec) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertNotEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertIn("需求 ID 至少定义 1 个，实际 0 个", completed.stdout)
        self.assertIn("引用未定义需求 ID: REQ-001", completed.stdout)

    def test_dangling_requirement_reference_fails(self):
        spec = VALID_SPEC.replace("AC-001 验收。", "AC-001 验收 REQ-001 和 REQ-002。")
        with self._fixture(spec_text=spec) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertNotEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertIn("引用未定义需求 ID: REQ-002", completed.stdout)

    def test_requirement_definition_supports_markdown_and_configured_prefix(self):
        manifest = _base_manifest()
        manifest.update(requirement_prefix="FR-", min_requirements=3)
        spec = VALID_SPEC.replace(
            "REQ-001 示例需求。",
            "- **FR-01** 提交请求\n"
            "### 4.1 FR-02 返回结果\n"
            "| 需求 | 行为 |\n| --- | --- |\n| `FR-03` | 检查输入 |",
        ).replace("AC-001 验收。", "AC-001 验收 FR-01、FR-02 和 FR-03。")
        with self._fixture(spec_text=spec, manifest=manifest) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)

    def test_unnumbered_heading_ends_requirement_section(self):
        for heading in ("## 补充阅读", "补充阅读\n---"):
            with self.subTest(heading=heading):
                spec = VALID_SPEC.replace("REQ-001 示例需求。", f"REQ-001 示例需求。\n\n{heading}\n\n- REQ-002 参考项")
                with self._fixture(spec_text=spec) as (_, tmp, manifest_path):
                    completed = _run(tmp, manifest_path)
                self.assertNotEqual(completed.returncode, 0)
                self.assertIn("引用未定义需求 ID: REQ-002", completed.stdout)

    def test_requirement_table_does_not_need_outer_pipes(self):
        spec = VALID_SPEC.replace("REQ-001 示例需求。", "ID | 需求\n:--- | ---:\n`REQ-001` | 检查 A\\|B")
        with self._fixture(spec_text=spec) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)

    def test_quoted_and_fenced_requirement_tables_do_not_define_ids(self):
        for example in (
            "> ID | 需求\n> --- | ---\n> REQ-001 | 示例需求",
            "~~~~markdown\nID | 需求\n--- | ---\nREQ-001 | 示例需求\n~~~~",
            "| REQ-001 | 只有单行 |",
        ):
            with self.subTest(example=example):
                spec = VALID_SPEC.replace("REQ-001 示例需求。", "参见 REQ-001。\n\n" + example)
                with self._fixture(spec_text=spec) as (_, tmp, manifest_path):
                    completed = _run(tmp, manifest_path)
                self.assertNotEqual(completed.returncode, 0)
                self.assertIn("引用未定义需求 ID: REQ-001", completed.stdout)

    def test_obsolete_term_in_spec_fails(self):
        manifest = _base_manifest()
        manifest["decisions"][0]["obsolete_terms"] = ["LegacyName"]
        spec = VALID_SPEC.replace("状态机文本。", "LegacyName 状态机文本。")
        with self._fixture(spec_text=spec, manifest=manifest) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertNotEqual(completed.returncode, 0, completed.stdout + completed.stderr)

    def test_hand_drawn_state_diagram_fails(self):
        spec = VALID_SPEC.replace(
            "状态机文本。",
            "状态机文本。\n\n```mermaid\nstateDiagram-v2\n    [*] --> Idle\n```\n",
        )
        with self._fixture(spec_text=spec) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertNotEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertIn("手绘 stateDiagram", completed.stdout + completed.stderr)

    def test_hand_drawn_state_diagram_with_other_fences_or_containers_fails(self):
        diagrams = (
            "~~~mermaid\nstateDiagram-v2\n    [*] --> Idle\n~~~~",
            "```mermaid\n%% 注释\nstateDiagram\n    [*] --> Idle\n````",
            "```{mermaid}\nstateDiagram-v2\n```",
            "```{.mermaid #state}\nstateDiagram-v2\n```",
            "> ~~~mermaid\n> stateDiagram-v2\n> ~~~",
            "- 示例\n  ```mermaid\n  stateDiagram-v2\n  ```",
        )
        for source in diagrams:
            with self.subTest(source=source):
                spec = VALID_SPEC.replace("状态机文本。", "状态机文本。\n\n" + source)
                with self._fixture(spec_text=spec) as (_, tmp, manifest_path):
                    completed = _run(tmp, manifest_path)
                self.assertNotEqual(completed.returncode, 0)
                self.assertIn("手绘 stateDiagram", completed.stdout)

    def test_state_diagram_example_and_flowchart_pass(self):
        spec = VALID_SPEC.replace(
            "状态机文本。",
            "状态机文本。\n\n````markdown\n```mermaid\nstateDiagram-v2\n```\n````\n\n"
            "```mermaid\nflowchart TD\n    stateDiagram --> End\n```",
        )
        with self._fixture(spec_text=spec) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)

    def test_generated_oracle_state_diagram_passes(self):
        spec = VALID_SPEC.replace(
            "状态机文本。",
            "状态机文本。\n<!-- ORACLE:auth BEGIN -->\n```haskell\nmodule Oracle where\n```\n"
            "<!-- ORACLE:auth END -->\n```ORACLE-LABEL:auth\nstate Idle = 空闲\n```\n"
            "<!-- RENDERED-ORACLE:auth BEGIN -->\n```mermaid\nstateDiagram-v2\n"
            "    [*] --> Idle\n```\n<!-- RENDERED-ORACLE:auth END -->",
        )
        with self._fixture(spec_text=spec) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)

    def test_generated_state_diagram_uses_shared_markdown_boundaries(self):
        spec = VALID_SPEC.replace(
            "状态机文本。",
            "状态机文本。\n<!-- ORACLE:auth BEGIN -->\n~~~haskell\nmodule Oracle where\n~~~~\n"
            "<!-- ORACLE:auth END -->\n```ORACLE-LABEL:auth \nstate Idle = 空闲\n````\n"
            "<!-- RENDERED-ORACLE:auth BEGIN -->\n~~~mermaid \nstateDiagram-v2\n"
            "    [*] --> Idle\n~~~~\n<!-- RENDERED-ORACLE:auth END -->",
        )
        with self._fixture(spec_text=spec) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)

    def test_example_label_cannot_satisfy_generated_diagram(self):
        spec = VALID_SPEC.replace(
            "状态机文本。",
            "状态机文本。\n<!-- ORACLE:auth BEGIN -->\n```haskell\nmodule Oracle where\n```\n"
            "<!-- ORACLE:auth END -->\n````markdown\n```ORACLE-LABEL:auth\nstate Idle = 空闲\n```\n````\n"
            "<!-- RENDERED-ORACLE:auth BEGIN -->\n```mermaid\nstateDiagram-v2\n"
            "    [*] --> Idle\n```\n<!-- RENDERED-ORACLE:auth END -->",
        )
        with self._fixture(spec_text=spec) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("没有同名 ORACLE-LABEL 块", completed.stdout)

    def test_named_fences_bind_only_to_models_in_their_generation(self):
        model = ("<!-- SEMANTICS:auth BEGIN -->\n```haskell\nmodule Semantics where\n```\n"
                 "<!-- SEMANTICS:auth END -->\n")
        for extra, expected in (
            ("```ORACLE-LABEL:auth\nstate Idle = 空闲\n```", "ORACLE-LABEL:auth 没有同名 ORACLE 块"),
            ("```ORACLE-ERRMAP:auth\nraw io = ErrIO\n```", "ORACLE-ERRMAP:auth 没有同名 ORACLE 块"),
            ("```LABEL:other\nstate Idle = 空闲\n```", "LABEL:other 没有同名 SEMANTICS 块"),
        ):
            with self.subTest(extra=extra):
                spec = VALID_SPEC.replace("状态机文本。", "状态机文本。\n" + model + extra)
                with self._fixture(spec_text=spec) as (_, tmp, manifest_path):
                    completed = _run(tmp, manifest_path)
                self.assertNotEqual(completed.returncode, 0)
                self.assertIn(expected, completed.stdout)

    def test_oracle_state_diagram_requires_matching_semantics_and_label(self):
        diagram = ("<!-- RENDERED-ORACLE:auth BEGIN -->\n```mermaid\nstateDiagram-v2\n"
                   "    [*] --> Idle\n```\n<!-- RENDERED-ORACLE:auth END -->")
        for other in ("", "<!-- ORACLE:auth BEGIN -->\n",
                      "```ORACLE-LABEL:auth\nstate Idle = 空闲\n```\n",
                      "<!-- ORACLE:auth BEGIN -->\n```ORACLE-LABEL:auth\nstate Idle = 空闲\n```\n"):
            with self.subTest(other=other):
                spec = VALID_SPEC.replace("状态机文本。", "状态机文本。\n" + other + diagram)
                with self._fixture(spec_text=spec) as (_, tmp, manifest_path):
                    completed = _run(tmp, manifest_path)
                self.assertNotEqual(completed.returncode, 0, completed.stdout + completed.stderr)

    def test_legacy_semantics_marker_accepts_whitespace(self):
        diagram = ("<!--  SEMANTICS:auth BEGIN -->\n```haskell\nmodule Semantics where\n```\n"
                   "<!-- SEMANTICS:auth END -->\n```LABEL:auth\nstate Idle = 空闲\n```\n"
                   "<!-- RENDERED:auth BEGIN -->\n```mermaid\nstateDiagram-v2\n"
                   "    [*] --> Idle\n```\n<!-- RENDERED:auth END -->")
        spec = VALID_SPEC.replace("状态机文本。", "状态机文本。\n" + diagram)
        with self._fixture(spec_text=spec) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)

    def test_duplicate_rendered_oracle_is_rejected(self):
        diagram = ("<!-- RENDERED-ORACLE:auth BEGIN -->\n```mermaid\nstateDiagram-v2\n"
                   "    [*] --> Idle\n```\n<!-- RENDERED-ORACLE:auth END -->")
        prefix = ("<!-- ORACLE:auth BEGIN -->\n```haskell\nmodule Oracle where\n```\n"
                  "<!-- ORACLE:auth END -->\n```ORACLE-LABEL:auth\nstate Idle = 空闲\n```\n")
        spec = VALID_SPEC.replace("状态机文本。", "状态机文本。\n" + prefix + diagram + "\n" + diagram)
        with self._fixture(spec_text=spec) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertNotEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertIn("围栏重复", completed.stdout + completed.stderr)

    def test_rendered_oracle_rejects_multiple_diagrams_in_one_block(self):
        diagram = ("<!-- ORACLE:auth BEGIN -->\n```haskell\nmodule Oracle where\n```\n"
                   "<!-- ORACLE:auth END -->\n```ORACLE-LABEL:auth\nstate Idle = 空闲\n```\n"
                   "<!-- RENDERED-ORACLE:auth BEGIN -->\n```mermaid\nstateDiagram-v2\n```\n"
                   "```mermaid\nstateDiagram-v2\n```\n<!-- RENDERED-ORACLE:auth END -->")
        spec = VALID_SPEC.replace("状态机文本。", "状态机文本。\n" + diagram)
        with self._fixture(spec_text=spec) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertNotEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertIn("必须只包含一个已闭合的 Mermaid 围栏", completed.stdout + completed.stderr)

    def test_rendered_oracle_rejects_empty_then_nonempty_diagram(self):
        diagram = ("<!-- ORACLE:auth BEGIN -->\n```haskell\nmodule Oracle where\n```\n"
                   "<!-- ORACLE:auth END -->\n```ORACLE-LABEL:auth\nstate Idle = 空闲\n```\n"
                   "<!-- RENDERED-ORACLE:auth BEGIN -->\n```mermaid\n```\n"
                   "```mermaid\nstateDiagram-v2\n```\n<!-- RENDERED-ORACLE:auth END -->")
        spec = VALID_SPEC.replace("状态机文本。", "状态机文本。\n" + diagram)
        with self._fixture(spec_text=spec) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertNotEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertIn("必须只包含一个已闭合的 Mermaid 围栏", completed.stdout + completed.stderr)

    def test_stale_decision_range_fails(self):
        spec = VALID_SPEC.replace("**版本:** 0.1", "**版本:** 0.1（决策基线：D01–D24）")
        with self._fixture(spec_text=spec) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertNotEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertIn("决策范围 D01–D24 过期", completed.stdout)

    def test_decision_log_definitions_match_manifest(self):
        row = "| D01 | 示例决策 | 1 | spec 出现 |"
        for replacement, message in (
            ("", "§9 决策日志缺少定义: D01"),
            ("<!--\n" + row + "\n-->", "§9 决策日志缺少定义: D01"),
            (row + "\n" + row, "§9 决策日志重复定义: D01"),
            (row + "\n" + row.replace("D01", "D02"), "§9 决策日志定义未登记在清单: D02"),
        ):
            with self.subTest(replacement=replacement):
                spec = VALID_SPEC.replace(row, replacement).replace("状态机文本。", "状态机文本参见 D01。")
                with self._fixture(spec_text=spec) as (_, tmp, manifest_path):
                    completed = _run(tmp, manifest_path)
                self.assertNotEqual(completed.returncode, 0)
                self.assertIn(message, completed.stdout)

    def test_decision_log_table_supports_gfm_alignment_and_optional_outer_pipes(self):
        table = ("| ID | 已确认决策 | 主要影响章节 | 验证规则 |\n"
                 "|---|---|---|---|\n| D01 | 示例决策 | 1 | spec 出现 |")
        spec = VALID_SPEC.replace(table, "ID | 决策\n:--- | ---:\n**D01** | 保留 A\\|B")
        with self._fixture(spec_text=spec) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)

    def test_authoritative_missing_anchor_fails(self):
        manifest = self._authoritative_anchor_manifest({
            "name": "TestContractAnchor",
            "source_globs": ["src/**/*_test.go"],
        })
        with self._fixture(spec_text=AUTHORITATIVE_SPEC, manifest=manifest) as (_, tmp, manifest_path):
            for script in (AUDIT, BARRIERS):
                with self.subTest(script=script.name):
                    completed = _run(tmp, manifest_path, script)
                    self.assertNotEqual(completed.returncode, 0)
                    self.assertIn("测试锚点 TestContractAnchor", completed.stdout + completed.stderr)

    def test_body_and_manifest_status_must_match(self):
        for spec_text, spec_status in ((AUTHORITATIVE_SPEC, "draft"), (VALID_SPEC, "authoritative")):
            manifest = _base_manifest()
            manifest["spec_status"] = spec_status
            with self._fixture(spec_text=spec_text, manifest=manifest) as (_, tmp, manifest_path):
                for script in (AUDIT, BARRIERS):
                    with self.subTest(script=script.name, spec_status=spec_status):
                        completed = _run(tmp, manifest_path, script)
                        self.assertNotEqual(completed.returncode, 0)
                        self.assertIn("不一致", completed.stdout + completed.stderr)

    def test_authoritative_requires_barrier_and_required_anchor(self):
        manifest = _base_manifest()
        manifest["spec_status"] = "authoritative"
        for anchors in ([], [{"name": "TestOptional", "source_globs": ["*_test.go"], "required": False}]):
            manifest["test_anchors"] = anchors
            with self._fixture(spec_text=AUTHORITATIVE_SPEC, manifest=manifest) as (_, tmp, manifest_path):
                for script in (AUDIT, BARRIERS):
                    with self.subTest(script=script.name, anchors=anchors):
                        completed = _run(tmp, manifest_path, script)
                        self.assertNotEqual(completed.returncode, 0)
                        output = completed.stdout + completed.stderr
                        self.assertIn("必须声明至少一个必需测试锚点", output)
                        self.assertIn("必须声明至少一条验收屏障命令", output)

    # ---- Go/Rust 测试锚点扫描 ----
    # 锚点扫描支持 Go 的测试入口与 Rust 的 `#[test] fn 名称(`；
    # 注释/字符串里的名字不是真实测试函数。

    def _authoritative_anchor_manifest(self, *anchors: dict) -> dict:
        """权威 spec + 给定锚点：锚点缺失即 FAIL，用来锁住扫描器行为。"""
        manifest = _base_manifest()
        manifest["spec_status"] = "authoritative"
        manifest["test_anchors"] = list(anchors)
        manifest["barriers"] = [{"name": "运行夹具", "command": [sys.executable, "-c", "pass"]}]
        return manifest

    def test_rust_test_fn_anchor_is_recognized(self):
        """真实 Rust 单元测试（`#[test]` + `fn 名称(`）必须被锚点扫描命中。"""
        manifest = self._authoritative_anchor_manifest({
            "name": "rust_anchor_present",
            "source_globs": ["src/**/*.rs"],
            "required": True,
        })
        files = {"src/module/tests.rs": (
            "#[cfg(test)]\n"
            "mod tests {\n"
            "    #[test]\n"
            "    fn rust_anchor_present() {\n"
            "        assert!(true);\n"
            "    }\n"
            "}\n"
        )}
        with self._fixture(spec_text=AUTHORITATIVE_SPEC, manifest=manifest, files=files) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)

    def test_authoritative_missing_rust_fn_anchor_fails(self):
        """权威 spec 下缺失的 Rust 测试锚点必须 FAIL。"""
        manifest = self._authoritative_anchor_manifest({
            "name": "rust_anchor_absent",
            "source_globs": ["src/**/*.rs"],
            "required": True,
        })
        files = {"src/module.rs": "pub fn helper() {}\n"}
        with self._fixture(spec_text=AUTHORITATIVE_SPEC, manifest=manifest, files=files) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertNotEqual(completed.returncode, 0, completed.stdout + completed.stderr)

    def test_rust_anchor_only_in_comment_is_not_a_real_fn(self):
        """只出现在 `//` 或 `///` 注释里的完整测试文本不是真实测试函数，必须判缺失。"""
        manifest = self._authoritative_anchor_manifest({
            "name": "rust_anchor_in_comment",
            "source_globs": ["src/**/*.rs"],
            "required": True,
        })
        files = {"src/module.rs": (
            "// #[test] fn rust_anchor_in_comment() {}\n"
            "/// #[test] fn rust_anchor_in_comment() {}\n"
            "pub fn helper() {}\n"
        )}
        with self._fixture(spec_text=AUTHORITATIVE_SPEC, manifest=manifest, files=files) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertNotEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertIn("rust_anchor_in_comment", completed.stdout + completed.stderr)

    def test_rust_anchor_only_in_string_literal_is_not_a_real_fn(self):
        """只出现在字符串字面量里的名字不是真实测试函数，必须判缺失。"""
        manifest = self._authoritative_anchor_manifest({
            "name": "rust_anchor_in_string",
            "source_globs": ["src/**/*.rs"],
            "required": True,
        })
        files = {"src/module.rs": (
            "pub fn helper() -> &'static str {\n"
            "    \"#[test] fn rust_anchor_in_string() {}\"\n"
            "}\n"
        )}
        with self._fixture(spec_text=AUTHORITATIVE_SPEC, manifest=manifest, files=files) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertNotEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertIn("rust_anchor_in_string", completed.stdout + completed.stderr)

    def test_rust_anchor_only_in_raw_string_is_not_a_real_fn(self):
        """只出现在 raw 字符串（`r#"…"#`）里的测试文本不是真实测试函数，必须判缺失。"""
        manifest = self._authoritative_anchor_manifest({
            "name": "rust_anchor_in_raw_string",
            "source_globs": ["src/**/*.rs"],
            "required": True,
        })
        files = {"src/module.rs": (
            "pub fn helper() -> &'static str {\n"
            "    r#\"#[test] fn rust_anchor_in_raw_string() {}\"#\n"
            "}\n"
        )}
        with self._fixture(spec_text=AUTHORITATIVE_SPEC, manifest=manifest, files=files) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertNotEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertIn("rust_anchor_in_raw_string", completed.stdout + completed.stderr)

    def test_rust_anchor_only_in_nested_block_comment_is_not_a_real_fn(self):
        """只出现在嵌套块注释里的测试文本不是真实测试函数，必须判缺失。"""
        manifest = self._authoritative_anchor_manifest({
            "name": "rust_anchor_in_block_comment",
            "source_globs": ["src/**/*.rs"],
            "required": True,
        })
        files = {"src/module.rs": (
            "/* outer /* inner */\n"
            "#[test] fn rust_anchor_in_block_comment() {} */\n"
            "pub fn helper() {}\n"
        )}
        with self._fixture(spec_text=AUTHORITATIVE_SPEC, manifest=manifest, files=files) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertNotEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertIn("rust_anchor_in_block_comment", completed.stdout + completed.stderr)

    def test_unexpanded_rust_macro_is_not_test_evidence(self):
        """未被调用的宏定义不是已经编译的测试，不能满足权威锚点。"""
        manifest = self._authoritative_anchor_manifest({
            "name": "rust_anchor_macro_only",
            "source_globs": ["src/**/*.rs"], "required": True,
        })
        files = {"src/module.rs": (
            "macro_rules! unused { () => { #[test] fn rust_anchor_macro_only() {} }; }\n"
        )}
        with self._fixture(spec_text=AUTHORITATIVE_SPEC, manifest=manifest, files=files) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertNotEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertIn("rust_anchor_macro_only", completed.stdout + completed.stderr)

    def test_go_test_fn_anchor_is_still_recognized(self):
        """支持 Rust 锚点不得破坏既有 Go 锚点识别。"""
        manifest = self._authoritative_anchor_manifest({
            "name": "TestGoAnchorStillRecognized",
            "source_globs": ["src/**/*_test.go"],
            "required": True,
        })
        files = {"src/pkg/thing_test.go": (
            "package pkg\n"
            "\n"
            "import \"testing\"\n"
            "\n"
            "func TestGoAnchorStillRecognized(t *testing.T) {}\n"
        )}
        with self._fixture(spec_text=AUTHORITATIVE_SPEC, manifest=manifest, files=files) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)

    def test_go_anchor_ignores_non_test_declarations(self):
        manifest = self._authoritative_anchor_manifest({
            "name": "TestAnchor",
            "source_globs": ["*.go"],
        })
        cases = {
            "line comment": {"example_test.go": "// func TestAnchor(t *testing.T) {}\n"},
            "block comment": {"example_test.go": "/*\nfunc TestAnchor(t *testing.T) {}\n*/"},
            "raw string": {"example_test.go": "var raw = `\nfunc TestAnchor(t *testing.T) {}\n`"},
            "production file": {"example.go": "func TestAnchor(t *testing.T) {}"},
            "wrong signature": {"example_test.go": "func TestAnchor() {}"},
        }
        for case, files in cases.items():
            with self.subTest(case=case), self._fixture(
                spec_text=AUTHORITATIVE_SPEC, manifest=manifest, files=files
            ) as (_, tmp, manifest_path):
                completed = _run(tmp, manifest_path)
                self.assertNotEqual(completed.returncode, 0)
                self.assertIn("测试锚点 TestAnchor", completed.stdout + completed.stderr)

    def test_code_contract_drift_fails(self):
        manifest = self._authoritative_anchor_manifest({
            "name": "TestTracker",
            "source_globs": ["src/*_test.go"],
        })
        manifest["code_contracts"] = [{
            "id": "tracker-signature",
            "pattern": r"func \(t \*Tracker\) MarkIdentityBound",
            "count": 1,
            "source_globs": ["src/**/*.go"],
            "reason": "权威契约必须与代码一致",
        }]
        manifest["obsolete_code_contracts"] = [{
            "pattern": r"MarkIdentityResolved",
            "source_globs": ["src/**/*.go"],
        }]
        files = {
            "src/tracker.go": "func (t *Tracker) MarkIdentityResolved() {}\n",
            "src/tracker_test.go": "package tracker\nimport \"testing\"\nfunc TestTracker(t *testing.T) {}\n",
        }
        with self._fixture(spec_text=AUTHORITATIVE_SPEC, manifest=manifest, files=files) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("MarkIdentityBound", completed.stdout + completed.stderr)
        self.assertIn("obsolete_code_contracts[0] 旧契约", completed.stdout + completed.stderr)

    def test_draft_code_contract_drift_is_warning(self):
        manifest = _base_manifest()
        manifest["code_contracts"] = [{
            "pattern": r"func \(t \*Tracker\) MarkIdentityBound",
            "count": 1,
            "source_globs": ["src/**/*.go"],
        }]
        manifest["obsolete_code_contracts"] = [{
            "pattern": r"MarkIdentityResolved",
            "source_globs": ["src/**/*.go"],
        }]
        files = {"src/tracker.go": "func (t *Tracker) MarkIdentityResolved() {}\n"}
        with self._fixture(manifest=manifest, files=files) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)

    def test_obsolete_contract_requires_a_live_scan_scope(self):
        manifest = self._authoritative_anchor_manifest({
            "name": "TestTracker",
            "source_globs": ["src/*_test.go"],
        })
        manifest["obsolete_code_contracts"] = [{
            "pattern": r"MarkIdentityResolved",
            "source_globs": ["src/tracker.go"],
        }]
        files = {"src/tracker_test.go": "package tracker\nimport \"testing\"\nfunc TestTracker(t *testing.T) {}\n"}
        for spec, current_manifest, expected_code in (
            (AUTHORITATIVE_SPEC, manifest, 1),
            (VALID_SPEC, {**manifest, "spec_status": "draft"}, 0),
        ):
            with self.subTest(status=current_manifest["spec_status"]), self._fixture(
                spec_text=spec, manifest=current_manifest, files=files
            ) as (_, tmp, manifest_path):
                completed = _run(tmp, manifest_path)
                self.assertEqual(completed.returncode, expected_code, completed.stdout + completed.stderr)
                self.assertIn("obsolete_code_contracts[0] source_globs 未扫描到源码", completed.stdout)
                (tmp / "src/tracker.go").write_text("package tracker\n", encoding="utf-8")
                self.assertEqual(_run(tmp, manifest_path).returncode, 0)

    def test_code_contract_match_passes(self):
        manifest = _base_manifest()
        manifest["code_contracts"] = [{
            "id": "tracker-signature",
            "pattern": r"func \(t \*Tracker\) MarkIdentityBound",
            "count": 1,
            "source_globs": ["src/**/*.go"],
            "reason": "权威契约必须与代码一致",
        }]
        files = {"src/tracker.go": "func (t *Tracker) MarkIdentityBound() {}\n"}
        with self._fixture(manifest=manifest, files=files) as (_, tmp, manifest_path):
            completed = _run(tmp, manifest_path)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
