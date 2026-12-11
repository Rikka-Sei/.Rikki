#!/usr/bin/env python3
"""ORACLE extraction, import, CLI routing, and rendered view update tests.

Pure extraction tests use text fixtures. Import and CLI tests execute the real
parser, loader, and orchestration code; subprocess boundaries are controlled
only where a test targets barrier decisions rather than GHC/driver behavior.
"""
from __future__ import annotations

import contextlib
import io
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

TOOLS = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

import spec_barrier as barrier  # noqa: E402

DEFAULT_RENDERED = "stateDiagram-v2\n"
DEFAULT_GRAPH = ("BOUNDED yes\nBOUND 24|4096\nCHECKEDPREFIX models=1 transitions=0 cells=0\n"
                 "WITNESS DEFERRED 0\nSTRICT yes\n")
DEFAULT_TRACE = "TRACE ok records=1\nSTRICT yes\n"
DEFAULT_REVIEW = (3, "[UNVERIFIED] 缺少评审留档\n")
GRAPH_NEUTRAL = ("BOUNDED yes\nBOUND 24|4096\nCHECKEDPREFIX models=1 transitions=0 cells=0\n"
                 "COVERAGE models=1 truncated=yes\n"
                 "WITNESS DEFERRED 2\nSTRICT no\n")
IMPORT_SPEC_A = "synthetic-alpha"
IMPORT_MACHINE_A = "machine-a"
IMPORT_SPEC_B = "synthetic-beta"
IMPORT_MACHINE_B = "machine-b"


# --------------------------------------------------------------------------- 文本夹具
def oracle_block(name: str, code: str = "module Oracle where\nvalue = 1\n") -> str:
    return (f"<!-- ORACLE:{name} BEGIN -->\n```haskell\n{code}```\n"
            f"<!-- ORACLE:{name} END -->\n")


def semantics_block(name: str, code: str = "module Semantics where\nvalue = 1\n") -> str:
    return (f"<!-- SEMANTICS:{name} BEGIN -->\n```haskell\n{code}```\n"
            f"<!-- SEMANTICS:{name} END -->\n")


def label_fence(name: str, body: str) -> str:
    return f"```ORACLE-LABEL:{name}\n{body}\n```\n"


def errmap_fence(name: str, body: str) -> str:
    return f"```ORACLE-ERRMAP:{name}\n{body}\n```\n"


def oracle_corpus(machine: str, marker: str) -> str:
    """一段形状合法的 ORACLE 语料；``marker`` 只出现在本机器语料里（用于路由断言）。"""
    return (
        f"ORACLE-BEGIN {machine}|{marker}|1\n"
        f"ORACLE {machine}|{marker}|1|1|1|Observation {{ obsEvent = EvStep, "
        f"obsObject = \"{marker}\", obsGen = 1, obsRound = 1, obsAtMs = 0, "
        f"obsWaitStartMs = 0, obsWaitEndMs = 0, obsScheduledMs = 0, "
        f"obsCooldownUntilMs = 0, obsRawErr = Nothing, obsErr = Just ErrNone, "
        f"obsRefs = [\"{marker}\"] }}|NoCurrent|NoCurrent|[]\n"
        f"ORACLE-END {machine}|{marker}|1|terminal\n"
    )


class DriverStub:
    """替换 ``subprocess.run``：按命令分派受控结果并记录调用。

    只控制进程结果（returncode/stdout），``spec_barrier`` 的提取、导入改写、门编排与
    写入逻辑全部真实执行。列表结果 = 同模式按调用次序逐次取值（用于多机器）。
    """

    def __init__(
        self,
        *,
        ghc: tuple[int, str] = (0, ""),
        render: tuple[int, str] | list[tuple[int, str]] = (0, DEFAULT_RENDERED),
        graph: tuple[int, str] | list[tuple[int, str]] = (0, DEFAULT_GRAPH),
        tracecheck: tuple[int, str] | list[tuple[int, str]] = (0, DEFAULT_TRACE),
        review: tuple[int, str] | list[tuple[int, str]] = DEFAULT_REVIEW,
        default: tuple[int, str] = (0, ""),
    ) -> None:
        self.results = {"ghc": ghc, "render": render,
                        "graph": graph, "tracecheck": tracecheck, "review": review}
        self.default = default
        self.used: dict[str, int] = {}
        self.calls: list[tuple[str, list[str], str | None]] = []

    def __call__(self, cmd, **kwargs):
        cmd = [str(c) for c in cmd]
        if cmd and pathlib.Path(cmd[0]).name == "ghc":
            mode = "ghc"
        elif "render" in cmd:
            mode = "render"
        elif "graph" in cmd:
            mode = "graph"
        elif "tracecheck" in cmd:
            mode = "tracecheck"
        elif "--check" in cmd:
            mode = "review"
        else:
            mode = ""
        self.calls.append((mode, cmd, kwargs.get("input")))
        spec = self.results.get(mode, self.default)
        if isinstance(spec, list):
            idx = self.used.get(mode, 0)
            self.used[mode] = idx + 1
            spec = spec[min(idx, len(spec) - 1)]
        rc, out = spec
        return subprocess.CompletedProcess(cmd, rc, out, "")

    def tracecheck_inputs(self) -> list[str]:
        return [payload or "" for mode, _cmd, payload in self.calls if mode == "tracecheck"]


