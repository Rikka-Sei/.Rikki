#!/usr/bin/env python3
"""core-spec 内嵌可执行语义屏障（共享工具，跟随 skill，禁止复制到 spec 或项目目录）。

spec.md 是唯一规格源：Haskell 代码块直接嵌在 spec 的对应章节里（SEMANTICS 标记），
本工具机械提取、编译、执行。渲染表由嵌入代码经本工具确定性生成——不经过 AI。

嵌入代码零字符串字面量（G7 硬约束）；全部格式化/解析/报告由本工具生成的临时驱动承担。

用法：
  python spec_barrier.py <spec-dir>                    # 验证（含渲染 diff）
  python spec_barrier.py <spec-dir> --update-rendered  # 只重新生成渲染视图
  python spec_barrier.py <spec-dir> --allow-legacy     # 仅 legacy 证据时兼容返回 0
  python spec_barrier.py <spec-dir> --oracle           # ORACLE 新代门（ORACLE:<machine> 围栏）
  python spec_barrier.py <spec-dir> --oracle --update-rendered

退出码：旧代 1 = 门失败；3 = 仅旧 v1 迹线证据或无迹线证据（unverified，不计入 strict 合规）。
0 仅用于视图更新成功，或显式 --allow-legacy 接受已通过的旧 v1 语料；无语料不能兼容为 0。
旧代多机器逐块校验后聚合：任一机器硬失败即返回该失败码，绝不被未验证状态掩盖。
新代（--oracle）按契约 §4.4：0 = 全部 strict pass；1 = 有 FAIL；2 = 用法错（驱动退 1）；
3 = 无 FAIL 但有 UNVERIFIED/WARN；FAIL 优先于未验证。

验证流程：
  1. 编译门：ghc -Wall -Werror=incomplete-patterns（格子闭合由编译器穷尽匹配承担）
  2. 性质门：求值嵌入代码的全局性质，全部违规列表为空
  3. 视图门：从嵌入代码渲染状态图，与 spec.md 内 RENDERED 区块比较
  4. 迹线门：traces/*.trace 语料喂给驱动迹线重放，FAIL 反例即失败

失败闭合：编译之后的每次求值都校验子进程退出码与输出（超时/无法启动/非零退出/空输出
一律判门失败，转非零退出码，不外泄异常）；语料缺失、为空或含非 TRACE 行同样直接拒绝，
不得据"没有 FAIL"外推为通过。旧 v1 迹线语料只报 legacy 能力（unverified），不作为符合声明。

前置：ghc 在 PATH。编译目录、构建产物和锁文件集中在 repo/.tmp/core-spec。
写入使用同目录临时文件 + os.replace 原子替换；读路径对并发替换冲突重试。
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata

from spec_markdown import Fence, MarkdownDocument, marked_fences, scan

SKILL_TOOLS = pathlib.Path(__file__).resolve().parent
REPO_ROOT = SKILL_TOOLS.parents[3]

# 全部中间产物（编译目录、构建产物、锁文件）只落 repo/.tmp/core-spec，
# 使临时文件集中在仓库工作区，避免污染仓库其余路径或系统临时目录。
SCRATCH_ROOT = REPO_ROOT / ".tmp" / "core-spec"

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# 固定驱动（skill 共享，含 IO/字符串，属工具侧）：模型侧保持纯声明。
DRIVER_PATH = SKILL_TOOLS / "driver" / "SpecDriver.hs"
# ORACLE 新代固定驱动（契约 §9）：模块名 Oracle，标签模块 Driver/Oracle/Labels.hs 由本工具生成。
ORACLE_DRIVER_PATH = SKILL_TOOLS / "driver" / "SpecOracle.hs"


def fail(msg: str) -> int:
    print(f"[FAIL] {msg}", file=sys.stderr)
    return 1


class GateError(Exception):
    """受控门失败：driver 非零退出/超时/空输出等，统一转 fail()，不外泄栈。"""


class OracleGateError(Exception):
    """ORACLE 新代门失败（编译/求值/语料/围栏）：统一转 fail()，不落半写。"""


# 默认 strict 下"仅旧 v1 迹线证据"的专用状态码：必须非 0（消费方 barriers.py 只看退出码，
# rc 0 会被记成 [PASS]），且必须与门失败 1 区分（未验证不是失败）。
# 只有显式兼容（CLI --allow-legacy / check_semantics(allow_legacy=True)）才降级为 0。
LEGACY_UNVERIFIED_RC = 3

# ORACLE 新代：缺视图锚点（RENDERED-ORACLE 未落地）或缺 ORACLE 评审留档时，本次结论
# 只能是"未验证"——必须非 0（否则会被消费方记成 [PASS]），且与门失败 1 区分。
ORACLE_UNVERIFIED_RC = 3


# ---------------------------------------------------------------------------
# 并发保护（多进程同时运行本工具时安全）
#   1. 生成图和评审产物的写入、清理持同一把跨进程互斥锁；
#   2. 读路径对并发替换引发的短暂共享冲突重试。
# 锁文件放 repo/.tmp/core-spec（按 spec 路径派生名字），不污染仓库其余路径。
# ---------------------------------------------------------------------------

@contextlib.contextmanager
def update_lock(spec_dir: pathlib.Path, timeout: float = 120.0):
    key = hashlib.sha1(str(spec_dir).encode("utf-8")).hexdigest()[:16]
    SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
    lock_path = SCRATCH_ROOT / f"barrier-{key}.lock"
    deadline = time.monotonic() + timeout
    fd = None
    while fd is None:
        try:
            fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            if time.monotonic() >= deadline:
                raise TimeoutError(f"等待更新锁超时：{lock_path}。确认持锁进程及相关写入已结束后清理残留锁")
            time.sleep(0.1)
    try:
        os.write(fd, str(os.getpid()).encode("ascii"))
        yield
    finally:
        os.close(fd)
        try:
            lock_path.unlink()
        except FileNotFoundError:
            pass
        except OSError as exc:
            print(f"[WARN] 更新锁释放失败：{lock_path}（{exc}）", file=sys.stderr)


def atomic_write_text(path: pathlib.Path, content: str) -> None:
    """原子写：同目录临时文件 + os.replace；并发读者只见旧完整版或新完整版。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp{os.getpid()}")
    try:
        tmp.write_text(content, encoding="utf-8", newline="\n")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def read_text_retry(path: pathlib.Path, attempts: int = 20, *, newline: str | None = None) -> str:
    """读文本；并发替换可能短暂触发共享冲突，重试即可。"""
    last: OSError | None = None
    for _ in range(attempts):
        try:
            with path.open(encoding="utf-8", newline=newline) as source:
                return source.read()
        except OSError as exc:      # PermissionError / 文件瞬时不可读
            last = exc
            time.sleep(0.05)
    raise last if last else OSError(f"无法读取：{path}")


