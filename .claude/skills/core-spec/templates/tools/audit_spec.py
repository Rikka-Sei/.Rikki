#!/usr/bin/env python3
"""core-spec 通用结构审计器模板。

用法：python audit_spec.py [path/to/audit_manifest.json]
默认读取本脚本同目录的 audit_manifest.json。

本模板实现六门硬检查中的结构检查（G1/G3/G4/G5/G6 的机器可验证部分）：
  - manifest schema 完整性
  - 必需章节、元信息、模糊词、补丁标记
  - REQ ID 唯一性
  - §9 决策 ID 与清单一致、范围新鲜度与术语出现约束
  - 代码契约 pattern 与旧契约零命中
  - 测试锚点真实存在（authoritative 状态强制，draft 状态仅告警）

G2（异常/NFR 完整性）与 G3 的语义一致性由 reference/quality-gates.md 人工检查，
本脚本不假装能证明语义正确。
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
from collections import Counter
from collections.abc import Iterator

from spec_markdown import MarkdownDocument, marked_fences, scan

DEFAULT_MANIFEST = "audit_manifest.json"

_STATUS_HEADER = re.compile(
    r"^[ \t]*\*\*状态(?:[:：]\*\*|\*\*[ \t]*[:：])[ \t]*(.*)$", re.MULTILINE
)
_STATUS_VALUE = re.compile(
    r"(draft|authoritative)(?:[ \t]*[（(][^）)\n]*[）)])?[ \t]*", re.IGNORECASE
)
_ID_BOUNDARY_L = r"(?<![A-Za-z0-9_])"
_ID_BOUNDARY_R = r"(?![A-Za-z0-9_])"
_SCOPE_TITLE = re.compile(
    r"1\.\d+[ \t]+(目标|非目标)(?:[ \t]*[（(][^\n]*[）)])?",
)
_GOAL_ID = re.compile(_ID_BOUNDARY_L + r"GOAL-\d+" + _ID_BOUNDARY_R)
_SCOPE_ITEM = re.compile(r"-[ \t]+(?!(?:[-+*]|\d{1,9}[.)])(?:[ \t]|$))\S.*")
_MERMAID_PREAMBLE = re.compile(
    r"\A\s*(?:---[ \t]*\r?\n.*?^---[ \t]*\r?\n)?"
    r"(?:\s+|%%\{.*?\}%%|%%[^\r\n]*)*",
    re.DOTALL | re.MULTILINE,
)
_STATE_DIAGRAM = re.compile(r"stateDiagram(?:-v2)?(?=\s|;|$)")
_TABLE_DELIMITER = re.compile(r":?-+:?")
_TABLE_BLOCK = re.compile(r"^ {0,3}(?:>|#{1,6}(?:[ \t]|$)|(?:[-+*]|\d{1,9}[.)])[ \t])")
_DECISION_ID = re.compile(r"D\d{2}")
_INPUT_MATRIX_TITLE = re.compile(
    r"(?:\d+(?:\.\d+)*\.?[ \t]+)?外部输入域矩阵(?:[ \t]*[（(][^\n]*[）)])?"
)


def _count_errors(count: object) -> list[str]:
    """校验 count 规格：正整数或含 min/max 的对象。"""
    if isinstance(count, bool):
        return ["count 必须是正整数或包含 min/max 的对象"]
    if isinstance(count, int):
        if count < 1:
            return ["count 必须是正整数或包含 min/max 的对象"]
        return []
    if isinstance(count, dict):
        extra = sorted(set(count) - {"min", "max"})
        if extra:
            return [f"count 对象含未知字段: {', '.join(extra)}"]
        if not count:
            return ["count 对象不能为空"]
        errors: list[str] = []
        for name in ("min", "max"):
            value = count.get(name)
            if value is None:
                continue
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                errors.append(f"count {name} 必须是非负整数")
        if not errors and count.get("min") is not None and count.get("max") is not None \
                and count["min"] > count["max"]:
            errors.append("count min 不得大于 max")
        return errors
    return ["count 必须是正整数或包含 min/max 的对象"]


def _sections_errors(label: str, sections: object) -> list[str]:
    if not isinstance(sections, list) or not sections:
        return [f"{label} 必须是非空 list"]
    errors = []
    for section in sections:
        if not isinstance(section, str) or not re.fullmatch(r"\*|[1-9][0-9]*", section):
            errors.append(f"{label} 元素必须是章节号或 '*'")
            break
    return errors


def _pattern_errors(label: str, pattern: object) -> list[str]:
    if not isinstance(pattern, str):
        return [f"{label} 必须是字符串"]
    try:
        re.compile(pattern)
    except re.error as exc:
        return [f"{label} 正则非法: {exc}"]
    return []


def _glob_errors(label: str, globs: object) -> list[str]:
    if not isinstance(globs, list):
        return [f"{label} 必须是字符串 list"]
    errors = []
    for index, glob in enumerate(globs):
        if not isinstance(glob, str) or not glob or "\0" in glob:
            errors.append(f"{label}[{index}] 必须是非空路径模式")
        elif pathlib.Path(glob).anchor:
            errors.append(f"{label}[{index}] 必须使用相对 repo_root 的路径模式")
        elif not pathlib.Path(glob).parts:
            errors.append(f"{label}[{index}] 必须包含相对 repo_root 的路径模式")
    return errors


def _validate_manifest(manifest: dict) -> list[str]:
    errors: list[str] = []
    required_keys = {
        "spec_file": str,
        "spec_status": str,
        "repo_root": str,
        "required_sections": list,
        "metadata_terms": list,
        "vague_terms": list,
        "forbidden_patterns": list,
        "requirement_prefix": str,
        "min_requirements": int,
        "decision_prefix": str,
        "latest_decision": int,
        "decisions": list,
        "code_contracts": list,
        "obsolete_code_contracts": list,
        "test_anchors": list,
        "barriers": list,
    }
    for key, expected_type in required_keys.items():
        if key not in manifest:
            errors.append(f"manifest 缺少必需键: {key}")
        elif not isinstance(manifest[key], expected_type):
            errors.append(f"manifest 键 {key} 类型错误，需要 {expected_type.__name__}")
    if manifest.get("spec_status") not in ("draft", "authoritative"):
        errors.append("spec_status 必须是 draft 或 authoritative")
    if isinstance(manifest.get("latest_decision"), int) and manifest["latest_decision"] < 1:
        errors.append("latest_decision 必须是正整数")
    if isinstance(manifest.get("min_requirements"), int) and manifest["min_requirements"] < 0:
        errors.append("min_requirements 必须是非负整数")
    if isinstance(manifest.get("required_sections"), list):
        for section in manifest["required_sections"]:
            if not isinstance(section, str) or not section.strip():
                errors.append("required_sections 元素必须是非空字符串")
    decisions = manifest.get("decisions", [])
    if isinstance(decisions, list):
        seen: set[str] = set()
        for index, decision in enumerate(decisions):
            if not isinstance(decision, dict):
                errors.append(f"decisions[{index}] 必须是对象")
                continue
            for key in ("decision_id", "required_terms", "obsolete_terms",
                        "scoped_terms", "whitelist", "required_occurrences",
                        "forbidden_occurrences"):
                if key not in decision:
                    errors.append(f"decisions[{index}] 缺少键: {key}")
            decision_id = decision.get("decision_id", "")
            if not isinstance(decision_id, str) or not re.fullmatch(r"D\d{2}", decision_id):
                errors.append(f"decisions[{index}] decision_id 格式错误: {decision_id!r}")
            elif decision_id in seen:
                errors.append(f"决策 ID 重复: {decision_id}")
            else:
                seen.add(decision_id)
            for key in ("required_terms", "obsolete_terms", "scoped_terms", "whitelist"):
                if not isinstance(decision.get(key), list):
                    errors.append(f"decisions[{index}].{key} 必须是 list")
            for key in ("required_occurrences", "forbidden_occurrences"):
                occurrences = decision.get(key)
                if not isinstance(occurrences, list):
                    errors.append(f"decisions[{index}].{key} 必须是 list")
                    continue
                for occ_index, occ in enumerate(occurrences):
                    label = f"decisions[{index}].{key}[{occ_index}]"
                    if not isinstance(occ, dict):
                        errors.append(f"{label} 必须是对象")
                        continue
                    errors.extend(_pattern_errors(f"{label}.pattern", occ.get("pattern")))
                    if not isinstance(occ.get("reason"), str) or not occ["reason"].strip():
                        errors.append(f"{label}.reason 必须是非空字符串")
                    errors.extend(_count_errors(occ.get("count")))
                    errors.extend(_sections_errors(f"{label}.sections", occ.get("sections")))
        latest = manifest.get("latest_decision")
        if isinstance(latest, int) and latest >= 1:
            expected = [f"D{i:02d}" for i in range(1, latest + 1)]
            actual = sorted(seen)
            if actual != expected:
                errors.append(f"决策清单必须恰好覆盖 D01–D{latest:02d}，实际: {', '.join(actual) or '无'}")
    for key in ("code_contracts", "obsolete_code_contracts"):
        contracts = manifest.get(key, [])
        if not isinstance(contracts, list):
            continue
        for index, contract in enumerate(contracts):
            label = f"{key}[{index}]"
            if not isinstance(contract, dict):
                errors.append(f"{label} 必须是对象")
                continue
            errors.extend(_pattern_errors(f"{label}.pattern", contract.get("pattern")))
            errors.extend(_glob_errors(f"{label}.source_globs", contract.get("source_globs")))
            count = contract.get("count", 1)
            errors.extend(_count_errors(count))
    anchors = manifest.get("test_anchors", [])
    if isinstance(anchors, list):
        for index, anchor in enumerate(anchors):
            if not isinstance(anchor, dict):
                errors.append(f"test_anchors[{index}] 必须是对象")
                continue
            if "name" not in anchor or not isinstance(anchor["name"], str) \
                    or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", anchor["name"]):
                errors.append(f"test_anchors[{index}].name 必须是合法函数标识符")
            errors.extend(_glob_errors(f"test_anchors[{index}].source_globs", anchor.get("source_globs")))
            if not isinstance(anchor.get("required", True), bool):
                errors.append(f"test_anchors[{index}].required 必须是布尔值")
    barriers = manifest.get("barriers", [])
    if isinstance(barriers, list):
        for index, barrier in enumerate(barriers):
            if not isinstance(barrier, dict):
                errors.append(f"barriers[{index}] 必须是对象")
                continue
            if not isinstance(barrier.get("name"), str) or not barrier["name"].strip():
                errors.append(f"barriers[{index}].name 必须是非空字符串")
            command = barrier.get("command")
            if (not isinstance(command, list) or not command
                    or not all(isinstance(part, str) for part in command) or not command[0].strip()):
                errors.append(f"barriers[{index}].command 必须包含可执行命令及字符串参数")
    return errors


def _check_embedded_blocks(document: MarkdownDocument) -> list[str]:
    """检查模型、专用围栏和生成图之间的对应关系。

    检查实际渲染的状态图，也检查引用和列表中的 Mermaid 围栏。
    """
    errors: list[str] = []
    rendered_starts: set[int] = set()
    named_fences: Counter[tuple[str, str]] = Counter()
    for fence in document.fences:
        kind, _, name = fence.language.partition(":")
        if kind not in {"LABEL", "ORACLE-LABEL", "ORACLE-ERRMAP"} or not name:
            continue
        named_fences[kind, name] += 1
        if named_fences[kind, name] == 2:
            errors.append(f"{fence.language} 围栏重复")
        if not fence.closed:
            errors.append(f"{fence.language} 围栏未关闭（第 {fence.line} 行）")

    for model_kind, label_kind, rendered_kind in (
        ("SEMANTICS", "LABEL", "RENDERED"),
        ("ORACLE", "ORACLE-LABEL", "RENDERED-ORACLE"),
    ):
        try:
            models = marked_fences(document, model_kind, "haskell")
        except ValueError as exc:
            errors.append(str(exc))
            models = None
        if models is not None:
            kinds = {label_kind, "ORACLE-ERRMAP"} if model_kind == "ORACLE" else {label_kind}
            for kind, name in named_fences:
                if kind in kinds and name not in models:
                    errors.append(f"{kind}:{name} 没有同名 {model_kind} 块")
        try:
            rendered = marked_fences(document, rendered_kind, "mermaid")
        except ValueError as exc:
            errors.append(str(exc))
            continue
        for name, fence in rendered.items():
            rendered_starts.add(fence.start)
            if models is not None and name not in models:
                errors.append(f"{rendered_kind}:{name} 没有同名 {model_kind} 块")
            if not named_fences[label_kind, name]:
                errors.append(f"{rendered_kind}:{name} 没有同名 {label_kind} 块")

    for fence in (*document.fences, *document.nested_fences):
        mermaid = fence.language in {"mermaid", "{mermaid}"} or (
            fence.info.startswith("{") and fence.info.endswith("}")
            and ".mermaid" in fence.info[1:-1].split()
        )
        if not mermaid or fence.start in rendered_starts:
            continue
        body = fence.body(document.text)
        if _STATE_DIAGRAM.match(body, _MERMAID_PREAMBLE.match(body).end()):
            errors.append(f"手绘 stateDiagram 不在 RENDERED 围栏内（第 {fence.line} 行）")
    return errors


def _check_scope_format(document: MarkdownDocument) -> list[str]:
    """检查目标和非目标小节是否存在、每行一项且没有 GOAL 编号。"""
    errors = []
    seen = set()
    for index, heading in enumerate(document.headings):
        if heading.level != 3 or (scope := _SCOPE_TITLE.fullmatch(heading.title)) is None:
            continue
        title = scope[1]
        seen.add(title)
        end = next((following.start for following in document.headings[index + 1:]
                    if following.level <= 3), len(document.text))
        if _GOAL_ID.search(document.visible_text, heading.end, end):
            errors.append(f"{title}不得使用 GOAL 编号。")

        # 代码围栏不是条目，不能因标记被掩码而漏检。
        lines = [line for line in document.uncommented_text[heading.end:end].splitlines()
                 if line.strip()]
        if not lines or any(not _SCOPE_ITEM.fullmatch(line) for line in lines):
            errors.append(f"{title}必须每行一个以 `- ` 开头的项目，不得续行或嵌套。")
    for title in ("目标", "非目标"):
        if title not in seen:
            errors.append(f"缺少小节: {title}")
    return errors


def _section_spans(document: MarkdownDocument) -> tuple[list[tuple[str, int, int]], list[str]]:
    """返回 (章节区间, 标题列表)。标题形如 '1. 背景与目标'。"""
    boundaries = [heading for heading in document.headings if heading.level <= 2]
    spans = []
    headings = []
    for index, heading in enumerate(boundaries):
        if heading.level != 2:
            continue
        end = boundaries[index + 1].start if index + 1 < len(boundaries) else len(document.text)
        spans.append((heading.title, heading.start, end))
        headings.append(heading.title)
    return spans, headings


def _section_number(title: str) -> str:
    number, dot, _ = title.partition(".")
    return number if dot and number.isdecimal() else "0"


def _section_at(spans: list[tuple[str, int, int]], offset: int) -> str:
    for heading, start, end in spans:
        if start <= offset < end:
            return _section_number(heading)
    return "0"


def _check_required_sections(headings: list[str], required: list[str]) -> list[str]:
    errors = []
    counts = Counter(headings)
    numbers = Counter(_section_number(heading) for heading in headings)
    for title in required:
        if counts[title] == 0:
            errors.append(f"缺少必需章节: ## {title}")
        elif counts[title] > 1:
            errors.append(f"必需章节重复: ## {title}")
        elif (number := _section_number(title)) != "0" and numbers[number] > 1:
            errors.append(f"必需章节的编号重复: §{number}")
    observed = [heading for heading in headings if heading in required]
    if not errors and observed != required:
        errors.append("必需章节顺序与 manifest 的 required_sections 不一致")
    return errors


def _table_cells(line: str) -> list[str]:
    """拆分 GFM 表格行，保留内容中的转义竖线。"""
    line = line.strip()
    separators = [match.start() for match in re.finditer(r"\\.|(?P<pipe>\|)", line)
                  if match["pipe"]]
    if not separators:
        return []
    boundaries = [-1, *separators, len(line)]
    cells = [line[start + 1:end].strip() for start, end in zip(boundaries, boundaries[1:])]
    if separators[0] == 0:
        cells.pop(0)
    if separators[-1] == len(line) - 1:
        cells.pop()
    return cells


def _table_ids(body: str, token: str) -> Iterator[str]:
    """提取真实 GFM 表格首列中的 ID（支持省略两侧竖线）。"""
    cell_id = re.compile(r"(?P<mark>`+|\*\*|__)?(?P<id>" + token + r")(?(mark)(?P=mark))")
    header: list[str] = []
    in_table = False
    for line in body.splitlines():
        if not line.strip() or _TABLE_BLOCK.match(line):
            header = []
            in_table = False
            continue
        cells = _table_cells(line)
        if in_table:
            if len(cells) >= 2 and cells[1] and (match := cell_id.fullmatch(cells[0])):
                yield match["id"]
        elif len(header) >= 2 and len(header) == len(cells) and all(
                _TABLE_DELIMITER.fullmatch(cell) for cell in cells):
            in_table = True
        else:
            header = cells


def _check_requirements(masked: str, spans: list[tuple[str, int, int]],
                        prefix: str, minimum: int) -> list[str]:
    """只把 §4 以需求 ID 开头的条目算作定义，正文中的其他 ID 是引用。"""
    token = re.escape(prefix) + r"\d+" + _ID_BOUNDARY_R
    declaration = re.compile(
        r"^[ \t]*(?:(?:[-+*]|\d+[.)])[ \t]+|"
        r"#{1,6}[ \t]+(?:\d+(?:\.\d+)*\.?[ \t]+)?)?"
        r"(?:`+|\*\*|__)?(" + token + r")", re.MULTILINE)
    defined: Counter[str] = Counter()
    for heading, start, end in spans:
        if _section_number(heading) != "4":
            continue
        body = masked[start:end]
        table_ids = list(_table_ids(body, token))
        # 无前导竖线的表格行也匹配普通条目语法，只计一次。
        table_only = re.compile(r"^[ \t]*(?:`+|\*\*|__)?(" + token
                                + r")(?:`+|\*\*|__)?[ \t]*\|", re.MULTILINE)
        non_table_definitions = Counter(declaration.findall(body)) - Counter(table_only.findall(body))
        defined.update(non_table_definitions)
        defined.update(table_ids)
    mentioned = set(re.findall(_ID_BOUNDARY_L + token, masked))
    duplicates = sorted(req_id for req_id, count in defined.items() if count > 1)
    undefined = sorted(mentioned - defined.keys())

    errors: list[str] = []
    if len(defined) < minimum:
        errors.append(f"需求 ID 至少定义 {minimum} 个，实际 {len(defined)} 个")
    if duplicates:
        errors.append(f"需求 ID 重复定义: {', '.join(duplicates)}")
    if undefined:
        errors.append(f"引用未定义需求 ID: {', '.join(undefined)}")
    return errors


def _check_decision_log(masked: str, spans: list[tuple[str, int, int]],
                        decision_ids: list[str]) -> list[str]:
    defined = Counter(
        decision_id for title, start, end in spans if _section_number(title) == "9"
        for decision_id in _table_ids(masked[start:end], _DECISION_ID.pattern)
    )
    errors = []
    if missing := sorted(set(decision_ids) - defined.keys()):
        errors.append(f"§9 决策日志缺少定义: {', '.join(missing)}")
    if extra := sorted(defined.keys() - set(decision_ids)):
        errors.append(f"§9 决策日志定义未登记在清单: {', '.join(extra)}")
    if duplicate := sorted(decision_id for decision_id, count in defined.items() if count > 1):
        errors.append(f"§9 决策日志重复定义: {', '.join(duplicate)}")
    return errors


def _check_metadata(header: str, terms: list[str]) -> list[str]:
    fields = set()
    for line in header.splitlines():
        key, colon, value = line.replace("**", "").replace("：", ":", 1).partition(":")
        if colon and value.strip():
            fields.add(key.strip())
    errors = []
    for term in terms:
        label = term.replace("**", "").strip()
        if label.endswith((":", "：")):
            found = label[:-1].strip() in fields
        else:
            found = term in header
        if not found:
            errors.append(f"元信息缺失: {term}")
    return errors


def _bounded_findall(text: str, term: str) -> list[re.Match]:
    return list(re.finditer(_ID_BOUNDARY_L + re.escape(term) + _ID_BOUNDARY_R, text))


def _whitelist_spans(masked: str, terms: list[str]) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for term in terms:
        for match in _bounded_findall(masked, term):
            spans.append((match.start(), match.end()))
    return spans


def _contains_whitelisted(match: re.Match, whitelist_spans: list[tuple[int, int]]) -> bool:
    return any(start <= match.start() and match.end() <= end for start, end in whitelist_spans)


def _count_matches(count: object, actual: int) -> str | None:
    if isinstance(count, int):
        if actual != count:
            return f"实际 {actual} 次，要求恰好 {count} 次"
        return None
    minimum = count.get("min")
    maximum = count.get("max")
    if minimum is not None and actual < minimum:
        return f"实际 {actual} 次，要求至少 {minimum} 次"
    if maximum is not None and actual > maximum:
        return f"实际 {actual} 次，要求至多 {maximum} 次"
    return None


def _check_occurrences(label: str, occurrences: list, masked: str,
                       spans: list[tuple[str, int, int]],
                       whitelist_spans: list[tuple[int, int]],
                       expect_zero: bool) -> list[str]:
    errors: list[str] = []
    known_sections = {_section_number(title) for title, _, _ in spans}
    for index, occurrence in enumerate(occurrences):
        pattern = occurrence["pattern"]
        count = occurrence["count"]
        sections = occurrence["sections"]
        missing = set(sections) - known_sections - {"*"}
        if missing:
            names = ", ".join(f"§{section}" for section in sorted(missing, key=int))
            errors.append(f"{label}[{index}].sections 引用不存在的章节: {names}")
            continue
        selected = []
        for match in re.finditer(pattern, masked):
            if whitelist_spans and _contains_whitelisted(match, whitelist_spans):
                continue
            section = _section_at(spans, match.start())
            if "*" in sections or section in sections:
                selected.append(match)
        if expect_zero:
            if selected:
                errors.append(f"{label} 禁止 pattern 在章节 {sections} 出现，命中 {len(selected)} 次")
        else:
            problem = _count_matches(count, len(selected))
            if problem:
                errors.append(f"{label} pattern={pattern!r} 章节 {sections}: {problem}")
    return errors


def _search_source_files(
    repo_root: pathlib.Path, globs: list[str], pattern: str,
) -> tuple[int, list[pathlib.Path], int, list[pathlib.Path]]:
    compiled = re.compile(pattern)
    total = 0
    files: list[pathlib.Path] = []
    scanned = 0
    unreadable: list[pathlib.Path] = []
    for glob_pattern in globs:
        for path in sorted(repo_root.glob(glob_pattern)):
            if not path.is_file():
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                unreadable.append(path)
                continue
            scanned += 1
            found = len(compiled.findall(text))
            if found:
                total += found
                files.append(path)
    return total, files, scanned, unreadable

def _check_input_matrix(document: MarkdownDocument) -> list[str]:
    """G6：外部输入域矩阵节存在性检查（存量 spec 缺失仅 warning，渐进收敛）。"""
    if any(heading.level >= 2 and _INPUT_MATRIX_TITLE.fullmatch(heading.title)
           for heading in document.headings):
        return []
    return ["外部输入域矩阵节缺失（G6：存量 spec 下一次行为变更时必须补齐；新建 spec 必须有）"]


def _check_contracts(label: str, contracts: list, repo_root: pathlib.Path,
                     expect_zero: bool, spec_status: str) -> tuple[list[str], list[str]]:
    """校验代码契约 pattern 与代码一致；draft 状态降级为 warning（spec 可领先代码）。"""
    errors: list[str] = []
    warnings: list[str] = []
    relaxed = spec_status != "authoritative"
    for index, contract in enumerate(contracts):
        if not isinstance(contract, dict):
            continue
        pattern = contract.get("pattern", "")
        globs = contract.get("source_globs", [])
        count = contract.get("count", 1)
        actual, files, scanned, unreadable = _search_source_files(repo_root, globs, pattern)
        message: str | None = None
        if expect_zero:
            if actual:
                names = ", ".join(str(path.relative_to(repo_root)) for path in files[:5])
                message = f"{label}[{index}] 旧契约 pattern 必须零命中，实际 {actual} 次: {names}"
            elif unreadable:
                names = ", ".join(str(path.relative_to(repo_root)) for path in unreadable[:5])
                message = f"{label}[{index}] 无法核对旧契约，源码不可读: {names}"
            elif not scanned:
                message = f"{label}[{index}] source_globs 未扫描到源码，无法核对旧契约"
        else:
            problem = _count_matches(count, actual)
            if problem:
                message = f"{label}[{index}] pattern={pattern!r}: {problem}"
            else:
                requires_positive = (isinstance(count, int) and count > 0) \
                    or (isinstance(count, dict) and count.get("min", 0) > 0)
                if actual == 0 and requires_positive:
                    message = f"{label}[{index}] 未匹配到任何文件，请确认 source_globs"
        if message:
            if relaxed:
                warnings.append(message + "（draft：代码可未跟上 spec，暂不阻断）")
            else:
                errors.append(message)
    return errors, warnings


_RUST_ATTRIBUTE = r"#\s*!?\s*\[[^\]]*\]"
_RUST_RAW_STRING_OPEN = re.compile(r'(?:br|rb|r)(#*)"')
_RUST_CHAR_LITERAL = re.compile(r"'(?:\\.|\\u\{[0-9A-Fa-f]{1,6}\}|[^\\'\n])'")


def _mask_rust_comments_and_strings(text: str) -> str:
    """把 Rust 源码里的注释与字符串字面量替换为等长空白（保留换行），只留真实代码。"""
    chars = list(text)
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if char == "/" and text.startswith("//", index):
            end = text.find("\n", index)
            end = length if end == -1 else end
            for position in range(index, end):
                chars[position] = " "
            index = end
        elif char == "/" and text.startswith("/*", index):
            depth = 1
            end = index + 2
            while end < length and depth:
                if text.startswith("/*", end):
                    depth += 1
                    end += 2
                elif text.startswith("*/", end):
                    depth -= 1
                    end += 2
                else:
                    end += 1
            for position in range(index, min(end, length)):
                if text[position] != "\n":
                    chars[position] = " "
            index = end
        elif char in "rb" and (index == 0
                               or not (text[index - 1].isalnum() or text[index - 1] == "_")):
            raw = _RUST_RAW_STRING_OPEN.match(text, index)
            if raw is None:
                index += 1
                continue
            hashes = raw.group(1)
            closing = text.find('"' + hashes, raw.end())
            end = length if closing == -1 else closing + len(hashes) + 1
            for position in range(index, end):
                if text[position] != "\n":
                    chars[position] = " "
            index = end
        elif char == '"':
            end = index + 1
            while end < length and text[end] != '"':
                end += 2 if text[end] == "\\" else 1
            end = min(end + 1, length)
            for position in range(index, end):
                if text[position] != "\n":
                    chars[position] = " "
            index = end
        elif char == "'":
            literal = _RUST_CHAR_LITERAL.match(text, index)
            if literal is None:
                index += 1
                continue
            for position in range(index, literal.end()):
                chars[position] = " "
            index = literal.end()
        else:
            index += 1
    return _mask_rust_macro_definitions("".join(chars))


_RUST_MACRO_DEF = re.compile(
    r"(?:macro_rules\s*!\s*[A-Za-z_]\w*"
    r"|(?<![A-Za-z0-9_])macro(?![A-Za-z0-9_!])\s+[A-Za-z_]\w*)"
    r"\s*(?=[({\[])"
)


def _rust_delimited_end(text: str, start: int) -> int:
    """从 start 处的开括号起返回配对闭括号之后的位置；不平衡时尽早返回。"""
    closing = {"(": ")", "[": "]", "{": "}"}
    stack: list[str] = []
    index = start
    while index < len(text):
        char = text[index]
        if char in closing:
            stack.append(closing[char])
        elif char in ")]}":
            if not stack or stack[-1] != char:
                return index + 1
            stack.pop()
            if not stack:
                return index + 1
        index += 1
    return len(text)


def _mask_rust_macro_definitions(masked: str) -> str:
    """遮罩 `macro_rules!`/`macro` 定义的 token tree：未被调用的宏不是已编译的测试。"""
    chars = list(masked)
    for match in _RUST_MACRO_DEF.finditer(masked):
        end = _rust_delimited_end(masked, match.end())
        for position in range(match.start(), end):
            if chars[position] != "\n":
                chars[position] = " "
    return "".join(chars)


def _rust_test_fn_pattern(name: str) -> re.Pattern[str]:
    """匹配真实 Rust 测试声明：`#[test]`（可夹带其它属性/修饰符，允许跨行）后接 `fn 名称(`。"""
    return re.compile(
        r"#\s*\[\s*(?:[A-Za-z_][A-Za-z0-9_]*\s*::\s*)*test\s*\]"
        + rf"(?:\s*{_RUST_ATTRIBUTE})*"
        + r"\s*(?:pub\s*(?:\([^)]*\))?\s*)?"
        + r"(?:default\s+|const\s+|async\s+|unsafe\s+|extern\s+)*"
        + r"fn\s+"
        + re.escape(name)
        + r"\s*(?:<[^;{}]*?>)?\s*\("
    )


_GO_NON_CODE = re.compile(
    r"//[^\n]*|/\*[\s\S]*?(?:\*/|\Z)|`[^`]*(?:`|\Z)"
    r"""|"(?:\\[^\n]|[^"\\\n])*"|'(?:\\[^\n]|[^'\\\n])*'"""
)