class OracleFenceExtractTest(unittest.TestCase):
    """纯文本提取：闭合性、互不吞并、结构拒绝。"""

    def test_both_label_formats_reject_duplicate_and_empty_entries(self) -> None:
        for kind, extract in (("LABEL", barrier.extract_labels), ("ORACLE-LABEL", barrier.extract_oracle_labels)):
            for content in ("state Ready = \n", "state Ready = 就绪\nstate Ready = 完成\n"):
                with self.subTest(kind=kind, content=content), self.assertRaises(ValueError):
                    extract(f"```{kind}:sample\n{content}```\n", "sample")

    def test_extract_oracles_reads_closed_block(self) -> None:
        text = oracle_block("machine-a", "module Oracle where\nx = 1\n")
        got = barrier.extract_oracles(text)
        self.assertEqual([name for name, _ in got], ["machine-a"])
        self.assertIn("module Oracle", got[0][1])
        self.assertIn("x = 1", got[0][1])

    def test_extract_oracles_keeps_multiple_machines_in_order(self) -> None:
        text = oracle_block("a", "module Oracle where\na = 1\n") + oracle_block(
            "b", "module Oracle where\nb = 2\n")
        got = barrier.extract_oracles(text)
        self.assertEqual([name for name, _ in got], ["a", "b"])

    def test_extract_oracles_requires_end_marker(self) -> None:
        """BEGIN 无 END 即未闭合：不得当成合法块返回。"""
        text = "<!-- ORACLE:machine-a BEGIN -->\n```haskell\nmodule Oracle where\n```\n"
        with self.assertRaises(ValueError):
            barrier.extract_oracles(text)

    def test_extract_oracles_rejects_duplicate_machine(self) -> None:
        text = oracle_block("machine-a", "module Oracle where\nx = 1\n") + oracle_block(
            "machine-a", "module Oracle where\nx = 2\n")
        with self.assertRaises(ValueError):
            barrier.extract_oracles(text)

    def test_extract_oracles_requires_safe_machine_filename(self) -> None:
        for name in ("domain/machine", r"domain\machine", "phase:stage", "machine.", "NUL.test", "COM¹"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "安全的单个文件名"):
                barrier.extract_oracles(oracle_block(name))
        name = "会话.machine-2@dev"
        self.assertEqual(barrier.extract_oracles(oracle_block(name))[0][0], name)

    def test_extract_oracles_rejects_machine_filename_collisions(self) -> None:
        for first, second in (("Machine-A", "machine-a"), ("café", "cafe\u0301")):
            with self.subTest(first=first, second=second), self.assertRaisesRegex(ValueError, "重复"):
                barrier.extract_oracles(oracle_block(first) + oracle_block(second))

    def test_extract_oracles_rejects_mismatched_end_name(self) -> None:
        text = ("<!-- ORACLE:machine-a BEGIN -->\n```haskell\nmodule Oracle where\n```\n"
                "<!-- ORACLE:machine-b END -->\n")
        with self.assertRaises(ValueError):
            barrier.extract_oracles(text)

    def test_two_generations_do_not_swallow_each_other(self) -> None:
        """ORACLE 与 SEMANTICS 围栏互不吞并（两种先后顺序都验）。"""
        oracle = oracle_block("m", "module Oracle where\noracleTok = 1\n")
        semantics = semantics_block("m", "module Semantics where\nsemTok = 2\n")
        for text in (oracle + semantics, semantics + oracle):
            with self.subTest(order="oracle-first" if text.startswith("<!-- ORACLE") else "sem-first"):
                oracles = barrier.extract_oracles(text)
                self.assertEqual([name for name, _ in oracles], ["m"])
                self.assertIn("oracleTok", oracles[0][1])
                self.assertNotIn("semTok", oracles[0][1])
                sems = barrier.extract_semantics(text)
                self.assertEqual([name for name, _ in sems], ["m"])
                self.assertIn("semTok", sems[0][1])
                self.assertNotIn("oracleTok", sems[0][1])

    def test_extract_semantics_rejects_begin_only_block(self) -> None:
        text = "<!-- SEMANTICS:m BEGIN -->\n```haskell\nmodule Semantics where\nv = 1\n```\n"
        with self.assertRaisesRegex(ValueError, "BEGIN 未配对"):
            barrier.extract_semantics(text)
        self.assertEqual(barrier.extract_oracles(text), [])

    def test_model_fence_examples_and_inline_ticks(self) -> None:
        for kind, module, extract in (
            ("SEMANTICS", "Semantics", barrier.extract_semantics),
            ("ORACLE", "Oracle", barrier.extract_oracles),
        ):
            code = f"module {module} where\n-- ``` is part of the comment\nx = True\n"
            example = (f"<!-- {kind}:example BEGIN -->\n```haskell\n{code}```\n"
                       f"<!-- {kind}:example END -->\n")
            model = (f" <!-- {kind}:active BEGIN -->\n  ~~~~haskell \n"
                     f"  module {module} where\n  -- <!-- {kind}:ghost BEGIN -->\n"
                     f"  -- ``` stays inside the code\n  x = True\n  ~~~~~  \n"
                     f" <!-- {kind}:active END -->\n")
            hidden = ("~~~~~markdown\n" + example + "~~~~~\n"
                      + "<pre>\n" + example + "</pre>\n\n"
                      + '<x-example title="这是一份示例">\n' + example + "</x-example>\n\n"
                      + "<?sample\n" + example + "?>\n\n"
                      + "<![CDATA[\n" + example + "]]>\n\n"
                      + ':::: {.note data-title="}"} :::: \n' + example + ":::\n"
                      + ":::note[示例]\n" + example + ":::\n"
                      + "> " + example.strip().replace("\n", "\n> ") + "\n")
            with self.subTest(kind=kind):
                got = extract((hidden + model).replace("\n", "\r\n"))
                self.assertEqual([name for name, _ in got], ["active"])
                self.assertEqual(got[0][1], (
                    f"module {module} where\r\n-- <!-- {kind}:ghost BEGIN -->\r\n"
                    "-- ``` stays inside the code\r\nx = True\r\n"))

    def test_model_requires_matching_fence_line_and_only_one_fence(self) -> None:
        good = oracle_block("m")
        for bad in (
            good.replace("```\n<!-- ORACLE", "``\n<!-- ORACLE"),
            good.replace("```\n<!-- ORACLE", "``` with trailing text\n<!-- ORACLE"),
            good.replace("```\n<!-- ORACLE", "```\nExtra text\n<!-- ORACLE"),
            good.replace("```\n<!-- ORACLE", "```\n```haskell\nx = 1\n```\n<!-- ORACLE"),
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                barrier.extract_oracles(bad)

    def test_named_data_fences_reject_duplicate_active_blocks(self) -> None:
        for kind, extract, payload in (
            ("LABEL", barrier.extract_labels, "state S0 = 初始"),
            ("ORACLE-LABEL", barrier.extract_oracle_labels, "state S0 = 初始"),
            ("ORACLE-ERRMAP", barrier.extract_errmap, "raw timeout = ErrTimeout"),
        ):
            block = f"~~~{kind}:m \n{payload}\n~~~~\n"
            with self.subTest(kind=kind):
                example = f"````markdown\n{block}````\n"
                self.assertEqual(extract(example + block, "m"), extract(block, "m"))
                with self.assertRaisesRegex(ValueError, f"{kind}:m 围栏重复"):
                    extract(example + block * 2, "m")
                with self.assertRaisesRegex(ValueError, f"{kind}:m 围栏未闭合"):
                    extract(block.removesuffix("~~~~\n"), "m")

    def test_generated_view_keeps_surrounding_markdown_and_line_endings(self) -> None:
        for kind, check, update in (
            ("RENDERED", barrier.check_rendered_fence,
             lambda file: barrier.update_rendered_fence(file, "m", "stateDiagram-v2\n[*] --> New")),
            ("RENDERED-ORACLE", barrier.check_oracle_rendered_fence,
             lambda file: barrier.update_oracle_rendered_fences(
                 file, [("m", "stateDiagram-v2\n[*] --> New")])),
        ):
            sample = (f" <!-- {kind}:m BEGIN -->\r\n"
                      "  ~~~~mermaid  \r\n  stateDiagram-v2\r\n  [*] --> Old\r\n  ~~~~~\r\n"
                      f" <!-- {kind}:m END -->\r\n")
            prefix = "````markdown\r\n" + sample + "````\r\n"
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as directory:
                spec = pathlib.Path(directory) / "spec.md"
                spec.write_bytes((prefix + sample).encode())
                self.assertEqual(check(spec, "m", "stateDiagram-v2\n[*] --> Different"), 1)
                update(spec)
                self.assertEqual(spec.read_bytes(), (prefix + sample.replace("Old", "New")).encode())
                self.assertEqual(check(spec, "m", "stateDiagram-v2\n[*] --> New"), 0)

    def test_extract_oracle_labels_returns_four_buckets(self) -> None:
        text = label_fence("m",
                           "state Start = 未解析\n"
                           "event EvStep = 一步\n"
                           "detail D0 = 细节\n"
                           "note Start = 备注\n")
        labels = barrier.extract_oracle_labels(text, "m")
        self.assertEqual(set(labels), {"state", "event", "detail", "note"})
        self.assertEqual(labels["state"], [("Start", "未解析")])
        self.assertEqual(labels["event"], [("EvStep", "一步")])
        self.assertEqual(labels["detail"], [("D0", "细节")])
        self.assertEqual(labels["note"], [("Start", "备注")])

    def test_extract_oracle_labels_missing_fence_is_empty(self) -> None:
        labels = barrier.extract_oracle_labels(oracle_block("m"), "m")
        self.assertEqual(set(labels), {"state", "event", "detail", "note"})
        self.assertTrue(all(v == [] for v in labels.values()))

    def test_extract_oracle_labels_rejects_unknown_key(self) -> None:
        text = label_fence("m", "phase Start = 未解析\n")
        with self.assertRaises(ValueError):
            barrier.extract_oracle_labels(text, "m")

    def test_extract_oracle_labels_rejects_malformed_line(self) -> None:
        text = label_fence("m", "state Start 未解析\n")
        with self.assertRaises(ValueError):
            barrier.extract_oracle_labels(text, "m")

    def test_extract_oracle_labels_ignores_other_fences(self) -> None:
        text = (oracle_block("m")
                + errmap_fence("m", "raw none = ErrNone\n")
                + label_fence("m", "state Start = 起点\n"))
        labels = barrier.extract_oracle_labels(text, "m")
        self.assertEqual(labels["state"], [("Start", "起点")])

    def test_extract_errmap_pairs(self) -> None:
        text = errmap_fence("m", "raw none = ErrNone\nraw code_1 = ErrSample\n")
        self.assertEqual(barrier.extract_errmap(text, "m"),
                         [("none", "ErrNone"), ("code_1", "ErrSample")])

    def test_extract_errmap_missing_fence_is_empty(self) -> None:
        self.assertEqual(barrier.extract_errmap(oracle_block("m"), "m"), [])

    def test_extract_errmap_rejects_conflicting_duplicate(self) -> None:
        """同一原始身份映射到不同 Err：冲突必须报错，不得静默取其一。"""
        text = errmap_fence("m", "raw x = ErrA\nraw x = ErrB\n")
        with self.assertRaises(ValueError):
            barrier.extract_errmap(text, "m")

    def test_extract_errmap_rejects_malformed_line(self) -> None:
        text = errmap_fence("m", "ErrA = ErrA\n")
        with self.assertRaises(ValueError):
            barrier.extract_errmap(text, "m")

    def test_extract_errmap_ignores_oracle_and_label_fences(self) -> None:
        text = (oracle_block("m")
                + label_fence("m", "state Start = 起点\n")
                + errmap_fence("m", "raw none = ErrNone\n"))
        self.assertEqual(barrier.extract_errmap(text, "m"), [("none", "ErrNone")])


class OracleImportTest(unittest.TestCase):
    """Cross-spec imports use real parsers/loaders over isolated synthetic specs."""

    def setUp(self) -> None:
        self.temporary_root = tempfile.TemporaryDirectory(prefix="oracle-import-")
        self.root = pathlib.Path(self.temporary_root.name)
        self.addCleanup(self.temporary_root.cleanup)
        self.root_patch = mock.patch.object(barrier, "REPO_ROOT", self.root)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)
        for spec_name, oracle_name, semantics_name, marker in (
            (IMPORT_SPEC_A, IMPORT_MACHINE_A, IMPORT_MACHINE_A, "syntheticAlphaMarker"),
            (IMPORT_SPEC_B, IMPORT_MACHINE_B, IMPORT_MACHINE_B, "syntheticBetaMarker"),
        ):
            spec_dir = self.root / "docs" / "specs" / spec_name
            spec_dir.mkdir(parents=True)
            (spec_dir / "spec.md").write_text(
                oracle_block(oracle_name, f"module Oracle where\n{marker} = 1\n")
                + semantics_block(semantics_name,
                                  "module Semantics where\ntraceExempt = False\n"),
                encoding="utf-8", newline="\n")

    def test_oracle_import_rewrites_module_oracle_not_semantics(self) -> None:
        raw = (f"module Oracle where\n"
               f"corespec import {IMPORT_SPEC_A} {IMPORT_MACHINE_A} as ModelA\n"
               f"linked = 1\n")
        root, modules = barrier.resolve_corespec_imports(raw, stack=("fixture/root",),
                                                         module_name="Oracle")
        self.assertNotIn("corespec import", root)
        self.assertIn("import qualified ModelA", root)
        self.assertEqual([alias for alias, _ in modules], ["ModelA"])
        imported = modules[0][1]
        self.assertIn("module ModelA", imported)
        self.assertNotIn("module Semantics", imported)
        self.assertIn("syntheticAlphaMarker", imported)

    def test_semantics_import_remains_default(self) -> None:
        raw = (f"module Semantics where\n"
               f"corespec import {IMPORT_SPEC_A} {IMPORT_MACHINE_A} as ModelA\n"
               f"linked = 1\n")
        _root, modules = barrier.resolve_corespec_imports(raw, stack=("fixture/root",))
        self.assertEqual([alias for alias, _ in modules], ["ModelA"])
        self.assertIn("module ModelA", modules[0][1])
        self.assertIn("traceExempt", modules[0][1])

    def test_oracle_import_missing_block_fails(self) -> None:
        raw = f"corespec import {IMPORT_SPEC_A} missing as Nope\n"
        with self.assertRaises(barrier.CorespecImportError) as caught:
            barrier.resolve_corespec_imports(raw, stack=("fixture/root",), module_name="Oracle")
        self.assertIn("没有 ORACLE:missing", str(caught.exception))

    def test_oracle_import_cycle_fails(self) -> None:
        raw = f"corespec import {IMPORT_SPEC_A} {IMPORT_MACHINE_A} as ModelA\n"
        with self.assertRaises(barrier.CorespecImportError) as caught:
            barrier.resolve_corespec_imports(
                raw, stack=(f"{IMPORT_SPEC_A}/{IMPORT_MACHINE_A}",), module_name="Oracle")
        self.assertIn("成环", str(caught.exception))

    def test_oracle_import_alias_conflict_fails(self) -> None:
        for alias in ("Duplicate", "DUPLICATE"):
            raw = (f"corespec import {IMPORT_SPEC_A} {IMPORT_MACHINE_A} as Duplicate\n"
                   f"corespec import {IMPORT_SPEC_B} {IMPORT_MACHINE_B} as {alias}\n")
            with self.subTest(alias=alias), self.assertRaisesRegex(barrier.CorespecImportError, alias):
                barrier.resolve_corespec_imports(raw, stack=("fixture/root",), module_name="Oracle")

    def test_import_rejects_names_of_files_used_by_the_compiler(self) -> None:
        for module, aliases in (
            ("Oracle", ("Oracle", "ORACLE", "Main", "SpecOracle", "Aux")),
            ("Semantics", ("Semantics", "Labels", "Main", "SpecDriver")),
        ):
            for alias in aliases:
                raw = f"corespec import {IMPORT_SPEC_A} {IMPORT_MACHINE_A} as {alias}\n"
                with self.subTest(module=module, alias=alias), self.assertRaisesRegex(
                    barrier.CorespecImportError, f"别名 {alias} 与固定模块或保留文件名冲突"
                ):
                    barrier.resolve_corespec_imports(raw, stack=("fixture/root",), module_name=module)

    def test_oracle_transitive_import_rejects_root_module_alias(self) -> None:
        root_spec = self.root / "docs" / "specs" / IMPORT_SPEC_A / "spec.md"
        root_spec.write_text(oracle_block(
            IMPORT_MACHINE_A, "module Oracle where\n"
            f"corespec import {IMPORT_SPEC_B} {IMPORT_MACHINE_B} as Oracle\n"), encoding="utf-8")
        raw = f"corespec import {IMPORT_SPEC_A} {IMPORT_MACHINE_A} as ModelA\n"
        with self.assertRaisesRegex(barrier.CorespecImportError, "别名 Oracle"):
            barrier.resolve_corespec_imports(raw, stack=("fixture/root",), module_name="Oracle")

    def test_oracle_import_missing_spec_fails(self) -> None:
        raw = "corespec import no-such-spec-xyz machine as X\n"
        with self.assertRaises(barrier.CorespecImportError):
            barrier.resolve_corespec_imports(raw, stack=("fixture/root",), module_name="Oracle")

    def test_oracle_import_expands_recursively(self) -> None:
        """Expand three real synthetic specs recursively and exclude the caller block."""
        specs = self.root / "docs" / "specs"

        def put(name: str, body: str) -> None:
            spec_dir = specs / name
            spec_dir.mkdir(parents=True)
            (spec_dir / "spec.md").write_text(body, encoding="utf-8", newline="\n")

        put("synthetic-leaf", oracle_block("leaf", "module Oracle where\nleaf = 3\n"))
        put("synthetic-mid", oracle_block(
            "mid", "module Oracle where\n"
                  "corespec import synthetic-leaf leaf as Leaf\nmid = 2\n")
            + semantics_block("mid", "module Semantics where\nsemanticTrap = 1\n"))
        raw = ("module Oracle where\n"
               "corespec import synthetic-mid mid as Mid\nroots = 1\n")
        root, modules = barrier.resolve_corespec_imports(
            raw, stack=("synthetic-root/root",), module_name="Oracle")

        self.assertIn("import qualified Mid", root)
        self.assertNotIn("corespec import", root)
        self.assertEqual(sorted(alias for alias, _ in modules), ["Leaf", "Mid"])
        by_alias = dict(modules)
        self.assertIn("module Mid", by_alias["Mid"])
        self.assertIn("import qualified Leaf", by_alias["Mid"])
        self.assertIn("module Leaf", by_alias["Leaf"])
        self.assertNotIn("semanticTrap", "".join(code for _, code in modules))