class SpecInputs:
    """固定一次验收或渲染使用的输入，可将规格原文交给评审子进程。"""

    def __init__(self, snapshot: dict[str, str] | None = None) -> None:
        self._fixed = snapshot is not None
        self._contents = dict(snapshot or {})

    def read(self, path: pathlib.Path, *, newline: str | None = None) -> str:
        key = str(path.absolute())
        if key not in self._contents:
            if self._fixed:
                raise GateError(f"输入快照中缺少规格：{path}")
            self._contents[key] = read_text_retry(path, newline="")
        text = self._contents[key]
        return norm_eol(text) if newline is None else text

    def review_json(self) -> str:
        return json.dumps({path: text for path, text in self._contents.items()
                           if pathlib.Path(path).name == "spec.md"})

    def require_unchanged(self) -> None:
        for path, text in self._contents.items():
            if read_text_retry(pathlib.Path(path), newline="") != text:
                raise GateError(f"运行期间输入已改变，请重跑：{path}")


def _stream_text(data: str | bytes | None) -> str:
    """把 TimeoutExpired 携带的 stdout/stderr 统一成 UTF-8 文本（缺失时为空串）。"""
    if data is None:
        return ""
    if isinstance(data, bytes):
        return data.decode("utf-8", "replace")
    return data


def run(cmd: list[str], cwd: pathlib.Path, stdin_text: str | None = None,
        timeout: float = 600.0) -> subprocess.CompletedProcess:
    """跑一条命令。超时/无法启动都转成非零退出码，绝不外泄异常。"""
    print(f"[CMD] {' '.join(cmd)}" + (" < stdin" if stdin_text is not None else ""), flush=True)
    try:
        completed = subprocess.run(
            cmd, cwd=cwd, check=False, timeout=timeout,
            input=stdin_text,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            encoding="utf-8", errors="replace",
        )
    except subprocess.TimeoutExpired as exc:
        partial_out = _stream_text(exc.stdout)
        partial_err = _stream_text(exc.stderr)   # 超时前写下的诊断原文要留得住
        print(f"[FAIL] 命令超时（{timeout:g}s）：{' '.join(cmd)}", file=sys.stderr, flush=True)
        for chunk in (partial_out, partial_err):
            if chunk:
                sys.stdout.write(chunk)
                sys.stdout.flush()
        note = f"timeout after {timeout:g}s"
        return subprocess.CompletedProcess(
            cmd, 124, partial_out, f"{note}\n{partial_err}".rstrip() if partial_err else note)
    except OSError as exc:
        print(f"[FAIL] 命令无法启动：{' '.join(cmd)}：{exc}", file=sys.stderr, flush=True)
        return subprocess.CompletedProcess(cmd, 127, "", str(exc))
    if completed.stderr:                   # 成功也可能有 warning（如 ghc -Wall）：原文可见
        sys.stdout.write(completed.stderr)
        sys.stdout.flush()
    if completed.stdout and completed.returncode != 0:
        sys.stdout.write(completed.stdout)
        sys.stdout.flush()
    return completed


