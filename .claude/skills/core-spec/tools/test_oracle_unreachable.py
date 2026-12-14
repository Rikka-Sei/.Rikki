#!/usr/bin/env python3
"""验证预言机驱动拒绝不可达事件，并不把不可达格渲染为业务边。"""
from __future__ import annotations

import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import spec_barrier

TOOLS = pathlib.Path(__file__).resolve().parent
DRIVER = TOOLS / "driver" / "SpecDriver.hs"

SEMANTICS = r"""module Semantics
  ( Phase (..), Ev (..), Effect (..), MS (..), Edge (..), PropName (..), Detail (..)
  , states, terminalStates, events, initialState, transition, stepWith, edges
  , propertyResults, traceExempt, marks
  ) where

data Phase = Ready deriving (Eq, Ord, Show, Read, Enum, Bounded)
data Ev = EvAllowed | EvForbidden deriving (Eq, Ord, Show, Read, Enum, Bounded)
data Effect = Observed | Unreachable deriving (Eq, Ord, Show, Read)
data Detail = NoDetail deriving (Eq, Ord, Show, Read)
data MS = MS { msState :: Phase, msFlag :: Bool } deriving (Eq, Ord, Show)
data Edge = Edge { eFrom :: MS, eEvent :: Ev, eTo :: MS, eEffects :: [Effect] } deriving (Show)
data PropName = Closed deriving (Eq, Ord, Show, Read)
states :: [Phase]
states = [Ready]
terminalStates :: [Phase]
terminalStates = []
events :: [Ev]
events = [EvAllowed, EvForbidden]
initialState :: Phase
initialState = Ready
transition :: Phase -> Ev -> (Phase, [Effect])
transition Ready EvAllowed = (Ready, [Observed])
transition Ready EvForbidden = (Ready, [Unreachable])
stepWith :: (Phase -> Ev -> (Phase, [Effect])) -> MS -> Ev -> (MS, [Effect])
stepWith trans (MS state _) event = let (next, effects) = trans state event in (MS next False, effects)
edges :: [Edge]
edges = [ Edge (MS Ready False) event next effects | event <- events, let (next, effects) = stepWith transition (MS Ready False) event ]
propertyResults :: [(PropName, Int)]
propertyResults = [(Closed, 0)]
traceExempt :: Ev -> Phase -> Phase -> [Effect] -> [Effect] -> Bool
traceExempt _ _ _ _ _ = False
marks :: MS -> [Detail]
marks _ = []
"""

LABELS = r"""module Labels (stateLabels, eventLabels, notes, detailLabels) where
stateLabels :: [(String, String)]
stateLabels = [("Ready", "就绪")]
eventLabels :: [(String, String)]
eventLabels = [("EvAllowed", "允许"), ("EvForbidden", "禁止")]
notes :: [(String, String)]
notes = []
detailLabels :: [(String, String)]
detailLabels = []
"""


@unittest.skipIf(shutil.which("ghc") is None, "ghc not installed")
class OracleUnreachableTest(unittest.TestCase):
    def test_shared_barrier_compiles_the_spec_model_even_if_repo_has_same_module(self) -> None:
        with tempfile.TemporaryDirectory(prefix="corespec-module-resolution-") as tmp:
            root = pathlib.Path(tmp)
            spec = root / "sample"
            spec.mkdir()
            # If GHC shadows the extracted model, this module lacks the driver's exports.
            (root / "Semantics.hs").write_text("module Semantics where\nvalue = 99\n", encoding="utf-8")
            markdown = spec / "spec.md"
            markdown.write_text(
                "# Sample\n\n<!-- SEMANTICS:sample BEGIN -->\n```haskell\n" + SEMANTICS
                + "```\n<!-- SEMANTICS:sample END -->\n\n```LABEL:sample\n"
                "state Ready = 就绪\nevent EvAllowed = 允许\nevent EvForbidden = 禁止\n```\n"
                "<!-- RENDERED:sample BEGIN -->\n```mermaid\nstateDiagram-v2\n```\n"
                "<!-- RENDERED:sample END -->\n", encoding="utf-8")
            with mock.patch.object(spec_barrier, "REPO_ROOT", root), \
                 mock.patch.object(spec_barrier, "SCRATCH_ROOT", root / ".tmp"):
                self.assertEqual(spec_barrier.main([str(spec), "--update-rendered"]), 0)
            self.assertIn('state "就绪" as Ready', markdown.read_text(encoding="utf-8"))

    def test_unreachable_is_hidden_and_trace_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory(prefix="oracle-unreachable-") as tmp:
            root = pathlib.Path(tmp)
            (root / "Semantics.hs").write_text(SEMANTICS, encoding="utf-8")
            (root / "Labels.hs").write_text(LABELS, encoding="utf-8")
            exe = root / "driver.exe"
            compiled = subprocess.run(
                [
                    "ghc", "-Wall", "-Werror=incomplete-patterns",
                    "-i" + str(root), "-i" + str(DRIVER.parent),
                    "-outputdir", str(root / "build"), "-o", str(exe), str(DRIVER),
                ],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
            self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)

            utf8_trace = subprocess.run(
                [str(exe), "tracecheck"], env={**os.environ, "LC_ALL": "C"},
                input="TRACE 案例|EvAllowed|Ready|Ready|Observed\n".encode("utf-8"), capture_output=True,
            )
            self.assertEqual((utf8_trace.returncode, utf8_trace.stdout), (0, b""), utf8_trace.stderr)

            rendered = subprocess.run([str(exe), "render"], capture_output=True, text=True, encoding="utf-8")
            self.assertIn("允许", rendered.stdout)
            self.assertNotIn("禁止", rendered.stdout)

            trace = subprocess.run(
                [str(exe), "tracecheck"],
                input="TRACE x|EvForbidden|Ready|Ready|Unreachable\n",
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertIn("FAIL #1 id=x event=EvForbidden unreachable", trace.stdout)


if __name__ == "__main__":
    unittest.main()