class OracleCliTest(unittest.TestCase):
    """``--oracle`` 门编排：缺块 / 缺语料 / 失败闭合 / 路由 / 分组合写入。"""

    def setUp(self) -> None:
        self.temporary_root = tempfile.TemporaryDirectory(prefix="oracle-cli-")
        self.work = pathlib.Path(self.temporary_root.name)
        self.addCleanup(self.temporary_root.cleanup)
        root_patch = mock.patch.object(barrier, "REPO_ROOT", self.work)
        root_patch.start()
        self.addCleanup(root_patch.stop)
        scratch_patch = mock.patch.object(
            barrier, "SCRATCH_ROOT", self.work / ".tmp" / "core-spec")
        scratch_patch.start()
        self.addCleanup(scratch_patch.stop)

    # --------------------------------------------------------------- helpers
    def make_spec(
        self,
        machines: tuple[str, ...],
        *,
        traces: bool = True,
        omit_traces: tuple[str, ...] = (),
        empty_traces: tuple[str, ...] = (),
        view_anchor: bool = True,
    ) -> pathlib.Path:
        spec_dir = pathlib.Path(tempfile.mkdtemp(dir=self.work, prefix="spec-"))
        (spec_dir / "traces").mkdir()
        chunks = ["# fixture\n"]
        for machine in machines:
            chunks.append(oracle_block(machine))
            chunks.append(label_fence(machine, f"state Start = 起点\n"
                                               f"event EvStep = 一步\n"
                                               f"detail D0 = 细节\n"))
            chunks.append(errmap_fence(machine, "raw none = ErrNone\n"))
            if view_anchor:
                chunks.append(f"<!-- RENDERED-ORACLE:{machine} BEGIN -->\n```mermaid\n"
                              f"{DEFAULT_RENDERED}```\n<!-- RENDERED-ORACLE:{machine} END -->\n")
            if traces and machine not in omit_traces:
                corpus = "" if machine in empty_traces else oracle_corpus(
                    machine, f"CORPUS_ONLY_{machine.upper()}")
                (spec_dir / "traces" / f"{machine}.oracle").write_text(
                    corpus, encoding="utf-8", newline="\n")
        (spec_dir / "spec.md").write_text("\n".join(chunks), encoding="utf-8", newline="\n")
        return spec_dir

    def make_semantics_only_spec(self) -> pathlib.Path:
        spec_dir = self.work / "spec-sem"
        spec_dir.mkdir()
        (spec_dir / "spec.md").write_text(
            "# fixture\n" + semantics_block("m"), encoding="utf-8", newline="\n")
        return spec_dir

    def run_cli(self, argv: list[str], stub: DriverStub) -> tuple[int, str]:
        """跑真实 ``main()``：只在 subprocess / ghc 探测边界打桩，结论只看退出码。"""
        out = io.StringIO()
        with mock.patch.object(barrier.subprocess, "run", stub):
            with mock.patch.object(barrier.shutil, "which", return_value="ghc"):
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                    try:
                        rc = barrier.main(argv)
                    except SystemExit as exc:      # 参数解析器与声明的 CLI 调用不一致
                        self.fail(f"main 拒绝参数 {argv}：SystemExit({exc.code})")
        return rc, out.getvalue()

    # ---------------------------------------------------------------- tests
    def test_oracle_cli_without_block_exits_nonzero(self) -> None:
        spec_dir = self.make_semantics_only_spec()
        rc, out = self.run_cli([str(spec_dir), "--oracle"], DriverStub())
        self.assertNotEqual(rc, 0, out)

    def test_oracle_cli_no_corpus_uses_graph_deferred_count(self) -> None:
        """无本机 `traces/<m>.oracle`：声明条数**只**从 graph 的 `WITNESS DEFERRED <n>` 读。

        * ``n > 0`` → 未验证（退 3）且**零** tracecheck 调用；
        * ``n == 0`` → 迹线门**跳过**（不红、同样零调用），但**该机器不计 strict pass** →
          整体仍退 3（契约 §4.4：零证据不得算绿）；
        * 读不出该行 → fail-closed 视作 ``n > 0`` → 退 3；
        * 不使用其他报告作为计数来源。
        """
        cases = (
            ("witness>0", (3, GRAPH_NEUTRAL), 3),
            ("witness==0-skip-not-strict-pass", (0, DEFAULT_GRAPH), 3),
            ("no-marker-fail-closed", (0, DEFAULT_GRAPH.replace("WITNESS DEFERRED 0\n", "")), 3),
        )
        for label, graph, expect in cases:
            with self.subTest(case=label):
                spec_dir = self.make_spec(("a",), traces=False)
                stub = DriverStub(graph=graph, review=(0, ""))
                rc, out = self.run_cli([str(spec_dir), "--oracle"], stub)
                self.assertEqual(rc, expect, out)
                self.assertEqual(stub.tracecheck_inputs(), [], out)

    def test_oracle_cli_checks_without_snapshot_storage(self) -> None:
        spec_dir = self.make_spec(("a",))
        rc, out = self.run_cli([str(spec_dir), "--oracle"], DriverStub(review=(0, "")))
        self.assertEqual(rc, 0, out)
        self.assertFalse((spec_dir / "snapshots").exists())

    def test_oracle_cli_zero_witness_with_corpus_still_tracechecked(self) -> None:
        """`n==0` **且有**语料：照常交 tracecheck 判定；全 PASS 且各门干净 → 可 strict pass。

        与"无语料 → 跳过且不计 strict pass"是两条不同的路（契约 §4.4）：有语料时语料是证据，
        仍走驱动，不因 requiredWitnesses=0 而跳过。
        """
        spec_dir = self.make_spec(("a",))
        stub = DriverStub(review=(0, ""))
        rc, out = self.run_cli([str(spec_dir), "--oracle"], stub)
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(stub.tracecheck_inputs()), 1, out)
        self.assertIn("CORPUS_ONLY_A", stub.tracecheck_inputs()[0], out)

    def test_oracle_cli_rejects_other_machine_corpus(self) -> None:
        """只有别的机器的语料：本机器仍算缺证据（未验证），且不喂它的语料给它。"""
        spec_dir = self.make_spec(("a", "b"), omit_traces=("a",))
        stub = DriverStub(review=(0, ""))
        rc, out = self.run_cli([str(spec_dir), "--oracle"], stub)
        self.assertEqual(rc, 3, out)
        payloads = stub.tracecheck_inputs()
        self.assertEqual(len(payloads), 1, out)
        self.assertIn("CORPUS_ONLY_B", payloads[0], out)
        self.assertNotIn("CORPUS_ONLY_A", payloads[0], out)

    def test_oracle_cli_empty_corpus_is_handed_to_driver(self) -> None:
        """空文件（零记录）屏障**不拦**：原样交 tracecheck，由驱动按 §5 `empty` 判 FAIL。

        驱动退 2 → 屏障 FAIL（1）。
        """
        spec_dir = self.make_spec(("a",), empty_traces=("a",))
        stub = DriverStub(tracecheck=(2, "FAIL empty line=0 输入无任何记录\nSTRICT no\n"),
                          review=(0, ""))
        rc, out = self.run_cli([str(spec_dir), "--oracle"], stub)
        self.assertEqual(rc, 1, out)
        self.assertEqual(stub.tracecheck_inputs(), [""], out)

    def test_oracle_cli_invalid_utf8_is_a_trace_failure(self) -> None:
        spec_dir = self.make_spec(("a",))
        (spec_dir / "traces" / "a.oracle").write_bytes(b"\xff")
        stub = DriverStub()
        rc, out = self.run_cli([str(spec_dir), "--oracle"], stub)
        self.assertEqual(rc, 1, out)
        self.assertIn("[FAIL] trace-encoding", out)
        self.assertEqual(stub.tracecheck_inputs(), [], out)

    def test_oracle_cli_maps_driver_exit_codes(self) -> None:
        """驱动退出码契约 §4.4：1→屏障 2（用法错）、2→屏障 1、3→屏障 3、124→屏障 1。"""
        for label, kwargs, expect in (
            ("usage-1", {"graph": (1, "")}, 2),
            ("fail-2", {"graph": (2, "FAIL invariant violation\n")}, 1),
            ("unverified-3", {"tracecheck": (3, "UNVERIFIED Foo required-path-unreached\n")}, 3),
            ("timeout-124", {"graph": (124, "WARN partial\n")}, 1),
            ("start-failed-127", {"tracecheck": (127, "UNVERIFIED partial\n")}, 1),
        ):
            with self.subTest(case=label):
                spec_dir = self.make_spec(("a",))
                stub = DriverStub(review=(0, ""), **kwargs)
                rc, out = self.run_cli([str(spec_dir), "--oracle"], stub)
                self.assertEqual(rc, expect, out)

    def test_oracle_cli_graph_neutral_markers(self) -> None:
        """graph 的 `WITNESS DEFERRED`/自身 `STRICT no`/partial coverage **中性**；
        只有真 WARN/UNVERIFIED 才非绿（评审门打桩为干净以隔离该轴）。"""
        spec_dir = self.make_spec(("a",))
        neutral = DriverStub(graph=(3, GRAPH_NEUTRAL), review=(0, ""))
        rc, out = self.run_cli([str(spec_dir), "--oracle"], neutral)
        self.assertEqual(rc, 0, out)
        warned = DriverStub(graph=(3, "WARN coverage-partial\nSTRICT no\n"), review=(0, ""))
        rc, out = self.run_cli([str(spec_dir), "--oracle"], warned)
        self.assertEqual(rc, 3, out)

    def test_oracle_cli_unexplained_graph_exit_3_stays_unverified(self) -> None:
        spec_dir = self.make_spec(("a",))
        for graph_out in ("", "STRICT no\n", "WITNESS DEFERRED 0\nSTRICT no\n",
                          "WITNESS DEFERRED 2\n", "NOTE WITNESS DEFERRED 2\nSTRICT no\n",
                          "WITNESS DEFERRED 2\nWITNESS DEFERRED 1\nSTRICT no\n",
                          "WITNESS DEFERRED 2\nWARN pending\nSTRICT no\n"):
            with self.subTest(graph_out=graph_out):
                stub = DriverStub(graph=(3, graph_out), review=(0, ""))
                rc, out = self.run_cli([str(spec_dir), "--oracle"], stub)
                self.assertEqual(rc, 3, out)

    def test_oracle_cli_empty_driver_output_is_fail(self) -> None:
        """驱动退出 0 但输出为空：失败闭合（退 1），不得当通过。"""
        spec_dir = self.make_spec(("a",))
        for label, kwargs in (("graph", {"graph": (0, "")}),
                              ("tracecheck", {"tracecheck": (0, "")}),
                              ("graph-without-protocol", {"graph": (0, "ordinary output\n")}),
                              ("tracecheck-strict-no", {"tracecheck": (0, "STRICT no\n")}),
                              ("tracecheck-no-records", {"tracecheck": (0, "STRICT yes\n")})):
            with self.subTest(mode=label):
                stub = DriverStub(review=(0, ""), **kwargs)
                rc, out = self.run_cli([str(spec_dir), "--oracle"], stub)
                self.assertEqual(rc, 1, out)

    def test_oracle_cli_rejects_nonzero_driver_exit(self) -> None:
        """未约定的非零（如 5）也按 fail-closed 判 FAIL（1）。"""
        spec_dir = self.make_spec(("a",))
        stub = DriverStub(tracecheck=(5, "FAIL something\n"), review=(0, ""))
        rc, out = self.run_cli([str(spec_dir), "--oracle"], stub)
        self.assertEqual(rc, 1, out)

    def test_oracle_cli_missing_view_anchor_is_not_strict(self) -> None:
        """缺 RENDERED-ORACLE 锚点 → 视图门未执行 → 本次不得判 strict（退 3）。

        这里把评审门打桩成"干净"，隔离证明：单靠视图门被跳过就足以否掉 strict。
        """
        spec_dir = self.make_spec(("a",), view_anchor=False)
        stub = DriverStub(review=(0, ""))
        rc, out = self.run_cli([str(spec_dir), "--oracle"], stub)
        self.assertEqual(rc, 3, out)

    def test_oracle_cli_missing_review_is_not_strict(self) -> None:
        """门全绿但缺 ORACLE 评审留档 → 不得判 strict（退 3，不得冒充 review pass）。"""
        spec_dir = self.make_spec(("a",))
        stub = DriverStub(review=DEFAULT_REVIEW)
        rc, out = self.run_cli([str(spec_dir), "--oracle"], stub)
        self.assertEqual(rc, 3, out)

    def test_oracle_cli_review_failure_takes_precedence_over_unverified(self) -> None:
        spec_dir = self.make_spec(("a",), traces=False)
        for review_status in ((1, "[FAIL] 评审存在未闭环阻断项\n"), (124, "[UNVERIFIED] partial\n")):
            with self.subTest(review_status=review_status):
                stub = DriverStub(review=review_status)
                rc, out = self.run_cli([str(spec_dir), "--oracle"], stub)
                self.assertEqual(rc, 1, out)
                self.assertIn("[FAIL] ORACLE 评审门失败", out)

    def test_oracle_cli_routes_only_owning_corpus(self) -> None:
        """跨机语料不得混装：每台机器的驱动实例只收到自己的 traces/<machine>.oracle。

        The review record is absent, so the result stays unverified without a
        hard failure. Every machine still runs so the corpus-routing assertions
        can be observed.
        """
        spec_dir = self.make_spec(("a", "b"))
        stub = DriverStub()
        rc, out = self.run_cli([str(spec_dir), "--oracle"], stub)
        self.assertEqual(rc, 3, out)      # 机器门全过；仅评审留档缺（本夹具无 records）
        payloads = stub.tracecheck_inputs()
        self.assertEqual(len(payloads), 2, out)
        self.assertEqual(sum("CORPUS_ONLY_A" in p for p in payloads), 1, out)
        self.assertEqual(sum("CORPUS_ONLY_B" in p for p in payloads), 1, out)
        for payload in payloads:
            self.assertFalse("CORPUS_ONLY_A" in payload and "CORPUS_ONLY_B" in payload,
                             "同一机器实例收到了两台机器的语料")

    def test_oracle_cli_update_rendered_validates_all_before_writing(self) -> None:
        spec_dir = self.make_spec(("a", "b"))
        spec = spec_dir / "spec.md"
        before_spec = spec.read_bytes()
        stub = DriverStub(render=[(0, "stateDiagram-v2\n  A --> B"), (2, "")])
        rc, out = self.run_cli([str(spec_dir), "--oracle", "--update-rendered"], stub)
        self.assertEqual(rc, 1, out)
        self.assertEqual(spec.read_bytes(), before_spec)
        self.assertFalse((spec_dir / "snapshots").exists())

    def test_oracle_cli_update_rendered_updates_all_views(self) -> None:
        spec_dir = self.make_spec(("a", "b"))
        one = "stateDiagram-v2\n  A --> End"
        two = "stateDiagram-v2\n  B --> End"
        stub = DriverStub(render=[(0, one), (0, two)])
        rc, out = self.run_cli([str(spec_dir), "--oracle", "--update-rendered"], stub)
        self.assertEqual(rc, 0, out)
        text = (spec_dir / "spec.md").read_text(encoding="utf-8")
        for name, view in (("a", one), ("b", two)):
            self.assertIn(f"<!-- RENDERED-ORACLE:{name} BEGIN -->\n```mermaid\n{view}\n```", text)
        self.assertFalse((spec_dir / "snapshots").exists())

    def test_oracle_cli_update_rejects_missing_anchor(self) -> None:
        spec_dir = self.make_spec(("a",), view_anchor=False)
        markdown = spec_dir / "spec.md"
        old = markdown.read_bytes()
        stub = DriverStub()
        rc, out = self.run_cli([str(spec_dir), "--oracle", "--update-rendered"], stub)
        self.assertEqual(rc, 1, out)
        self.assertIn("缺少锚点", out)
        self.assertEqual(markdown.read_bytes(), old)
        self.assertEqual(stub.calls, [])

    def test_oracle_cli_review_uses_compiled_inputs_and_detects_changes(self) -> None:
        spec_dir = self.make_spec(("a",))
        markdown = spec_dir / "spec.md"
        old = markdown.read_text(encoding="utf-8").replace(
            "module Oracle where\n", "module Oracle where\ncorespec import dependency b as Child\n")
        markdown.write_text(old, encoding="utf-8")
        dep = self.work / "docs/specs/dependency/spec.md"
        dep.parent.mkdir(parents=True)
        dep_text = oracle_block("b")
        dep.write_text(dep_text, encoding="utf-8")
        stub = DriverStub(review=(0, ""))

        def change_dependency_during_review(cmd, **kwargs):
            if "--check" in cmd:
                self.assertIn("--input-snapshot", cmd)
                self.assertEqual(json.loads(kwargs["input"]), {str(markdown): old, str(dep): dep_text})
                dep.write_text(dep_text.replace("value = 1", "value = 2"), encoding="utf-8")
            return stub(cmd, **kwargs)

        rc, out = self.run_cli([str(spec_dir), "--oracle"], change_dependency_during_review)
        self.assertEqual(rc, 1, out)
        self.assertIn("运行期间输入已改变", out)
        self.assertNotIn("ORACLE 全部门绿", out)

    def test_oracle_cli_update_preserves_concurrent_edits(self) -> None:
        spec_dir = self.make_spec(("a",))
        markdown = spec_dir / "spec.md"
        edited = markdown.read_text(encoding="utf-8") + "\n新的规格内容。\n"
        stub = DriverStub(render=(0, "stateDiagram-v2\n  A --> B"))

        def edit_while_rendering(cmd, **kwargs):
            if "render" in cmd:
                markdown.write_text(edited, encoding="utf-8")
            return stub(cmd, **kwargs)

        rc, out = self.run_cli([str(spec_dir), "--oracle", "--update-rendered"], edit_while_rendering)
        self.assertEqual(rc, 1, out)
        self.assertIn("运行期间输入已改变", out)
        self.assertEqual(markdown.read_text(encoding="utf-8"), edited)

if __name__ == "__main__":
    unittest.main()