def norm_eol(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def prop_lines(text: str) -> list[str]:
    """提取性质检查的 ``PROP`` 结果行。"""
    return [ln for ln in text.splitlines() if ln.startswith("PROP ")]


def trace_corpus_problem(trace_text: str) -> str | None:
    """迹线语料形状检查：旧驱动对无法识别的行静默返回空输出，必须在此挡住。

    返回问题描述；None 表示语料形状可核（逐行交给驱动重放）。
    """
    rows = [ln for ln in norm_eol(trace_text).splitlines() if ln.strip()]
    if not rows:
        return "语料为空"
    stray = [ln for ln in rows if not ln.startswith("TRACE ")]
    if stray:
        return f"存在非 TRACE 行（{len(stray)} 行，如 {stray[0].strip()[:60]!r}）"
    return None


def _named_fence(spec_text: str, kind: str, name: str) -> str | None:
    label = f"{kind}:{name}"
    matches = [fence for fence in scan(spec_text).fences if fence.language == label]
    if len(matches) > 1:
        lines = "、".join(str(fence.line) for fence in matches)
        raise ValueError(f"{label} 围栏重复（第 {lines} 行）")
    if not matches:
        return None
    fence = matches[0]
    if not fence.closed:
        raise ValueError(f"{label} 围栏未闭合（第 {fence.line} 行）")
    return fence.body(spec_text)


_LABEL_KEYS = ("state", "event", "detail", "note")


def _extract_labels(spec_text: str, kind: str, name: str) -> dict[str, list[tuple[str, str]]]:
    body = _named_fence(spec_text, kind, name)
    out: dict[str, list[tuple[str, str]]] = {key: [] for key in _LABEL_KEYS}
    if body is None:
        return out
    seen: set[tuple[str, str]] = set()
    for lineno, line in enumerate(body.splitlines(), start=1):
        if not line.strip():
            continue
        key, separator, value = line.partition("=")
        parts = key.split()
        if not separator or len(parts) != 2 or parts[0] not in out:
            if kind == "LABEL":
                continue  # 存量旧代标签可含自由文本说明。
            raise ValueError(f"{kind}:{name} 第 {lineno} 行须形如 '类别 名字 = 说明'：{line.strip()!r}")
        category, token = parts
        value = value.strip()
        if not value or (category, token) in seen:
            problem = "说明为空" if not value else "标签重复"
            raise ValueError(f"{kind}:{name} 第 {lineno} 行 {category} {token} {problem}")
        seen.add((category, token))
        out[category].append((token, value))
    return out


def extract_labels(spec_text: str, name: str) -> dict:
    return _extract_labels(spec_text, "LABEL", name)


def write_labels_module(tmp_path: pathlib.Path, labels: dict) -> None:
    """生成 Labels.hs（工具侧数据模块；驱动 import）。无标签时生成空列表。"""
    def pairs(key):
        out = []
        for k, v in labels.get(key, []):
            out.append('("%s","%s")' % (_hs_escape(k), _hs_escape(v)))
        return ", ".join(out)
    code = (
        "module Labels (stateLabels, eventLabels, notes, detailLabels) where\n\n"
        "stateLabels :: [(String, String)]\n"
        "stateLabels = [" + pairs("state") + "]\n\n"
        "eventLabels :: [(String, String)]\n"
        "eventLabels = [" + pairs("event") + "]\n\n"
        "notes :: [(String, String)]\n"
        "notes = [" + pairs("note") + "]\n\n"
        "detailLabels :: [(String, String)]\n"
        "detailLabels = [" + pairs("detail") + "]\n"
    )
    (tmp_path / "Labels.hs").write_text(code, encoding="utf-8", newline="\n")


_UNSAFE_FILENAME_CHAR = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
_WINDOWS_DEVICE_STEM = re.compile(r"(?:con|prn|aux|nul|conin\$|conout\$|(?:com|lpt)[0-9¹²³])")


def _file_name_key(name: str) -> str:
    """比较生成文件名时兼容大小写不敏感和 Unicode 规范化的文件系统。"""
    return unicodedata.normalize("NFC", name).casefold()


def _valid_file_component(name: str) -> bool:
    stem = name.partition(".")[0].rstrip()
    return (bool(name) and not name.endswith((".", " "))
            and _UNSAFE_FILENAME_CHAR.search(name) is None
            and _WINDOWS_DEVICE_STEM.fullmatch(stem.casefold()) is None)


def _extract_machines(spec_text: str, kind: str) -> list[tuple[str, str]]:
    document = scan(spec_text)
    blocks = marked_fences(document, kind, "haskell")
    seen: set[str] = set()
    for name in blocks:
        if not _valid_file_component(name):
            raise ValueError(f"{kind} 机器名必须是安全的单个文件名：{name!r}")
        key = _file_name_key(name)
        if key in seen:
            raise ValueError(f"重复的 {kind} 机器文件名：{name}")
        seen.add(key)
    return [(name, fence.body(spec_text)) for name, fence in blocks.items()]


def extract_semantics(spec_text: str) -> list[tuple[str, str]]:
    return _extract_machines(spec_text, "SEMANTICS")


def extract_oracles(spec_text: str) -> list[tuple[str, str]]:
    return _extract_machines(spec_text, "ORACLE")


def extract_oracle_labels(spec_text: str, name: str) -> dict:
    return _extract_labels(spec_text, "ORACLE-LABEL", name)


def extract_errmap(spec_text: str, name: str) -> list[tuple[str, str]]:
    """提取 ```ORACLE-ERRMAP:<name>：逐行 ``raw <原始身份> = <Err 构造子>``。

    同一 raw 冲突（映射到不同 Err）即 ``ValueError``；同 raw 同值去重。结构非法即报错。
    """
    out: list[tuple[str, str]] = []
    seen: dict[str, str] = {}
    body = _named_fence(spec_text, "ORACLE-ERRMAP", name)
    if body is None:
        return out
    for lineno, raw_line in enumerate(body.splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue
        if not line.startswith("raw ") or " = " not in line:
            raise ValueError(
                f"ORACLE-ERRMAP:{name} 第 {lineno} 行须形如 'raw <身份> = <Err>'：{line!r}")
        raw, _, err = line[len("raw "):].partition(" = ")
        raw, err = raw.strip(), err.strip()
        if not raw or not err:
            raise ValueError(f"ORACLE-ERRMAP:{name} 第 {lineno} 行 raw/Err 为空：{line!r}")
        if raw in seen:
            if seen[raw] != err:
                raise ValueError(
                    f"ORACLE-ERRMAP:{name} 冲突：{raw} 已映射 {seen[raw]}，又映射 {err}")
            continue
        seen[raw] = err
        out.append((raw, err))
    return out


def _hs_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def write_oracle_labels_module(tmp_path: pathlib.Path, labels: dict,
                               errmap: list[tuple[str, str]]) -> None:
    """生成 ``Driver/Oracle/Labels.hs``（工具侧数据模块；固定驱动 import）。

    与旧代 ``Labels.hs`` 互不覆盖：模块名 ``Driver.Oracle.Labels``，五个 ``[(String,String)]``
    表（stateLabels/eventLabels/notes/detailLabels/rawErrors）。
    """
    def block(field: str, entries: list[tuple[str, str]]) -> str:
        cells = ", ".join('("%s","%s")' % (_hs_escape(k), _hs_escape(v)) for k, v in entries)
        return "%s :: [(String, String)]\n%s = [%s]\n" % (field, field, cells)

    code = (
        "module Driver.Oracle.Labels\n"
        "  ( stateLabels, eventLabels, notes, detailLabels, rawErrors ) where\n\n"
        + block("stateLabels", labels.get("state", [])) + "\n"
        + block("eventLabels", labels.get("event", [])) + "\n"
        + block("notes", labels.get("note", [])) + "\n"
        + block("detailLabels", labels.get("detail", [])) + "\n"
        + block("rawErrors", errmap)
    )
    target = tmp_path / "Driver" / "Oracle"
    target.mkdir(parents=True, exist_ok=True)
    (target / "Labels.hs").write_text(code, encoding="utf-8", newline="\n")


class CorespecImportError(Exception):
    """corespec import 无法解析。这是驱动语法，不是 Haskell 错误。"""


# 行首的 corespec import 不是合法 Haskell。驱动在交给 ghc 之前改写。
# 形式：corespec import <docs/specs 下的目录名> <SEMANTICS 名> as <模块别名>
_CORESPEC_IMPORT_RE = re.compile(
    r"^[ \t]*corespec import[ \t]+(\S+)[ \t]+(\S+)[ \t]+as[ \t]+([A-Z][A-Za-z0-9_]*)[ \t]*$",
    re.MULTILINE,
)


def spec_md_path(spec_name: str) -> pathlib.Path:
    """spec 目录名对应 docs/specs/<name>/spec.md。目录名可含 @。"""
    if not spec_name or spec_name in (".", "..") or "/" in spec_name or "\\" in spec_name:
        raise CorespecImportError(f"非法 spec 名：{spec_name!r}")
    return REPO_ROOT / "docs" / "specs" / spec_name / "spec.md"


def load_semantics_block(spec_name: str, sem_name: str, *, inputs: SpecInputs | None = None) -> str:
    path = spec_md_path(spec_name)
    if inputs is None and not path.is_file():
        raise CorespecImportError(f"找不到 spec：{path}")
    try:
        text = inputs.read(path) if inputs is not None else read_text_retry(path)
        blocks = dict(extract_semantics(text))
    except ValueError as exc:
        raise CorespecImportError(f"{spec_name} 的 SEMANTICS 围栏非法：{exc}") from exc
    if sem_name not in blocks:
        raise CorespecImportError(
            f"{spec_name} 没有 SEMANTICS:{sem_name}（已有：{', '.join(blocks) or '无'}）"
        )
    return blocks[sem_name]


def load_oracle_block(spec_name: str, machine: str, *, inputs: SpecInputs | None = None) -> str:
    """新代：取对方 spec 的 ``ORACLE:<machine>`` 块（``module Oracle``）。"""
    path = spec_md_path(spec_name)
    if inputs is None and not path.is_file():
        raise CorespecImportError(f"找不到 spec：{path}")
    try:
        text = inputs.read(path) if inputs is not None else read_text_retry(path)
        blocks = dict(extract_oracles(text))
    except ValueError as exc:
        raise CorespecImportError(f"{spec_name} 的 ORACLE 围栏非法：{exc}") from exc
    if machine not in blocks:
        raise CorespecImportError(
            f"{spec_name} 没有 ORACLE:{machine}（已有：{', '.join(blocks) or '无'}）"
        )
    return blocks[machine]


def rewrite_as_module(code: str, module_name: str, expected: str = "Semantics") -> str:
    """把嵌入块的 ``module <expected>`` 改成导入别名。缺声明则失败。"""
    pattern = re.compile(r"^module\s+" + re.escape(expected) + r"\b", re.MULTILINE)
    if not pattern.search(code):
        raise CorespecImportError(f"被导入块没有 module {expected}，不能改名为 {module_name}")
    return pattern.sub(f"module {module_name}", code, count=1)


def resolve_corespec_imports(code: str, stack: tuple[str, ...] = (),
                             *, module_name: str = "Semantics", inputs: SpecInputs | None = None
                             ) -> tuple[str, list[tuple[str, str]]]:
    """把 corespec import 行改写成 import qualified，并返回要一并编译的 (别名, 源码)。

    stack 元素是 ``spec/machine``，用于拒绝环。被导入块里的 corespec import 递归展开。
    ``module_name="Semantics"``（缺省、旧代）取 SEMANTICS 块并按 ``module Semantics`` 改名；
    ``module_name="Oracle"``（新代）取对方 ``ORACLE`` 块并按 ``module Oracle`` 改名。
    """
    modules: list[tuple[str, str]] = []
    seen_alias: dict[str, tuple[str, str]] = {}
    loader = load_oracle_block if module_name == "Oracle" else load_semantics_block
    fixed_modules = {"main", module_name.casefold()}
    if module_name == "Oracle":
        fixed_modules.add(ORACLE_DRIVER_PATH.stem.casefold())
    else:
        fixed_modules.update((DRIVER_PATH.stem.casefold(), "labels"))

    def walk(raw: str, walk_stack: tuple[str, ...]) -> str:
        def replace(match: re.Match) -> str:
            spec_name, sem_name, alias = match.group(1), match.group(2), match.group(3)
            key = f"{spec_name}/{sem_name}"
            file_key = _file_name_key(alias)
            if file_key in fixed_modules or not _valid_file_component(alias):
                raise CorespecImportError(f"导入别名 {alias} 与固定模块或保留文件名冲突")
            if key in walk_stack:
                cycle = " -> ".join((*walk_stack, key))
                raise CorespecImportError(f"corespec import 成环：{cycle}")
            previous = seen_alias.get(file_key)
            if previous is not None and previous != (alias, key):
                raise CorespecImportError(
                    f"别名 {alias}（{key}）的文件名与 {previous[0]}（{previous[1]}）冲突"
                )
            seen_alias[file_key] = (alias, key)
            imported = loader(spec_name, sem_name, inputs=inputs)
            rewritten = rewrite_as_module(imported, alias, module_name)
            rewritten = walk(rewritten, walk_stack + (key,))
            modules.append((alias, rewritten))
            return f"import qualified {alias}"

        return _CORESPEC_IMPORT_RE.sub(replace, raw)

    root = walk(code, stack)
    return root, modules




def _semantics_compile(spec_dir: pathlib.Path, name: str, code: str, tmp_path: pathlib.Path,
                       inputs: SpecInputs):
    try:
        root_code, imported = resolve_corespec_imports(
            code, stack=(f"{spec_dir.name}/{name}",), inputs=inputs)
    except CorespecImportError as exc:
        raise GateError(f"corespec import：{exc}") from exc
    (tmp_path / "Semantics.hs").write_text(norm_eol(root_code), encoding="utf-8", newline="\n")
    for alias, imported_code in imported:
        (tmp_path / f"{alias}.hs").write_text(norm_eol(imported_code), encoding="utf-8", newline="\n")
    if imported:
        print(f"[IMPORT] {name} 展开 {', '.join(alias for alias, _ in imported)}", flush=True)
    try:
        labels = extract_labels(inputs.read(spec_dir / "spec.md"), name)
    except ValueError as exc:
        raise GateError(f"标签围栏非法：{exc}") from exc
    write_labels_module(tmp_path, labels)

    print(f"[BARRIER] 编译门 {name}", flush=True)
    exe = tmp_path / "spec-driver.exe"
    r = run([
        "ghc", "-Wall", "-Werror=incomplete-patterns",
        "-i", "-i" + str(tmp_path), "-i" + str(DRIVER_PATH.parent),
        "-outputdir", str(tmp_path / "build"), "-o", str(exe), str(DRIVER_PATH),
    ], cwd=REPO_ROOT)
    if r.returncode != 0:
        raise GateError(f"编译门失败：{name}（含穷尽匹配检查）")

    def eval_sem(mode: str, stdin_text: str | None = None, allow_empty: bool = False) -> str:
        completed = run([str(exe), mode], cwd=REPO_ROOT, stdin_text=stdin_text)
        out = completed.stdout or ""
        if completed.returncode != 0:
            raise GateError(f"{mode} 进程退出码 {completed.returncode}（stdout {len(out)} 字节）")
        if not out.strip() and not allow_empty:
            raise GateError(f"{mode} 无输出")
        return out

    return eval_sem


def check_semantics(spec_dir: pathlib.Path, name: str, code: str, update_rendered: bool,
                    allow_legacy: bool = False, *, inputs: SpecInputs | None = None) -> int:
    """校验一台 SEMANTICS 机器，或者通过同一写入流程更新单台生成图。"""
    inputs = inputs or SpecInputs()
    if update_rendered:
        return update_views(spec_dir, [(name, code)], inputs, oracle=False)
    traces_dir = spec_dir / "traces"
    SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="sem-", dir=SCRATCH_ROOT) as tmp:
        try:
            eval_sem = _semantics_compile(spec_dir, name, code, pathlib.Path(tmp), inputs)
        except GateError as exc:
            return fail(str(exc))
        try:
            properties = eval_sem("properties")
        except GateError as exc:
            return fail(f"性质门失败：{name} properties 不可用（{exc}）")

        # 门 2：性质门
        print(f"[BARRIER] 性质门 {name}", flush=True)
        props = prop_lines(properties)
        if not props:
            return fail(f"性质门失败：{name} 无 PROP 行")
        prop_failures = [ln for ln in props if "|FAIL|" in ln]
        if prop_failures:
            for ln in prop_failures:
                print(f"  反例: {ln}", flush=True)
            return fail(f"性质门失败：{name} 存在 FAIL 性质")
        print(f"[PASS] 性质门（{len(props)} 条性质全 PASS）", flush=True)

        # 门 3：视图门
        print(f"[BARRIER] 视图门 {name}", flush=True)
        try:
            rendered = eval_sem("render")
        except GateError as exc:
            return fail(f"视图门失败：{name} render 不可用（{exc}）")
        vr = check_rendered_fence(spec_dir / "spec.md", name, rendered, inputs=inputs)
        if vr not in (0, LEGACY_UNVERIFIED_RC):
            return vr

        # 门 4：迹线门（旧 v1 语料：可核，但只证明 legacy 能力）
        machine_traces_dir = traces_dir / name
        traces = sorted(machine_traces_dir.glob("*.trace")) if machine_traces_dir.is_dir() else (sorted(traces_dir.glob("*.trace")) if traces_dir.is_dir() else [])
        if not traces:
            print(f"[WARN] 迹线门跳过：{machine_traces_dir} 无语料", flush=True)
        for trace in traces:
            print(f"[BARRIER] 迹线门 {name} trace {trace.name}", flush=True)
            trace_text = inputs.read(trace)
            problem = trace_corpus_problem(trace_text)
            if problem:
                return fail(f"迹线门失败：{trace.name} 语料不可核（{problem}）")
            try:
                # 合法迹线零违规时驱动输出为空，这是唯一允许空输出的模式。
                out = eval_sem("tracecheck", norm_eol(trace_text), allow_empty=True)
            except GateError as exc:
                return fail(f"迹线门失败：{trace.name}（{exc}）")
            lines = [ln for ln in out.splitlines() if ln.startswith(("FAIL ", "WARN "))]
            for ln in lines:
                print(f"  {ln}", flush=True)
            if any(ln.startswith("FAIL ") for ln in lines):
                return fail(f"迹线门失败：{trace.name} 与嵌入语义不一致")
            print(f"[PASS] 迹线门 {trace.name}", flush=True)

    # SEMANTICS 只验证旧 v1 语料；无语料和 legacy 都不能声明 strict 通过。
    if not traces:
        print(
            f"[UNVERIFIED] 嵌入语义 {name}：没有可核验的迹线语料"
            f"（退出码 {LEGACY_UNVERIFIED_RC}；--allow-legacy 不适用于无语料）",
            flush=True,
        )
        return LEGACY_UNVERIFIED_RC
    if vr == LEGACY_UNVERIFIED_RC:
        return LEGACY_UNVERIFIED_RC
    if allow_legacy:
        print(
            f"[LEGACY] 嵌入语义 {name}：仅旧 v1 迹线语料核验通过"
            f"（unverified；allow_legacy 兼容返回 0，不计入 strict 合规）",
            flush=True,
        )
        return 0
    print(
        f"[LEGACY] 嵌入语义 {name}：仅旧 v1 迹线语料核验通过"
        f"（unverified，不计入 strict 合规；退出码 {LEGACY_UNVERIFIED_RC}，--allow-legacy 可兼容返回 0）",
        flush=True,
    )
    return LEGACY_UNVERIFIED_RC


def _rendered_fences(spec_md: pathlib.Path, kind: str, *, inputs: SpecInputs | None = None
                     ) -> tuple[MarkdownDocument, dict[str, Fence]]:
    text = inputs.read(spec_md, newline="") if inputs is not None else read_text_retry(spec_md, newline="")
    document = scan(text)
    return document, marked_fences(document, kind, "mermaid")


def _check_rendered_fence(spec_md: pathlib.Path, name: str, rendered: str, *, oracle: bool,
                          inputs: SpecInputs | None = None) -> int:
    kind = "RENDERED-ORACLE" if oracle else "RENDERED"
    if not spec_md.is_file():
        return fail(f"spec.md 不存在：{spec_md}")
    try:
        document, fences = _rendered_fences(spec_md, kind, inputs=inputs)
    except ValueError as exc:
        return fail(f"视图围栏非法：{exc}")
    fence = fences.get(name)
    if fence is None:
        print(f"[UNVERIFIED] 视图门：{spec_md.name} 无 {kind}:{name} 锚点区块", flush=True)
        return ORACLE_UNVERIFIED_RC if oracle else LEGACY_UNVERIFIED_RC
    if norm_eol(fence.body(document.text)).strip() != norm_eol(rendered).strip():
        flag = "--oracle " if oracle else ""
        return fail(f"视图漂移：spec.md 的 {kind}:{name} 区块与驱动 render 输出不一致；"
                    f"运行 {flag}--update-rendered 重新渲染")
    print(f"[PASS] 视图门（{kind} 围栏一致）", flush=True)
    return 0


def check_rendered_fence(spec_md: pathlib.Path, name: str, rendered: str, *,
                         inputs: SpecInputs | None = None) -> int:
    """校验旧代生成图与驱动输出。"""
    return _check_rendered_fence(spec_md, name, rendered, oracle=False, inputs=inputs)


def check_oracle_rendered_fence(spec_md: pathlib.Path, name: str, rendered: str, *,
                                inputs: SpecInputs | None = None) -> int:
    """校验 ORACLE 生成图。缺少视图锚点须记为未验证。"""
    return _check_rendered_fence(spec_md, name, rendered, oracle=True, inputs=inputs)


def _update_rendered_fences(spec_md: pathlib.Path, kind: str,
                            prepared: list[tuple[str, str]], *, inputs: SpecInputs | None = None) -> None:
    document, fences = _rendered_fences(spec_md, kind, inputs=inputs)
    updates = {}
    for name, rendered in prepared:
        fence = fences.get(name)
        if fence is None:
            raise ValueError(f"spec.md 无 {kind}:{name} 锚点区块")
        indent = " " * fence.indent
        opener = document.text[fence.start:fence.body_start]
        line_end = re.search(r"(?:\r\n|\r|\n)$", opener)[0]
        lines = norm_eol(rendered).rstrip("\n").split("\n")
        content = line_end.join(indent + line if line else "" for line in lines)
        updates[name] = (fence, content + line_end)
    if updates:
        text = document.text
        for fence, body in sorted(updates.values(), key=lambda update: update[0].start, reverse=True):
            text = text[:fence.body_start] + body + text[fence.body_end:]
        atomic_write_text(spec_md, text)
        for name in updates:
            print(f"[UPDATE] 视图已更新：{kind}::{name}", flush=True)


def update_rendered_fence(spec_md: pathlib.Path, name: str, rendered: str) -> int:
    """把驱动输出写入旧代生成图，保留原围栏标记和外围文档。"""
    if not spec_md.is_file():
        return fail(f"spec.md 不存在：{spec_md}")
    try:
        _update_rendered_fences(spec_md, "RENDERED", [(name, rendered)])
    except ValueError as exc:
        return fail(f"视图围栏非法：{exc}")
    return 0


def update_oracle_rendered_fences(spec_md: pathlib.Path,
                                  prepared: list[tuple[str, str]]) -> None:
    """所有机器渲染成功后，一次写入本 spec 的 ORACLE 视图。"""
    _update_rendered_fences(spec_md, "RENDERED-ORACLE", prepared)


# ORACLE 门：驱动退出码约定（契约 §4.4）与屏障映射。
#   驱动 0=全 PASS、1=用法错、2=有 FAIL、3=有 UNVERIFIED/WARN
#   屏障 0=全部 strict pass、1=有 FAIL、2=用法错、3=无 FAIL 但有 UNVERIFIED/WARN
DRIVER_OK, DRIVER_USAGE, DRIVER_UNVERIFIED = 0, 1, 3
ORACLE_USAGE_RC = 2

# 驱动输出行分类：只有"真" FAIL 与"真" WARN/UNVERIFIED 参与判定。
# ``WITNESS DEFERRED``、graph 自身 ``STRICT no``、partial coverage/BOUND/COVERAGE 之类
# 报告行都是**中性**标记，不得据此判非绿（契约 §4.4）。
_ORACLE_FAIL_PREFIX = "FAIL "
_WITNESS_DEFERRED_RE = re.compile(r"WITNESS DEFERRED ([0-9]+)")


def _oracle_line_class(text: str) -> tuple[bool, bool]:
    """返回 (有 FAIL 行, 有真 WARN/UNVERIFIED 行)；中性标记不计入。"""
    fail = unverified = False
    for raw in norm_eol(text).splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith(_ORACLE_FAIL_PREFIX):
            fail = True
        elif line.startswith(("WARN ", "UNVERIFIED ")):
            unverified = True
    return fail, unverified


def _oracle_map_rc(rc: int, out: str, *, allow_witness_deferral: bool = False,
                   classify_lines: bool = True) -> int:
    """驱动 (退出码, stdout) → 屏障判定码（0/1/2/3）。

    进程失败优先于部分输出的 WARN。图门退 3 且明确只延后见证时，交给迹线门判定。
    视图正文只按退出码判定。
    """
    fail, unverified = _oracle_line_class(out) if classify_lines else (False, False)
    if fail or rc not in (DRIVER_OK, DRIVER_USAGE, DRIVER_UNVERIFIED):
        return 1
    if rc == DRIVER_USAGE:
        return ORACLE_USAGE_RC
    if unverified:
        return ORACLE_UNVERIFIED_RC
    if rc == DRIVER_UNVERIFIED:
        if allow_witness_deferral and (oracle_witness_count(out) or 0) > 0:
            strict_lines = [line.strip() for line in out.splitlines() if line.strip().startswith("STRICT ")]
            if strict_lines == ["STRICT no"]:
                return 0
        return ORACLE_UNVERIFIED_RC
    return 0


def _oracle_run_rc(r, *, mode: str, require_output: bool = True,
                   allow_witness_deferral: bool = False,
                   classify_lines: bool = True) -> int:
    """一次驱动求值的屏障判定码。退出 0 但空输出仍按失败闭合（1）。

    非零退出**不**当异常：保留原始 stdout/退出码后分类（契约 §4.4 的退出码映射）。
    """
    out = r.stdout or ""
    if r.returncode == DRIVER_OK and require_output and not out.strip():
        print(f"[FAIL] ORACLE {mode} 退出 0 但无输出（失败闭合）", file=sys.stderr, flush=True)
        return 1
    mapped = _oracle_map_rc(r.returncode, out, allow_witness_deferral=allow_witness_deferral,
                            classify_lines=classify_lines)
    if mapped == 0 and r.returncode == DRIVER_OK and mode in ("graph", "tracecheck"):
        strict_lines = [line.strip() for line in out.splitlines() if line.strip().startswith("STRICT ")]
        if strict_lines != ["STRICT yes"]:
            return fail(f"ORACLE {mode} 退出 0，但没有唯一的 STRICT yes")
        if mode == "graph" and oracle_witness_count(out) != 0:
            print("[UNVERIFIED] ORACLE 图驱动退出 0，但缺少唯一的 WITNESS DEFERRED 0", flush=True)
            return ORACLE_UNVERIFIED_RC
        if mode == "tracecheck" and not any(
            re.fullmatch(r"TRACE \S+ records=[1-9][0-9]*", line.strip()) for line in out.splitlines()
        ):
            return fail("ORACLE tracecheck 退出 0，但未报告已重放的语料记录")
    if mapped == ORACLE_USAGE_RC:
        print(f"[USAGE] ORACLE {mode} 用法错：驱动退出码 {r.returncode}（屏障退 {ORACLE_USAGE_RC}）",
              file=sys.stderr, flush=True)
    return mapped


def oracle_witness_count(graph_text: str) -> int | None:
    """从 ``graph`` 输出解析 ``requiredWitnesses`` 声明条数（**唯一**来源，不查源文本）。

    契约 §4.4：``graph`` **必须无条件**输出 ``WITNESS DEFERRED <n>``（``n`` 可为 0）。

    读不出该行返回 ``None``：调用方按 fail-closed 视作 ``n > 0``（不得当作 0 而误判通过）。
    """
    markers = [
        match for line in graph_text.splitlines()
        if (match := _WITNESS_DEFERRED_RE.fullmatch(line.strip()))
    ]
    if len(markers) != 1:
        return None
    try:
        return int(markers[0].group(1))
    except ValueError:
        return None


def _oracle_compile(spec_dir: pathlib.Path, name: str, code: str, tmp_path: pathlib.Path,
                    inputs: SpecInputs):
    """编译一台 ORACLE 机器，返回 ``run_mode(mode_args, stdin=None) -> CompletedProcess``。

    在 tmp_path 内落地 ``Oracle.hs``、递归展开的别名模块与生成的
    ``Driver/Oracle/Labels.hs``；编译失败抛 ``OracleGateError``。求值**不抛**——
    原始退出码/stdout 原样返回，由调用方按契约 §4.4 映射。
    """
    try:
        root_code, imported = resolve_corespec_imports(
            code, stack=(f"{spec_dir.name}/{name}",), module_name="Oracle", inputs=inputs)
    except CorespecImportError as exc:
        raise OracleGateError(f"corespec import：{exc}") from exc
    spec_md = spec_dir / "spec.md"
    try:
        text = inputs.read(spec_md)
        labels = extract_oracle_labels(text, name)
        errmap = extract_errmap(text, name)
    except ValueError as exc:
        raise OracleGateError(f"标签/映射围栏非法：{exc}") from exc

    (tmp_path / "Oracle.hs").write_text(norm_eol(root_code), encoding="utf-8", newline="\n")
    for alias, imported_code in imported:
        (tmp_path / f"{alias}.hs").write_text(norm_eol(imported_code), encoding="utf-8",
                                              newline="\n")
    write_oracle_labels_module(tmp_path, labels, errmap)
    if imported:
        print(f"[IMPORT] {name} 展开 {', '.join(alias for alias, _ in imported)}", flush=True)

    build_dir = tmp_path / "build"
    exe = tmp_path / "spec-oracle.exe"
    print(f"[BARRIER] ORACLE 编译门 {name}", flush=True)
    r = run([
        "ghc", "-Wall", "-Werror=incomplete-patterns",
        "-i", "-i" + str(tmp_path),
        "-i" + str(ORACLE_DRIVER_PATH.parent),
        "-outputdir", str(build_dir),
        "-o", str(exe), str(ORACLE_DRIVER_PATH),
    ], cwd=REPO_ROOT)
    if r.returncode != 0:
        raise OracleGateError(f"ORACLE 编译门失败：{name}")

    def run_mode(mode_args: list[str], stdin_text: str | None = None) -> subprocess.CompletedProcess:
        """跑一次 SpecOracle；超时/无法启动由 run() 转成非零码，此处不抛异常。"""
        return run([str(exe), *mode_args], cwd=REPO_ROOT, stdin_text=stdin_text)

    return run_mode


def check_oracle(spec_dir: pathlib.Path, name: str, code: str, *, inputs: SpecInputs | None = None) -> int:
    """ORACLE 检查门（一台机器）：编译、视图、图（含不变式）和迹线。

    返回屏障判定码：0=该机器 strict pass；1=有 FAIL；2=用法错；3=有 UNVERIFIED/WARN。
    FAIL 优先于未验证；迹线只喂 ``traces/<name>.oracle``（本机器语料），不得混装其它机器。
    """
    inputs = inputs or SpecInputs()
    trace_path = spec_dir / "traces" / f"{name}.oracle"
    machine_unverified = False
    SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="oracle-", dir=SCRATCH_ROOT) as tmp:
        try:
            run_mode = _oracle_compile(spec_dir, name, code, pathlib.Path(tmp), inputs)
        except OracleGateError as exc:
            return fail(str(exc))

        # 视图门（标签完整性由 render 承担；仅视图，非判定证据）
        print(f"[BARRIER] ORACLE 视图门 {name}", flush=True)
        render_run = run_mode(["render"])
        render_rc = _oracle_run_rc(render_run, mode="render", classify_lines=False)
        if render_rc == 1:
            return fail(f"ORACLE 视图门失败：{name}（驱动退出码 {render_run.returncode}）")
        if render_rc == ORACLE_USAGE_RC:
            return ORACLE_USAGE_RC
        if render_rc == ORACLE_UNVERIFIED_RC:
            machine_unverified = True
        else:
            vr = check_oracle_rendered_fence(spec_dir / "spec.md", name, render_run.stdout or "", inputs=inputs)
            if vr not in (0, ORACLE_UNVERIFIED_RC):
                return vr
            if vr == ORACLE_UNVERIFIED_RC:
                machine_unverified = True

        # 图门（samples×step 前缀 BFS，检查不变式）
        #   ``WITNESS DEFERRED`` / 自身 ``STRICT no`` / partial coverage 是中性标记：
        #   只有真 FAIL 或真 WARN/UNVERIFIED 才影响判定（契约 §4.4）。
        print(f"[BARRIER] ORACLE 图门 {name}", flush=True)
        graph_run = run_mode(["graph"])
        graph_rc = _oracle_run_rc(graph_run, mode="graph", allow_witness_deferral=True)
        graph_out = graph_run.stdout or ""
        if graph_rc == 1:
            for ln in graph_out.splitlines():
                if ln.strip().startswith(_ORACLE_FAIL_PREFIX):
                    print(f"  反例: {ln}", flush=True)
            return fail(f"ORACLE 图门失败：{name}（驱动退出码 {graph_run.returncode}）")
        if graph_rc == ORACLE_USAGE_RC:
            return ORACLE_USAGE_RC
        if graph_rc == ORACLE_UNVERIFIED_RC:
            for ln in graph_out.splitlines():
                print(f"  {ln}", flush=True)
            machine_unverified = True
        else:
            print("[PASS] ORACLE 图门（无 FAIL；DEFERRED/覆盖报告中性）", flush=True)

        # 迹线门（只喂本机器语料）
        print(f"[BARRIER] ORACLE 迹线门 {name}", flush=True)
        if not trace_path.is_file():
            # 声明条数唯一来源是 graph 的 `WITNESS DEFERRED <n>`（无条件输出，n 可为 0）。
            declared = oracle_witness_count(graph_out)
            if declared == 0:
                # 契约：n==0 且无语料时**跳过节**（不红），但该机器**不计 strict pass**——
                # 零证据不得算绿，故整体仍非绿（退 3）。仍然不调用驱动。
                print(f"[UNVERIFIED] ORACLE 迹线门 {name}：graph 声明 requiredWitnesses=0 且无"
                      f" traces/{name}.oracle 语料——跳过节（不调用驱动），"
                      f"但零证据不计 strict pass", flush=True)
                machine_unverified = True
            else:
                shown = "读不出（fail-closed 视作 >0）" if declared is None else str(declared)
                print(f"[UNVERIFIED] ORACLE 迹线门 {name}：无 traces/{name}.oracle 语料"
                      f"（requiredWitnesses={shown}）——不调用驱动，本次非 strict", flush=True)
                machine_unverified = True
        else:
            # 空文件（零记录）**不拦**：原样交驱动按 §5 ``empty`` 判 FAIL。
            try:
                trace_text = inputs.read(trace_path)
            except UnicodeDecodeError as exc:
                return fail(f"trace-encoding：{trace_path} 不是有效的 UTF-8（字节偏移 {exc.start}）")
            except OSError as exc:
                return fail(f"无法读取 ORACLE 迹线 {trace_path}：{exc}")
            trace_run = run_mode(["tracecheck", name], norm_eol(trace_text))
            trace_rc = _oracle_run_rc(trace_run, mode="tracecheck")
            out = trace_run.stdout or ""
            for ln in out.splitlines():
                print(f"  {ln}", flush=True)
            if trace_rc == 1:
                return fail(f"ORACLE 迹线门失败：{name} 与嵌入语义不一致"
                            f"（驱动退出码 {trace_run.returncode}）")
            if trace_rc == ORACLE_USAGE_RC:
                return ORACLE_USAGE_RC
            if trace_rc == ORACLE_UNVERIFIED_RC:
                machine_unverified = True
            else:
                print(f"[PASS] ORACLE 迹线门 {trace_path.name}"
                      f"（语料与模型一致；不证明语料来源为真实运行——G8 provenance 由 wrapper 另判）",
                      flush=True)
    if machine_unverified:
        print(f"[UNVERIFIED] ORACLE 机器门 {name}：本次非 strict（退出码 {ORACLE_UNVERIFIED_RC}）",
              flush=True)
        return ORACLE_UNVERIFIED_RC
    print(f"[PASS] ORACLE 机器门 {name}（编译/视图/图及不变式/迹线）", flush=True)
    return 0


