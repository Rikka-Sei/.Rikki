#!/usr/bin/env python3
"""core-spec 评审门（skill 共享工具）——人工或 AI 辅助判断。

定位：嵌入语义与标签的**正确性**无法机械判定（门只能保证齐全与自洽）；
语义质量由人工或 AI 辅助评审判定；AI 可协助编写正文，但**不进入
确定性执行路径**——评审产出留档，门只做确定性校验（评审是否新鲜、是否
有未闭环的阻断项）。

与 AI 的配合方式（可选、外部进行）：
  1. --emit    生成评审材料（设计图、嵌入语义、标签、传递依赖、检查清单）
  2. 由 AI 或人工依该材料评审，findings 首行保留材料中的 hash: <哈希>，后续写结论
  3. --record <findings>   核对所审哈希，写入非空评审结论
  4. --check   核对留档结论、当前哈希及未闭环 BLOCKING 项

设计图、语义、标签或传递依赖变更后，需评审新材料。旧版哈希留档也须重新评审。

用法：
  python spec_review.py <spec-dir> --emit
  python spec_review.py <spec-dir> --record findings.md [--model <名>]
  python spec_review.py <spec-dir> --check
  python spec_review.py <spec-dir> --oracle --emit|--check|--record …   # 新代 ORACLE 机器

新代（``--oracle``）使用 ORACLE 模型、标签、错误身份映射和同代依赖。
留档名带 ``.oracle`` 段（``reviews/<name>.oracle.prompt.md`` / ``<name>.oracle.review.md``）。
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

import spec_barrier

REPO_ROOT = spec_barrier.REPO_ROOT
BLOCKING_PREFIX = "BLOCKING:"
REVIEW_HASH_VERSION = 2


def fail(msg: str) -> int:
    print(f"[FAIL] {msg}", file=sys.stderr)
    return 1


def machine_blocks(spec_text: str, generation: str) -> dict[str, str]:
    if generation == "Oracle":
        return dict(spec_barrier.extract_oracles(spec_text))
    blocks = spec_barrier.extract_semantics(spec_text)
    machines = dict(blocks)
    if len(machines) != len(blocks):
        raise ValueError("SEMANTICS 机器名重复，无法关联单台机器的评审留档")
    return machines


_MARKDOWN_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_MARKDOWN_SECTION = re.compile(r"^ {0,3}#{1,3}(?:[ \t]|$)")
_DESIGN_HEADING = re.compile(r"^ {0,3}###[ \t]+1\.0[ \t]+设计图景[ \t]*$")


def design_view(spec_text: str) -> str:
    """按围栏外的标题定位设计章节，保留该章节的原文。"""
    offset = 0
    start = None
    fence = ""
    for line in spec_text.splitlines(keepends=True):
        text = line.rstrip("\r\n")
        marker = _MARKDOWN_FENCE.match(text)
        if fence:
            if marker and marker[1].startswith(fence) and not marker[2].strip(" \t"):
                fence = ""
        elif marker and (marker[1][0] == "~" or "`" not in marker[2]):
            fence = marker[1]
        elif start is not None and _MARKDOWN_SECTION.match(text):
            return spec_text[start:offset]
        elif start is None and _DESIGN_HEADING.match(text):
            start = offset + len(line)
        offset += len(line)
    return spec_text[start:] if start is not None else ""


@dataclasses.dataclass
class ReviewMaterial:
    name: str
    generation: str
    design: str
    model: str
    labels: dict[str, list[tuple[str, str]]]
    errmap: list[tuple[str, str]]
    imports: list[tuple[str, str]]

    def fingerprint(self) -> str:
        payload = json.dumps([REVIEW_HASH_VERSION, dataclasses.asdict(self)], sort_keys=True)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def review_material(spec_text: str, spec_name: str, name: str, code: str,
                    generation: str) -> ReviewMaterial:
    stack = (f"{spec_name}/{name}",) if spec_name else ()
    _, imports = spec_barrier.resolve_corespec_imports(
        code, stack=stack, module_name=generation)
    if generation == "Oracle":
        labels = spec_barrier.extract_oracle_labels(spec_text, name)
        errmap = spec_barrier.extract_errmap(spec_text, name)
    else:
        labels = spec_barrier.extract_labels(spec_text, name)
        errmap = []
    return ReviewMaterial(name, generation, design_view(spec_text), code, labels, errmap, imports)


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
    suffix = ".oracle" if oracle else ""
    machines = machine_blocks(spec_text, generation)
    if not machines:
        return fail(f"{spec_md} 无 {machine_kind} 块")
    for name, code in machines.items():
        material = review_material(spec_text, spec_dir.name, name, code, generation)
        h = material.fingerprint()
        out = reviews_dir / f"{name}{suffix}.prompt.md"
        body = [f"# 评审材料：{name}（{generation}）", ""]
        if material.design.strip():
            longest_run = max((len(run) for run in re.findall(r"`+", material.design)), default=0)
            fence = "`" * max(3, longest_run + 1)
            body += ["## 待评审的设计图景", "", f"{fence}text", material.design.rstrip("\n"), fence, ""]
        else:
            body += ["## 设计图景缺失（存量规格待迁移；不得据此宣称 G0 通过）", ""]
        body += ["## 待评审的嵌入语义", "", "```haskell", material.model.rstrip("\n"), "```", ""]
        if material.imports:
            body += ["## 编译使用的直接和传递依赖", ""]
            for alias, module_code in material.imports:
                body += [f"### {alias}", "", "```haskell", module_code.rstrip("\n"), "```", ""]
        body += ["## 待评审的标签", ""]
        label_lines = [f"{kind} {token} = {label}"
                       for kind, entries in material.labels.items()
                       for token, label in entries]
        if label_lines:
            body += ["```", *label_lines, "```", ""]
        else:
            body += ["（无标签）", ""]
        if oracle:
            body += ["## 待评审的原始错误身份映射（ORACLE-ERRMAP）", ""]
            if material.errmap:
                body += ["```", *(f"raw {raw} = {err}" for raw, err in material.errmap), "```", ""]
            else:
                body += ["（无 ERRMAP 块；驱动未收录的原始身份即 unmapped-error）", ""]
        checklist = [
            "## 评审清单", "",
            "1. 这台机器是预言机：它判定观察是否合法，还是在规定实现必须调用的函数？后者记阻断。",
            "2. 每个 state/event 的中文标签是否与该名字在语义中的角色一致（不误导）？",
            "3. 每条 note 陈述的性质是否被嵌入语义支持（给出反例即不成立）？",
            "4. 是否有语义中存在的关键行为未被标注、或被标注了语义不存在的行为？",
            "5. 图上每条可达路径的后继是否与语义一致？逐事件核对标签和每条可达迁移（含失败观察）；冲突写 BLOCKING。",
            "6. 标签是否与 spec 正文行为条款冲突？无设计图时明确记为迁移债务，不得声称 G0 已通过。",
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
    suffix = ".oracle" if oracle else ""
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
    out = reviews_dir / f"{name}{suffix}.review.md"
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


def cmd_check(spec_dir: pathlib.Path, reviews_dir: pathlib.Path, oracle: bool = False) -> int:
    spec_md = spec_dir / "spec.md"
    spec_text = spec_md.read_text(encoding="utf-8")
    generation = "Oracle" if oracle else "Semantics"
    machine_kind = "ORACLE" if oracle else "SEMANTICS"
    suffix = ".oracle" if oracle else ""
    machines = machine_blocks(spec_text, generation)
    if not machines:
        return fail(f"{spec_md} 无 {machine_kind} 块")
    unverified = False
    for name, code in machines.items():
        review = load_review(reviews_dir / f"{name}{suffix}.review.md")
        if review is None:
            pending = (f"缺少评审留档 reviews/{name}{suffix}.review.md，"
                       f"先 --emit 生成材料、评审后 --name {name} --record 写入")
        else:
            if not review["body"].strip():
                return fail(f"评审门失败：{name} 缺少评审结论")
            recorded_hash = review.get("hash", "")
            if not re.fullmatch(r"[0-9a-f]{16}", recorded_hash):
                return fail(f"评审门失败：{name} 留档哈希格式无效")
            h = review_material(spec_text, spec_dir.name, name, code, generation).fingerprint()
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="core-spec 评审门（人工或 AI 辅助）")
    parser.add_argument("spec_dir")
    g = parser.add_mutually_exclusive_group(required=True)
    g.add_argument("--emit", action="store_true", help="生成评审材料")
    g.add_argument("--record", metavar="FINDINGS", help="核对 findings 首行的所审哈希并留档")
    g.add_argument("--check", action="store_true", help="门：校验留档新鲜且无阻断项")
    parser.add_argument("--model", default="", help="评审所用模型名（写入留档）")
    parser.add_argument("--name", default="", help="要写入留档的预言机名；多台时必填")
    parser.add_argument("--oracle", action="store_true",
                        help="评审 ORACLE 新代机器，留档名带 .oracle 段（默认评审 SEMANTICS）")
    args = parser.parse_args(argv)

    spec_dir = (REPO_ROOT / args.spec_dir).resolve()
    reviews_dir = spec_dir / "reviews"
    if not (spec_dir / "spec.md").is_file():
        return fail(f"spec.md 不存在：{spec_dir / 'spec.md'}")

    try:
        if args.emit:
            return cmd_emit(spec_dir, reviews_dir, args.oracle)
        if args.check:
            return cmd_check(spec_dir, reviews_dir, args.oracle)
        return cmd_record(spec_dir, reviews_dir, pathlib.Path(args.record), args.model, args.name,
                          args.oracle)
    except (OSError, ValueError, spec_barrier.CorespecImportError) as exc:
        return fail(str(exc))


if __name__ == "__main__":
    sys.exit(main())