def _go_test_fn_pattern(name: str) -> re.Pattern[str] | None:
    """匹配 Go 测试入口的声明形状，实际可运行性由屏障命令验证。"""
    for prefix, arg_type in (("Test", "T"), ("Benchmark", "B"), ("Fuzz", "F")):
        suffix = name.removeprefix(prefix)
        if suffix == name or (suffix and suffix[0].islower()):
            continue
        return re.compile(
            rf"^[ \t]*func[ \t]+{re.escape(name)}\s*\(\s*"
            rf"(?:[^\W\d]\w*\s*)?\*\s*(?:[^\W\d]\w*\s*\.\s*)?{arg_type}"
            r"\s*,?\s*\)[ \t]*\{",
            re.MULTILINE,
        )
    return None


def _test_anchor_count(repo_root: pathlib.Path, globs: list[str], name: str) -> int:
    """统计 Rust 测试声明和 Go _test.go 中的测试入口，排除注释及字面量。"""
    go_pattern = _go_test_fn_pattern(name)
    rust_pattern: re.Pattern[str] | None = None
    total = 0
    for glob_pattern in globs:
        for path in sorted(repo_root.glob(glob_pattern)):
            if not path.is_file():
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if path.suffix == ".rs":
                if rust_pattern is None:
                    rust_pattern = _rust_test_fn_pattern(name)
                total += len(rust_pattern.findall(_mask_rust_comments_and_strings(text)))
            elif go_pattern is not None and path.name.endswith("_test.go"):
                masked = _GO_NON_CODE.sub(lambda match: re.sub(r"[^\n]", " ", match[0]), text)
                total += len(go_pattern.findall(masked))
    return total


