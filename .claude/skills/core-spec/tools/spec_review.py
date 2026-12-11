#!/usr/bin/env python3
"""core-spec 评审门（skill 共享工具）——人工或 AI 辅助判断。

定位：嵌入语义与标签的**正确性**无法机械判定（门只能保证齐全与自洽）；
语义质量由人工或 AI 辅助评审判定；AI 可协助编写正文，但**不进入
确定性执行路径**——评审产出留档，门只做确定性校验（评审是否新鲜、是否
有未闭环的阻断项）。

与 AI 的配合方式（可选、外部进行）：
  1. --emit    生成评审材料（正文条款、设计图、嵌入语义、标签、传递依赖、检查清单）
  2. 由 AI 或人工依该材料评审，findings 首行保留材料中的 hash: <哈希>，后续写结论
  3. --record <findings>   核对所审哈希，写入非空评审结论
  4. --check   核对留档结论、当前哈希及未闭环 BLOCKING 项

正文条款、设计图、语义、标签或传递依赖变更后，需评审新材料。旧版哈希留档也须重新评审。

用法：
  python spec_review.py <spec-dir> --emit
  python spec_review.py <spec-dir> --record findings.md [--model <名>]
  python spec_review.py <spec-dir> --check
  python spec_review.py <spec-dir> --oracle --emit|--check|--record …   # 新代 ORACLE 机器

新代（``--oracle``）使用 ORACLE 模型、标签、错误身份映射和同代依赖。
留档名带 ``.oracle`` 段（``reviews/<name>.oracle.prompt.md`` / ``<name>.oracle.review.md``）。
  python spec_review.py <spec-dir> --prune [--apply]   # 盘点或清理已退役机器的评审文件
"""
from __future__ import annotations

import argparse
import dataclasses
import datetime
import hashlib
import json
import pathlib
import re
import sys
from collections.abc import Iterator

import spec_barrier
from spec_markdown import Fence, MarkdownDocument, fence_between, scan

REPO_ROOT = spec_barrier.REPO_ROOT
BLOCKING_PREFIX = "BLOCKING:"
REVIEW_HASH_VERSION = 3


def fail(msg: str) -> int:
    print(f"[FAIL] {msg}", file=sys.stderr)
    return 1


def machine_blocks(spec_text: str, generation: str) -> dict[str, str]:
    extract = spec_barrier.extract_oracles if generation == "Oracle" else spec_barrier.extract_semantics
    machines = dict(extract(spec_text))
    if machines:
        _check_review_file_names(scan(spec_text), generation.upper(), machines)
    return machines


_TOOL_FENCE = re.compile(r"(?:LABEL|ORACLE-LABEL|ORACLE-ERRMAP):\S+")
_MARKED_LANGUAGES = {
    "SEMANTICS": "haskell", "ORACLE": "haskell",
    "RENDERED": "mermaid", "RENDERED-ORACLE": "mermaid",
}


def _paired_fences(document: MarkdownDocument, kind: str, language: str) -> Iterator[tuple[str, Fence]]:
    """枚举局部完好的块，避免另一代的语法错误影响当前代评审。"""
    markers = [marker for marker in document.markers if marker.kind == kind]
    for begin, end in zip(markers, markers[1:]):
        if begin.action == "BEGIN" and end.action == "END" and begin.name == end.name:
            fence = fence_between(document, begin, end, language)
            if fence is not None:
                yield begin.name, fence


def _review_stem(name: str, kind: str) -> str:
    return f"{name}.oracle" if kind == "ORACLE" else name