def update_views(spec_dir: pathlib.Path, machines: list[tuple[str, str]], inputs: SpecInputs,
                 *, oracle: bool) -> int:
    """先检查锚点并渲染整代机器，再一次写回规格。"""
    spec_md = spec_dir / "spec.md"
    kind = "RENDERED-ORACLE" if oracle else "RENDERED"
    prepared: list[tuple[str, str]] = []
    try:
        _, fences = _rendered_fences(spec_md, kind, inputs=inputs)
        missing = [f"{kind}:{name}" for name, _ in machines if name not in fences]
        if missing:
            return fail(f"视图更新失败，缺少锚点：{', '.join(missing)}（未落盘）")
        SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
        for name, code in machines:
            prefix = "oracle-" if oracle else "sem-"
            with tempfile.TemporaryDirectory(prefix=prefix, dir=SCRATCH_ROOT) as tmp:
                tmp_path = pathlib.Path(tmp)
                if oracle:
                    result = _oracle_compile(spec_dir, name, code, tmp_path, inputs)(["render"])
                    rendered = result.stdout or ""
                    if result.returncode != 0 or not rendered.strip():
                        raise OracleGateError(f"{name} render 不可用（驱动退出码 {result.returncode}）")
                else:
                    rendered = _semantics_compile(spec_dir, name, code, tmp_path, inputs)("render")
                prepared.append((name, rendered))
        with update_lock(spec_dir):
            inputs.require_unchanged()
            _update_rendered_fences(spec_md, kind, prepared, inputs=inputs)
    except (GateError, OracleGateError, ValueError, OSError) as exc:
        return fail(f"视图更新失败：{exc}（未落盘）")
    return 0