def _check_test_anchors(anchors: list, repo_root: pathlib.Path,
                        spec_status: str, errors: list[str], warnings: list[str]) -> None:
    for anchor in anchors:
        if not isinstance(anchor, dict):
            continue
        name = anchor.get("name", "")
        globs = anchor.get("source_globs", [])
        if not name:
            continue
        actual = _test_anchor_count(repo_root, globs, name)
        required = anchor.get("required", True)
        if actual == 0:
            message = f"测试锚点 {name} 在 {globs} 中不存在"
            if spec_status == "authoritative" and required:
                errors.append(message)
            else:
                warnings.append(message + "（draft/非必需，暂不阻断）")


def load_audit_inputs(manifest_path: pathlib.Path) -> tuple[dict, str, pathlib.Path]:
    """读取审计器和屏障共用的清单、正文及仓库根目录。"""
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError) as exc:
        raise ValueError(f"无法读取 manifest: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"manifest JSON 非法: {exc}") from exc

    if not isinstance(manifest, dict):
        raise ValueError("manifest 必须是 JSON 对象")
    errors = _validate_manifest(manifest)
    if errors:
        raise ValueError("\n".join(errors))

    base_dir = manifest_path.parent
    spec_file = (base_dir / manifest["spec_file"]).resolve()
    repo_root = (base_dir / manifest["repo_root"]).resolve()
    if manifest.get("audit_baseline") in ("g0-design-v1", "g0-design-v2") and base_dir.match("docs/specs/*/tools"):
        if spec_file == (base_dir / "spec.md").resolve() or repo_root == base_dir.parents[1]:
            raise ValueError("v1/v2 审计清单仍指向旧模板路径，请核对 spec_file 和 repo_root 的实际入口")
    try:
        spec_text = spec_file.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise ValueError(f"无法读取 spec: {exc}") from exc
    return manifest, spec_text, repo_root


def check_acceptance_evidence(manifest: dict, spec_text: str,
                              repo_root: pathlib.Path) -> tuple[list[str], list[str]]:
    return _check_acceptance_evidence(manifest, scan(spec_text), repo_root)


def _check_acceptance_evidence(manifest: dict, document: MarkdownDocument,
                               repo_root: pathlib.Path) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    states = _STATUS_HEADER.findall(document.preamble_text)
    status = _STATUS_VALUE.fullmatch(states[0]) if len(states) == 1 else None
    spec_status = manifest["spec_status"]
    if status is None:
        errors.append("spec.md 头部必须声明唯一状态 Draft 或 Authoritative")
    elif status[1].lower() != spec_status:
        errors.append(f"正文状态 {status[1]} 与 manifest spec_status={spec_status} 不一致")
    if spec_status == "authoritative":
        if not any(anchor.get("required", True) for anchor in manifest["test_anchors"]):
            errors.append("authoritative 规格必须声明至少一个必需测试锚点")
        if not manifest["barriers"]:
            errors.append("authoritative 规格必须声明至少一条验收屏障命令")
    _check_test_anchors(manifest["test_anchors"], repo_root, spec_status, errors, warnings)
    return errors, warnings


def run_audit(manifest_path: str | pathlib.Path) -> tuple[list[str], list[str]]:
    try:
        manifest, raw_text, repo_root = load_audit_inputs(pathlib.Path(manifest_path).resolve())
    except ValueError as exc:
        return str(exc).splitlines(), []

    document = scan(raw_text)
    errors, warnings = _check_acceptance_evidence(manifest, document, repo_root)

    errors.extend(_check_embedded_blocks(document))
    masked = document.visible_text
    errors.extend(_check_scope_format(document))
    spans, headings = _section_spans(document)

    if not document.has_design_view():
        errors.append("缺少设计图景正文: §1 下的 ### 1.0 设计图景")

    errors.extend(_check_required_sections(headings, manifest["required_sections"]))

    errors.extend(_check_metadata(document.preamble_text, manifest["metadata_terms"]))

    for term in manifest.get("vague_terms", []):
        matches = _bounded_findall(masked, term)
        if matches:
            errors.append(f"模糊词 '{term}' 出现 {len(matches)} 次")

    for pattern in manifest.get("forbidden_patterns", []):
        try:
            matches = list(re.finditer(pattern, masked))
        except re.error as exc:
            errors.append(f"forbidden_patterns 正则非法: {pattern!r} ({exc})")
            continue
        if matches:
            errors.append(f"禁止 pattern 命中 {len(matches)} 次: {pattern!r}")


    warnings.extend(_check_input_matrix(document))
    errors.extend(_check_requirements(
        masked, spans, manifest["requirement_prefix"], manifest["min_requirements"]))

    latest = manifest["latest_decision"]
    decision_ids = sorted(decision["decision_id"] for decision in manifest["decisions"])
    errors.extend(_check_decision_log(masked, spans, decision_ids))
    if decision_ids == [f"D{i:02d}" for i in range(1, latest + 1)]:
        for decision in manifest["decisions"]:
            decision_id = decision.get("decision_id", "")
            label = f"{decision_id}"
            whitelist_spans = _whitelist_spans(masked, decision.get("whitelist", []))
            for term in decision.get("required_terms", []):
                if not _bounded_findall(masked, term):
                    errors.append(f"{label} 必需术语 '{term}' 零命中")
            for term in decision.get("obsolete_terms", []):
                matches = _bounded_findall(masked, term)
                stale = [match for match in matches
                         if not _contains_whitelisted(match, whitelist_spans)]
                if stale:
                    errors.append(f"{label} 已废弃术语 '{term}' 命中 {len(stale)} 次")
            for term in decision.get("scoped_terms", []):
                for match in _bounded_findall(masked, term):
                    section = _section_at(spans, match.start())
                    if section == "0":
                        errors.append(f"{label} scoped 术语 '{term}' 出现在章节外")
            errors.extend(_check_occurrences(
                f"{label}.required_occurrences", decision.get("required_occurrences", []),
                masked, spans, whitelist_spans, expect_zero=False))
            errors.extend(_check_occurrences(
                f"{label}.forbidden_occurrences", decision.get("forbidden_occurrences", []),
                masked, spans, whitelist_spans, expect_zero=True))

    decision_tokens = list(re.finditer(_ID_BOUNDARY_L + r"D(\d{2})" + _ID_BOUNDARY_R, masked))
    for match in decision_tokens:
        number = int(match.group(1))
        if not 1 <= number <= latest:
            errors.append(f"引用了未定义决策 D{number:02d}（latest=D{latest:02d}）")

    for match in re.finditer(r"D(\d{2})[–-]D(\d{2})", masked):
        start, end = int(match.group(1)), int(match.group(2))
        if start != 1 or end != latest:
            errors.append(f"决策范围 D{match.group(1)}–D{match.group(2)} 过期，应为 D01–D{latest:02d}")

    spec_status = manifest.get("spec_status", "draft")
    for label, contracts, expect_zero in (
        ("code_contracts", manifest.get("code_contracts", []), False),
        ("obsolete_code_contracts", manifest.get("obsolete_code_contracts", []), True),
    ):
        contract_errors, contract_warnings = _check_contracts(
            label, contracts, repo_root, expect_zero, spec_status)
        errors.extend(contract_errors)
        warnings.extend(contract_warnings)
    return errors, warnings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="core-spec 结构审计器")
    parser.add_argument("manifest", nargs="?", default=None,
                        help=f"manifest 路径（默认脚本同目录 {DEFAULT_MANIFEST}）")
    args = parser.parse_args(argv)
    manifest_path = args.manifest or str(pathlib.Path(__file__).with_name(DEFAULT_MANIFEST))
    errors, warnings = run_audit(manifest_path)
    for warning in warnings:
        print(f"[WARN] {warning}")
    for error in errors:
        print(f"[FAIL] {error}")
    if errors:
        return 1
    print(f"PASS: {pathlib.Path(manifest_path).resolve()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