def _check_review_file_names(document: MarkdownDocument, kind: str,
                             machines: dict[str, str]) -> None:
    other = "SEMANTICS" if kind == "ORACLE" else "ORACLE"
    other_names = (name for name, _ in _paired_fences(document, other, "haskell")
                   if spec_barrier._valid_file_component(name))
    claimed: dict[str, tuple[str, str]] = {}
    for candidate_kind, names in ((kind, machines), (other, other_names)):
        for name in names:
            stem = _review_stem(name, candidate_kind)
            key = spec_barrier._file_name_key(stem)
            previous = claimed.get(key)
            if previous and previous[0] == kind:
                previous_kind, previous_name = previous
                raise ValueError(f"评审文件名冲突：{previous_kind}:{previous_name} 与 "
                                 f"{candidate_kind}:{name} 的评审文件名相同（{stem}）")
            claimed[key] = candidate_kind, name


def _excluded_spans(document: MarkdownDocument) -> list[tuple[int, int]]:
    """正文保留契约代码。模型与标签单列，生成图交给视图门。"""
    source = document.text
    spans = [(fence.start, fence.end) for fence in document.fences
             if _TOOL_FENCE.fullmatch(fence.language)]
    if document.front_matter_end:
        spans.append((0, document.front_matter_end))
    for start, end in document.comments:
        line_start = source.rfind("\n", 0, start) + 1
        line_end = source.find("\n", end)
        line_end = len(source) if line_end == -1 else line_end + 1
        if not source[line_start:start].strip() and not source[end:line_end].strip():
            start, end = line_start, line_end
        spans.append((start, end))
    for kind, language in _MARKED_LANGUAGES.items():
        spans.extend((fence.start, fence.end) for _, fence in _paired_fences(document, kind, language))
    return sorted(spans)


def _source_without_spans(source: str, start: int, end: int,
                          excluded: list[tuple[int, int]]) -> str:
    parts = []
    for left, right in excluded:
        if right <= start:
            continue
        if left >= end:
            break
        if start < left:
            parts.append(source[start:left])
        start = min(right, end)
    parts.append(source[start:end])
    return "".join(parts)


def review_source(spec_text: str) -> tuple[str, str]:
    """提取在评审材料中单列的设计图景及其余可见正文。"""
    document = scan(spec_text)
    excluded = _excluded_spans(document)
    design = ""
    span = document.design_view_span()
    if span is not None:
        start, end = span
        heading = next(heading for heading in document.headings if heading.end == start)
        design = _source_without_spans(spec_text, start, end, excluded)
        excluded = sorted([*excluded, (heading.start, end)])
    return design, _source_without_spans(spec_text, 0, len(spec_text), excluded)


def design_view(spec_text: str) -> str:
    return review_source(spec_text)[0]


