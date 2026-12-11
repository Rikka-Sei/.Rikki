#!/usr/bin/env python3
"""ORACLE review hash and CLI behavior tests."""
from __future__ import annotations

import contextlib
import io
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

TOOLS = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

import spec_review as review  # noqa: E402

F = "```"


def fixture_spec(oracle_code="module Oracle where\nx = 1\n",
                 errmap="raw none = ErrNone\n") -> str:
    return (
        "# fixture\n\n"
        "<!-- SEMANTICS:m BEGIN -->\n" + F + "haskell\nmodule Semantics where\nv = 1\n"
        + F + "\n<!-- SEMANTICS:m END -->\n\n"
        + F + "LABEL:m\nstate S = 起点\n" + F + "\n\n"
        + "<!-- ORACLE:m BEGIN -->\n" + F + "haskell\n" + oracle_code + F + "\n"
        + "<!-- ORACLE:m END -->\n\n"
        + F + "ORACLE-LABEL:m\nstate S = 起点\n" + F + "\n\n"
        + F + "ORACLE-ERRMAP:m\n" + errmap + F + "\n"
    )


def machine_block(kind: str, name: str, end: str | None = None) -> str:
    module = "Oracle" if kind == "ORACLE" else "Semantics"
    return (f"<!-- {kind}:{name} BEGIN -->\n{F}haskell\nmodule {module} where\n{F}\n"
            f"<!-- {kind}:{end or name} END -->\n")


class OracleReviewHashTest(unittest.TestCase):
    def test_oracle_generation_hashes_oracle_fences(self) -> None:
        base = fixture_spec()
        h = review.machine_hash(base, "m", generation="Oracle")
        self.assertRegex(h, r"^[0-9a-f]{16}$")
        # 改 ORACLE 代码 → 哈希变
        self.assertNotEqual(
            h, review.machine_hash(fixture_spec(oracle_code="module Oracle where\nx = 2\n"),
                                   "m", generation="Oracle"))
        # 改 ORACLE-ERRMAP → 哈希变（原始错误身份是契约证据）
        self.assertNotEqual(
            h, review.machine_hash(fixture_spec(errmap="raw none = ErrNone\nraw z = ErrZ\n"),
                                   "m", generation="Oracle"))

    def test_oracle_hash_ignores_legacy_fences(self) -> None:
        base = fixture_spec()
        h = review.machine_hash(base, "m", generation="Oracle")
        # 只改 SEMANTICS / LABEL → ORACLE 哈希不得变（否则旧代一改就误判 ORACLE 留档过期）
        legacy_changed = base.replace("module Semantics where\nv = 1",
                                      "module Semantics where\nv = 999")
        legacy_changed = legacy_changed.replace(F + "LABEL:m\nstate S = 起点\n",
                                                F + "LABEL:m\nstate S = 新名\n")
        self.assertNotEqual(legacy_changed, base)
        self.assertEqual(h, review.machine_hash(legacy_changed, "m", generation="Oracle"))
        # 旧代缺省哈希仍走 SEMANTICS/LABEL，与 ORACLE 哈希不同
        self.assertNotEqual(h, review.machine_hash(base, "m"))

    def test_legacy_hash_ignores_oracle_fences(self) -> None:
        base = fixture_spec().replace(F + "ORACLE-LABEL:m\n", F + "ORACLE-LABEL:m title\n")
        changed = (base.replace("module Oracle where\nx = 1", "module Oracle where\nx = 2")
                   .replace("raw none = ErrNone", "raw none = ErrChanged")
                   .replace(F + "ORACLE-LABEL:m title\nstate S = 起点\n",
                            F + "ORACLE-LABEL:m title\nstate S = 新名\n"))
        self.assertEqual(review.machine_hash(base, "m"), review.machine_hash(changed, "m"))


class OracleReviewCliTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_root = tempfile.TemporaryDirectory(prefix="oracle-review-")
        self.root = pathlib.Path(self.temporary_root.name)
        self.addCleanup(self.temporary_root.cleanup)
        root_patch = mock.patch.object(review, "REPO_ROOT", self.root)
        root_patch.start()
        self.addCleanup(root_patch.stop)
        self.spec_dir = self.root / "fixture-spec"
        self.spec_dir.mkdir()
        (self.spec_dir / "spec.md").write_text(fixture_spec(), encoding="utf-8", newline="\n")

    def run_review(self, argv: list[str]) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                rc = review.main(argv)
            except SystemExit as exc:      # 参数解析器与声明的 CLI 调用不一致
                self.fail(f"spec_review 拒绝参数 {argv}：SystemExit({exc.code})")
        return rc, out.getvalue()

    def run_cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, str(TOOLS / "spec_review.py"),
                               str(self.spec_dir), *args], capture_output=True, text=True, check=False)

    def test_review_file_name_collision_blocks_both_generations_before_io(self) -> None:
        reviews = self.spec_dir / "reviews"
        reviews.mkdir()
        findings = self.root / "findings.md"
        findings.write_text("hash: 0000000000000000\n旧的评审结论。\n", encoding="utf-8")
        for legacy_name, oracle_name in (("alpha.oracle", "alpha"), ("CAFÉ.ORACLE", "cafe\u0301")):
            with self.subTest(legacy_name=legacy_name, oracle_name=oracle_name):
                spec = (machine_block("SEMANTICS", "first")
                        + machine_block("ORACLE", "first")
                        + machine_block("SEMANTICS", legacy_name)
                        + machine_block("ORACLE", oracle_name))
                (self.spec_dir / "spec.md").write_text(spec, encoding="utf-8")
                for extension in ("prompt", "review"):
                    (reviews / f"{legacy_name}.{extension}.md").write_text(
                        "既有文件，禁止覆盖。\n", encoding="utf-8")
                before = {path.name: path.read_bytes() for path in reviews.iterdir()}

                for flags, name in (((), legacy_name), (("--oracle",), oracle_name)):
                    for action in (("--emit",), ("--check",),
                                   ("--record", str(findings), "--name", name)):
                        with self.subTest(flags=flags, action=action):
                            result = self.run_cli(*flags, *action)
                            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                            self.assertIn("评审文件名冲突", result.stderr)
                            self.assertIn(f"SEMANTICS:{legacy_name}", result.stderr)
                            self.assertIn(f"ORACLE:{oracle_name}", result.stderr)
                            self.assertEqual({path.name: path.read_bytes() for path in reviews.iterdir()},
                                             before)

    def test_malformed_other_generation_does_not_claim_a_review_file(self) -> None:
        reviews = self.spec_dir / "reviews"
        findings = self.root / "findings.md"
        for flags, malformed_kind in (((), "ORACLE"), (("--oracle",), "SEMANTICS")):
            with self.subTest(malformed_kind=malformed_kind):
                spec = (machine_block("SEMANTICS", "alpha.oracle",
                                      end="different" if malformed_kind == "SEMANTICS" else None)
                        + machine_block("ORACLE", "alpha",
                                        end="different" if malformed_kind == "ORACLE" else None))
                (self.spec_dir / "spec.md").write_text(spec, encoding="utf-8")
                result = self.run_cli(*flags, "--emit")
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                prompt = (reviews / "alpha.oracle.prompt.md").read_text(encoding="utf-8")
                hash_line = re.search(r"hash: [0-9a-f]{16}", prompt)[0]
                findings.write_text(f"{hash_line}\n已核对当前代的机器。\n", encoding="utf-8")
                self.assertEqual(self.run_cli(*flags, "--record", str(findings)).returncode, 0)
                self.assertEqual(self.run_cli(*flags, "--check").returncode, 0)

    def test_oracle_check_without_record_is_unverified(self) -> None:
        rc, out = self.run_review([str(self.spec_dir), "--check", "--oracle"])
        self.assertEqual(rc, 3, out)
        self.assertIn("[UNVERIFIED] ORACLE 评审门", out)

    def test_oracle_check_with_old_record_is_unverified(self) -> None:
        reviews = self.spec_dir / "reviews"
        reviews.mkdir()
        (reviews / "m.oracle.review.md").write_text(
            "hash: 0000000000000000\n---\n逐事件已核对。\n", encoding="utf-8")
        rc, out = self.run_review([str(self.spec_dir), "--check", "--oracle"])
        self.assertEqual(rc, 3, out)
        self.assertIn("留档哈希过期", out)

    def test_oracle_check_finds_blocking_after_missing_record(self) -> None:
        spec_text = (
            "<!-- ORACLE:first BEGIN -->\n" + F + "haskell\nmodule Oracle where\n" + F + "\n"
            + "<!-- ORACLE:first END -->\n" + fixture_spec()
        )
        (self.spec_dir / "spec.md").write_text(spec_text, encoding="utf-8")
        reviews = self.spec_dir / "reviews"
        reviews.mkdir()
        current_hash = review.machine_hash(spec_text, "m", "Oracle")
        (reviews / "m.oracle.review.md").write_text(
            f"hash: {current_hash}\n---\nBLOCKING: 失败分支缺失。\n", encoding="utf-8")
        rc, out = self.run_review([str(self.spec_dir), "--check", "--oracle"])
        self.assertEqual(rc, 1, out)
        self.assertIn("[UNVERIFIED] ORACLE 评审门", out)
        self.assertIn("未闭环阻断项", out)

    def test_oracle_emit_writes_oracle_named_material(self) -> None:
        rc, out = self.run_review([str(self.spec_dir), "--emit", "--oracle"])
        self.assertEqual(rc, 0, out)
        self.assertTrue((self.spec_dir / "reviews" / "m.oracle.prompt.md").is_file(), out)
        # 与旧代留档互不覆盖
        self.assertFalse((self.spec_dir / "reviews" / "m.prompt.md").exists(), out)


if __name__ == "__main__":
    unittest.main()