def review_status(spec_dir: pathlib.Path, inputs: SpecInputs, *, oracle: bool) -> int:
    gate = "ORACLE 评审门" if oracle else "评审门"
    print(f"[BARRIER] {gate}", flush=True)
    cmd = [sys.executable, str(SKILL_TOOLS / "spec_review.py"), str(spec_dir), "--input-snapshot"]
    if oracle:
        cmd.append("--oracle")
    r = run([*cmd, "--check"], cwd=REPO_ROOT, stdin_text=inputs.review_json())
    inputs.require_unchanged()
    if r.returncode == 0:
        print(f"[PASS] {gate}（留档匹配本次输入，无阻断项）", flush=True)
        return 0
    if oracle and r.returncode == ORACLE_UNVERIFIED_RC:
        return ORACLE_UNVERIFIED_RC
    return fail(f"{gate}失败（退出码 {r.returncode}，见上方评审输出）")


def run_oracle(spec_dir: pathlib.Path, update_rendered: bool) -> int:
    """``--oracle`` 门编排：编译、视图、图（含不变式）、迹线及评审。

    只有全部机器全门绿**且** ORACLE 评审留档干净才返回 0；缺 RENDERED-ORACLE 锚点或
    缺评审留档时返回 ``ORACLE_UNVERIFIED_RC``（未验证 ≠ 通过）。
    """
    spec_md = spec_dir / "spec.md"
    inputs = SpecInputs()
    if not spec_md.is_file():
        return fail(f"spec.md 不存在：{spec_md}")
    try:
        oracles = extract_oracles(inputs.read(spec_md))
    except ValueError as exc:
        return fail(f"ORACLE 围栏提取失败：{exc}")
    if not oracles:
        return fail("spec.md 中无 ORACLE 标记的嵌入代码块")
    for name, code in oracles:
        if not re.search(r"^module\s+Oracle\b", code, re.MULTILINE):
            return fail(f"嵌入块 {name} 必须声明 module Oracle（固定驱动静态 import）")
    if shutil.which("ghc") is None:
        return fail("ghc 不在 PATH")
    if update_rendered:
        return update_views(spec_dir, oracles, inputs, oracle=True)

    # 误路由：traces 下有 .oracle 语料，其文件名不是已声明的机器。
    declared = {name for name, _ in oracles}
    traces_dir = spec_dir / "traces"
    if traces_dir.is_dir():
        for path in sorted(traces_dir.glob("*.oracle")):
            if path.stem not in declared:
                return fail(
                    f"未知机器语料（误路由）：{path.name}（已声明机器："
                    f"{', '.join(sorted(declared)) or '无'}）")

    unverified = False
    for name, code in oracles:
        rc = check_oracle(spec_dir, name, code, inputs=inputs)
        if rc == 0:
            continue
        if rc == ORACLE_USAGE_RC:
            return rc                      # 用法错：无法继续判定
        if rc != ORACLE_UNVERIFIED_RC:
            return rc                      # FAIL 优先：立即暴露
        unverified = True                  # 视图/迹线/图未验证：记下并继续扫其余机器
    review_rc = review_status(spec_dir, inputs, oracle=True)
    if review_rc == ORACLE_UNVERIFIED_RC:
        unverified = True
    elif review_rc != 0:
        return review_rc
    if unverified:
        print(f"[UNVERIFIED] ORACLE 本次非 strict 证据（视图锚点/迹线/图/评审之一未验证）；"
              f"退出码 {ORACLE_UNVERIFIED_RC}，不得记成 [PASS]", flush=True)
        return ORACLE_UNVERIFIED_RC
    print(f"[PASS] ORACLE 全部门绿（编译/视图/图及不变式/迹线/评审；{len(oracles)} 台机器）",
          flush=True)
    return 0