def _quoted(text: str, language: str = "") -> list[str]:
    longest_run = max((len(run) for run in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest_run + 1)
    return [f"{fence}{language}", text.rstrip("\n"), fence, ""]


@dataclasses.dataclass
class ReviewMaterial:
    name: str
    generation: str
    design: str
    prose: str
    model: str
    labels: dict[str, list[tuple[str, str]]]
    errmap: list[tuple[str, str]]
    imports: list[tuple[str, str]]

    def fingerprint(self) -> str:
        payload = json.dumps([REVIEW_HASH_VERSION, dataclasses.asdict(self)], sort_keys=True)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def review_material(spec_text: str, spec_name: str, name: str, code: str,
                    generation: str, *, inputs: spec_barrier.SpecInputs | None = None) -> ReviewMaterial:
    stack = (f"{spec_name}/{name}",) if spec_name else ()
    _, imports = spec_barrier.resolve_corespec_imports(
        code, stack=stack, module_name=generation, inputs=inputs)
    if generation == "Oracle":
        labels = spec_barrier.extract_oracle_labels(spec_text, name)
        errmap = spec_barrier.extract_errmap(spec_text, name)
    else:
        labels = spec_barrier.extract_labels(spec_text, name)
        errmap = []
    design, prose = review_source(spec_text)
    return ReviewMaterial(name, generation, design.rstrip("\n"), prose.strip("\n"),
                          code, labels, errmap, imports)


def machine_hash(spec_text: str, name: str, generation: str = "Semantics") -> str:
    """计算指定代、指定机器的评审哈希。"""
    spec_text = spec_barrier.norm_eol(spec_text)
    code = machine_blocks(spec_text, generation)[name]
    return review_material(spec_text, "", name, code, generation).fingerprint()


def load_review(path: pathlib.Path) -> dict | None:
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8")
    head, _, body = text.partition("\n---\n")
    meta = {}
    for line in head.splitlines():
        k, _, v = line.partition(":")
        meta[k.strip()] = v.strip()
    meta["body"] = body
    return meta


def cmd_emit(spec_dir: pathlib.Path, reviews_dir: pathlib.Path, oracle: bool = False) -> int:
    spec_md = spec_dir / "spec.md"
    spec_text = spec_md.read_text(encoding="utf-8")
    generation = "Oracle" if oracle else "Semantics"
    machine_kind = "ORACLE" if oracle else "SEMANTICS"
    machines = machine_blocks(spec_text, generation)
    if not machines:
        return fail(f"{spec_md} 无 {machine_kind} 块")
    for name, code in machines.items():
        material = review_material(spec_text, spec_dir.name, name, code, generation)
        h = material.fingerprint()
        out = reviews_dir / f"{_review_stem(name, machine_kind)}.prompt.md"
        body = [f"# 评审材料：{name}（{generation}）", ""]
        if material.design.strip():
            body += ["## 待评审的设计图景", "", *_quoted(material.design, "text")]
        else:
            body += ["## 设计图景缺失（存量规格待迁移；不得据此宣称 G0 通过）", ""]
        if material.prose.strip():
            body += ["## 待评审的规格正文", "", *_quoted(material.prose, "markdown")]
        body += ["## 待评审的嵌入语义", "", *_quoted(material.model, "haskell")]
        if material.imports:
            body += ["## 编译使用的直接和传递依赖", ""]
            for alias, module_code in material.imports:
                body += [f"### {alias}", "", *_quoted(module_code, "haskell")]
        body += ["## 待评审的标签", ""]
        label_lines = [f"{kind} {token} = {label}"
                       for kind, entries in material.labels.items()
                       for token, label in entries]
        if label_lines:
            body += _quoted("\n".join(label_lines))
        else:
            body += ["（无标签）", ""]
        if oracle:
            body += ["## 待评审的原始错误身份映射（ORACLE-ERRMAP）", ""]
            if material.errmap:
                body += _quoted("\n".join(f"raw {raw} = {err}" for raw, err in material.errmap))
            else:
                body += ["（无 ERRMAP 块；驱动未收录的原始身份即 unmapped-error）", ""]
        checklist = [
            "## 评审清单", "",
            "1. 这台机器是预言机：它判定观察是否合法，还是在规定实现必须调用的函数？后者记阻断。",
            "2. 每个 state/event 的中文标签是否与该名字在语义中的角色一致（不误导）？",
            "3. 每条 note 陈述的性质是否被嵌入语义支持（给出反例即不成立）？",
            "4. 是否有语义中存在的关键行为未被标注、或被标注了语义不存在的行为？",
            "5. 图上每条可达路径的后继是否与语义一致？逐事件核对标签和每条可达迁移（含失败观察）；冲突写 BLOCKING。",
            "6. 正文中适用于本机的需求、错误模型和验收条款是否与模型和标签一致？"
            "缺少设计图时记录迁移债务，并将 G0 标为待核对。",
        ]
        if oracle:
            checklist += [
                "7. ORACLE-ERRMAP 是否覆盖观察点可能写出的全部原始身份（未收录即"
                " unmapped-error）；缺项写 BLOCKING。",
                "8. 观察值是否只经 Observation 入参、模型没有自造时间/次数/错误身份？"
                "（模型自证即循环，写 BLOCKING。）",
            ]
        body += checklist + [
            "",
            "## 输出格式", "",
            f"- findings 首行照录 `hash: {h}`。",
            "- 逐条结论（引用标签名与语义依据）；",
            f"- 存在必须修复的问题时，每条以 `{BLOCKING_PREFIX} <问题>` 单起一行；",
            "- 无阻断问题时不必写 BLOCKING 行。", "",
        ]
        spec_barrier.atomic_write_text(out, "\n".join(body))
        print(f"[EMIT] 评审材料已写出：{out}")
        print(f"[EMIT] {name} 评审哈希：{h}")
        print("[EMIT] 注意：本工具只生成材料；**不**自动写留档、**不**自动判「无阻断」。")
    print(f"[EMIT] 评审后：python {pathlib.Path(__file__).name} {spec_dir}"
          + (" --oracle" if oracle else "") + " --name <机器名> --record <findings.md>")
    return 0


def cmd_record(spec_dir: pathlib.Path, reviews_dir: pathlib.Path, findings: pathlib.Path,
               model: str, name: str, oracle: bool = False) -> int:
    spec_md = spec_dir / "spec.md"
    spec_text = spec_md.read_text(encoding="utf-8")
    generation = "Oracle" if oracle else "Semantics"
    machine_kind = "ORACLE" if oracle else "SEMANTICS"
    machines = machine_blocks(spec_text, generation)
    if not machines:
        return fail(f"{spec_md} 无 {machine_kind} 块")
    if not name:
        if len(machines) != 1:
            return fail(f"多台预言机必须指定 --name，已有：{', '.join(machines)}")
        name = next(iter(machines))
    if name not in machines:
        return fail(f"没有 {machine_kind}:{name}（已有：{', '.join(machines)}）")
    if not findings.is_file():
        return fail(f"findings 文件不存在：{findings}")
    header, _, body = findings.read_text(encoding="utf-8").partition("\n")
    reviewed = re.fullmatch(r"hash: ([0-9a-f]{16})", header)
    if reviewed is None:
        return fail("findings 首行须填写所审材料的 hash: <哈希>")
    body = body.strip()
    if not body:
        return fail("findings 缺少评审结论")
    material = review_material(spec_text, spec_dir.name, name, machines[name], generation)
    h = material.fingerprint()
    if reviewed[1] != h:
        return fail(f"findings 哈希已过期或来自其他机器（所审 {reviewed[1]}，当前 {h}），"
                    "请重新 --emit 并评审")
    out = reviews_dir / f"{_review_stem(name, machine_kind)}.review.md"
    head_lines = [f"name: {name}"]
    if oracle:
        head_lines.append("generation: Oracle")
    head_lines += [
        f"hash: {reviewed[1]}",
        f"model: {model or '(未标注)'}",
        f"date: {datetime.date.today().isoformat()}",
    ]
    head = "\n".join(head_lines)
    spec_barrier.atomic_write_text(out, head + "\n---\n" + body + "\n")
    print(f"[RECORD] 评审留档已写出：{out}（哈希 {h}）")
    return 0


def cmd_check(spec_dir: pathlib.Path, reviews_dir: pathlib.Path, oracle: bool = False,
              *, inputs: spec_barrier.SpecInputs | None = None) -> int:
    spec_md = spec_dir / "spec.md"
    spec_text = spec_md.read_text(encoding="utf-8") if inputs is None else inputs.read(spec_md)
    generation = "Oracle" if oracle else "Semantics"
    machine_kind = "ORACLE" if oracle else "SEMANTICS"
    machines = machine_blocks(spec_text, generation)
    if not machines:
        return fail(f"{spec_md} 无 {machine_kind} 块")
    unverified = False
    for name, code in machines.items():
        file_name = f"{_review_stem(name, machine_kind)}.review.md"
        review = load_review(reviews_dir / file_name)
        if review is None:
            pending = (f"缺少评审留档 reviews/{file_name}，"
                       f"先 --emit 生成材料、评审后 --name {name} --record 写入")
        else:
            if not review["body"].strip():
                return fail(f"评审门失败：{name} 缺少评审结论")
            recorded_hash = review.get("hash", "")
            if not re.fullmatch(r"[0-9a-f]{16}", recorded_hash):
                return fail(f"评审门失败：{name} 留档哈希格式无效")
            h = review_material(spec_text, spec_dir.name, name, code, generation,
                                inputs=inputs).fingerprint()
            if recorded_hash == h:
                blocking = [ln.strip() for ln in review["body"].splitlines()
                            if ln.strip().startswith(BLOCKING_PREFIX)]
                if blocking:
                    for ln in blocking:
                        print(f"  阻断项: {ln}", file=sys.stderr)
                    return fail(f"评审门失败：{name} 存在 {len(blocking)} 条未闭环阻断项")
                print(f"[PASS] 评审门 {name}（留档新鲜，哈希 {h}，无阻断项）")
                continue
            pending = f"{name} 留档哈希过期（当前 {h}，留档 {recorded_hash}），请重新 --emit 并评审"
        if not oracle:
            return fail(f"评审门失败：{pending}")
        print(f"[UNVERIFIED] ORACLE 评审门：{pending}", file=sys.stderr)
        unverified = True
    return spec_barrier.ORACLE_UNVERIFIED_RC if unverified else 0


def _generated_review_stem(path: pathlib.Path, suffix: str) -> str | None:
    """从评审工具写出的标题或留档元信息确认文件归属。"""
    if suffix == ".prompt.md":
        with path.open(encoding="utf-8") as source:
            title = source.readline().rstrip("\r\n")
        match = re.fullmatch(r"# 评审材料：(.+)（(Semantics|Oracle|(?:Oracle )?语义哈希 [0-9a-f]{16})）",
                             title)
        if match:
            generation = "ORACLE" if match[2].startswith("Oracle") else "SEMANTICS"
            return _review_stem(match[1], generation)
        return None
    review = load_review(path)
    if not review or not review.get("name") or "hash" not in review:
        return None
    generation = review.get("generation", "Semantics")
    if generation in ("Semantics", "Oracle"):
        return _review_stem(review["name"], generation.upper())
    return None


def _report_nested_reviews(reviews_dir: pathlib.Path) -> None:
    root = reviews_dir.resolve()
    directories = [root]
    while directories:
        directory = directories.pop()
        for path in sorted(directory.iterdir()):
            if path.is_symlink():
                continue
            if path.is_dir():
                if path.resolve() == path:
                    directories.append(path)
            elif directory != root and path.name.endswith((".review.md", ".prompt.md")) and path.is_file():
                print(f"[查看] reviews/{path.relative_to(root).as_posix()} 位于历史子目录，"
                      "请核对归属后清理。仍在使用的机器须改用单个文件名并重新评审留档")


def cmd_prune(spec_dir: pathlib.Path, reviews_dir: pathlib.Path, apply: bool = False) -> int:
    """盘点两代都已无主的评审文件，显式应用时才删除。"""
    if reviews_dir.is_symlink() or (reviews_dir.exists() and not reviews_dir.is_dir()):
        return fail(f"无法盘点评审文件，reviews/ 须为普通目录：{reviews_dir}")
    if reviews_dir.is_dir():
        _report_nested_reviews(reviews_dir)
    spec_text = (spec_dir / "spec.md").read_text(encoding="utf-8")
    document = scan(spec_text)
    if not document.visible_text.strip() or any(not fence.closed for fence in document.fences):
        return fail("规格正文为空或有未闭合围栏，无法判定退役机器")
    active = {
        spec_barrier._file_name_key(_review_stem(name, generation.upper()))
        for generation in ("Semantics", "Oracle")
        for name in machine_blocks(spec_text, generation)
    }
    # Markdown 容器可能吞掉模型标记。原文仍提到的名字留给人工核对。
    mentioned = {
        spec_barrier._file_name_key(_review_stem(name, kind))
        for kind, name in re.findall(r"<!--[ \t]*(SEMANTICS|ORACLE):(\S+)[ \t]+(?:BEGIN|END)\b",
                                     spec_text)
    }
    candidates = []
    if reviews_dir.is_dir():
        for path in sorted(reviews_dir.iterdir()):
            match = re.fullmatch(r"(.+)(\.(?:prompt|review)\.md)", path.name)
            if match is None:
                continue
            if path.is_symlink() or not path.is_file():
                continue
            key = spec_barrier._file_name_key(match[1])
            if key in active:
                continue
            if key in mentioned:
                print(f"[查看] reviews/{path.name} 正文仍出现同名模型标记")
                continue
            try:
                stem = _generated_review_stem(path, match[2])
            except UnicodeDecodeError:
                stem = None
            if stem == match[1]:
                candidates.append(path)
            else:
                print(f"[查看] reviews/{path.name} 无法确认归属")
    for path in candidates:
        if apply:
            path.unlink(missing_ok=True)
        label = "已清理" if apply else "可清理"
        print(f"[{label}] reviews/{path.name} 对应机器已退役或更名")
    print(f"[盘点] 无现行机器的评审文件 {len(candidates)} 份")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="core-spec 评审门（人工或 AI 辅助）")
    parser.add_argument("spec_dir")
    g = parser.add_mutually_exclusive_group(required=True)
    g.add_argument("--emit", action="store_true", help="生成评审材料")
    g.add_argument("--record", metavar="FINDINGS", help="核对 findings 首行的所审哈希并留档")
    g.add_argument("--check", action="store_true", help="门：校验留档新鲜且无阻断项")
    g.add_argument("--prune", action="store_true", help="盘点两代已退役机器的评审文件")
    parser.add_argument("--apply", action="store_true", help="与 --prune 同用，删除盘点确认归属的文件")
    parser.add_argument("--input-snapshot", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--model", default="", help="评审所用模型名（写入留档）")
    parser.add_argument("--name", default="", help="要写入留档的预言机名；多台时必填")
    parser.add_argument("--oracle", action="store_true",
                        help="评审 ORACLE 新代机器，留档名带 .oracle 段（默认评审 SEMANTICS）")
    args = parser.parse_args(argv)
    if args.apply and not args.prune:
        parser.error("--apply 仅用于 --prune")
    if args.input_snapshot and not args.check:
        parser.error("--input-snapshot 仅用于 --check")
    if args.prune and (args.oracle or args.name or args.model):
        parser.error("--prune 同时盘点两代，直接指定规格目录即可")

    spec_dir = (REPO_ROOT / args.spec_dir).resolve()
    reviews_dir = spec_dir / "reviews"
    if not (spec_dir / "spec.md").is_file():
        return fail(f"spec.md 不存在：{spec_dir / 'spec.md'}")

    try:
        if args.check:
            inputs = None
            if args.input_snapshot:
                snapshot = json.load(sys.stdin)
                if not isinstance(snapshot, dict) or any(
                    not pathlib.Path(path).is_absolute() or not isinstance(source, str)
                    for path, source in snapshot.items()
                ):
                    return fail("无效的评审输入快照，必须为绝对路径到文本的映射")
                inputs = spec_barrier.SpecInputs(snapshot=snapshot)
            return cmd_check(spec_dir, reviews_dir, args.oracle, inputs=inputs)
        if args.prune and not args.apply:
            return cmd_prune(spec_dir, reviews_dir)
        with spec_barrier.update_lock(spec_dir):
            if args.prune:
                return cmd_prune(spec_dir, reviews_dir, apply=True)
            if args.emit:
                return cmd_emit(spec_dir, reviews_dir, args.oracle)
            return cmd_record(spec_dir, reviews_dir, pathlib.Path(args.record), args.model, args.name,
                              args.oracle)
    except (OSError, ValueError, spec_barrier.CorespecImportError, spec_barrier.GateError) as exc:
        return fail(str(exc))


if __name__ == "__main__":
    sys.exit(main())