def run_semantics(spec_dir: pathlib.Path, update_rendered: bool, allow_legacy: bool) -> int:
    spec_md = spec_dir / "spec.md"
    inputs = SpecInputs()
    if not spec_md.is_file():
        return fail(f"spec.md 不存在：{spec_md}")

    try:
        semantics = extract_semantics(inputs.read(spec_md))
    except ValueError as exc:
        return fail(f"SEMANTICS 围栏提取失败：{exc}")
    if not semantics:
        return fail("spec.md 中无 SEMANTICS 标记的嵌入代码块")
    for sname, scode in semantics:
        if not re.search(r"^module\s+Semantics\b", scode, re.MULTILINE):
            return fail(f"嵌入块 {sname} 必须声明 module Semantics（固定驱动静态 import）")
    if shutil.which("ghc") is None:
        return fail("ghc 不在 PATH")
    if update_rendered:
        return update_views(spec_dir, semantics, inputs, oracle=False)

    # 逐机器聚合：未验证（3）不得短路掉后面机器的真失败（1），反之亦然由硬失败优先。
    unverified = False
    for name, code in semantics:
        rc = check_semantics(spec_dir, name, code, False, allow_legacy, inputs=inputs)
        if rc == 0:
            continue
        if rc != LEGACY_UNVERIFIED_RC:
            return rc                      # 硬失败：立即暴露
        unverified = True                  # 未验证：继续扫描，给后续机器的失败优先权

    review_rc = review_status(spec_dir, inputs, oracle=False)
    if review_rc != 0:
        return review_rc
    if unverified:
        print(
            f"[UNVERIFIED] 本次有 SEMANTICS 机器未验证，不计入 strict 合规"
            f"（退出码 {LEGACY_UNVERIFIED_RC}）",
            flush=True,
        )
        return LEGACY_UNVERIFIED_RC
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="core-spec 内嵌可执行语义屏障")
    parser.add_argument("spec_dir")
    parser.add_argument("--update-rendered", action="store_true",
                        help="只更新 spec.md 内的生成图，不运行完整验证")
    parser.add_argument("--allow-legacy", action="store_true",
                        help="旧 v1 迹线和视图均可核验时兼容返回 0（不计入 strict 合规）")
    parser.add_argument("--oracle", action="store_true", help="选择 ORACLE 门，默认使用旧代 SEMANTICS")
    args = parser.parse_args(argv)

    spec_dir = (REPO_ROOT / args.spec_dir).resolve()
    try:
        if args.oracle:
            return run_oracle(spec_dir, args.update_rendered)
        return run_semantics(spec_dir, args.update_rendered, args.allow_legacy)
    except (GateError, OSError, UnicodeError) as exc:
        return fail(str(exc))


if __name__ == "__main__":
    sys.exit(main())
