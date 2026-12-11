#!/usr/bin/env python3
"""只读盘点所有 core spec 的正文版本与工具模板差异。"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import re

from spec_markdown import scan

TOOL_NAMES = ("audit_spec.py", "test_audit_spec.py", "barriers.py", "spec_markdown.py")
SPEC_ARTIFACTS = ("tools", "reviews", "traces", "issues", "history")
_VERSION_FIELD = re.compile(
    r"^ {0,3}\*\*版本(?:[:：]\*\*|\*\*[ \t]*[:：])[ \t]*(.*)$", re.MULTILINE
)
_VERSION_VALUE = re.compile(
    r"(\d+(?:\.\d+)*(?:-[A-Za-z0-9.-]+)?(?:\+[A-Za-z0-9.-]+)?)"
    r"(?:[ \t]*[（(][^）)\n]*[）)])?[ \t]*"
)
_STATUS_FIELD = re.compile(
    r"^ {0,3}\*\*状态(?:[:：]\*\*|\*\*[ \t]*[:：])[ \t]*(.*)$", re.MULTILINE
)
_STATUS_VALUE = re.compile(
    r"(Draft|Authoritative)(?:[ \t]*[（(][^）)\n]*[）)])?[ \t]*", re.IGNORECASE
)


def _metadata_field(header: str, field: re.Pattern, value: re.Pattern) -> str:
    candidates = field.findall(header)
    match = value.fullmatch(candidates[0]) if len(candidates) == 1 else None
    return match[1] if match else "unmarked"


def fingerprint(path: pathlib.Path) -> str | None:
    if not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12]


def _read_manifest(path: pathlib.Path, diagnostics: list[str]) -> tuple[bool, str, dict | None]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return False, "unmarked", None
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        diagnostics.append(f"无法读取 {path}: {exc}")
        return True, "invalid-manifest", None
    if not isinstance(data, dict):
        diagnostics.append(f"清单必须是 JSON 对象: {path}")
        return True, "invalid-manifest", None
    value = data.get("audit_baseline")
    baseline = value if isinstance(value, str) and value.strip() else "unmarked"
    return True, baseline, data


def audit_baseline(path: pathlib.Path) -> str:
    return _read_manifest(path, [])[1]


def _manifest_paths(manifest: dict, base: pathlib.Path, spec_file: pathlib.Path,
                    root: pathlib.Path, diagnostics: list[str]) -> tuple[dict[str, str], bool]:
    resolved = {}
    has_spec = False
    for key, expected in (("spec_file", spec_file), ("repo_root", root)):
        value = manifest.get(key)
        if not isinstance(value, str) or not value.strip():
            diagnostics.append(f"audit_manifest.json 的 {key} 缺失或无效")
            continue
        try:
            target = (base / value).resolve()
            resolved[key] = str(target)
            target_exists = target.is_file() if key == "spec_file" else target.is_dir()
            if key == "spec_file":
                has_spec = target_exists
            if not target_exists:
                diagnostics.append(f"清单的 {key} 目标不存在或类型不符: {target}")
            if target != expected.resolve():
                diagnostics.append(f"清单的 {key} 指向 {target}，与标准入口 {expected} 不同，请核对项目配置")
        except (OSError, RuntimeError, ValueError) as exc:
            diagnostics.append(f"无法检查清单的 {key}: {exc}")
    return resolved, has_spec


def _try_fingerprint(path: pathlib.Path, diagnostics: list[str]) -> tuple[str | None, bool]:
    try:
        return fingerprint(path), False
    except OSError as exc:
        diagnostics.append(f"无法读取工具指纹 {path}: {exc}")
        return None, True


def collect(root: pathlib.Path) -> list[dict]:
    root = root.resolve()
    specs_root = root / "docs" / "specs"
    templates = root / ".claude" / "skills" / "core-spec" / "templates" / "tools"
    if not root.is_dir():
        raise FileNotFoundError(f"项目目录不存在: {root}")
    try:
        specs = sorted(specs_root.iterdir())
    except FileNotFoundError:
        return []
    template_diagnostics: list[str] = []
    _, template_baseline, _ = _read_manifest(templates / "audit_manifest.json", template_diagnostics)
    template_hashes = {name: _try_fingerprint(templates / name, template_diagnostics) for name in TOOL_NAMES}
    rows = []
    for spec in specs:
        if not spec.is_dir():
            continue
        spec_file = spec / "spec.md"
        diagnostics = list(template_diagnostics)
        retained = []
        document = None
        spec_file_status = "present"
        try:
            document = scan(spec_file.read_text(encoding="utf-8"))
        except FileNotFoundError:
            retained = [name for name in SPEC_ARTIFACTS if (spec / name).exists() or (spec / name).is_symlink()]
            if not retained and not spec_file.is_symlink():
                continue
            spec_file_status = "missing"
            diagnostics.append(f"缺少标准入口 {spec_file}")
        except (OSError, UnicodeError) as exc:
            spec_file_status = "unreadable"
            diagnostics.append(f"无法读取 {spec_file}: {exc}")
        manifest_present, baseline, manifest = _read_manifest(spec / "tools" / "audit_manifest.json", diagnostics)
        manifest_paths, has_manifest_spec = {}, False
        if manifest is not None:
            manifest_paths, has_manifest_spec = _manifest_paths(manifest, spec / "tools", spec_file, root, diagnostics)
        header = document.preamble_text if document else ""
        row = {
            "name": spec.name,
            "spec_version": _metadata_field(header, _VERSION_FIELD, _VERSION_VALUE),
            "status": _metadata_field(header, _STATUS_FIELD, _STATUS_VALUE),
            "design_view": bool(document and document.has_design_view()),
            "spec_file_status": spec_file_status,
            "orphaned": spec_file_status == "missing" and not has_manifest_spec,
            "retained_dirs": retained,
            "manifest": manifest_present,
            "manifest_paths": manifest_paths,
            "audit_baseline": baseline,
            "template_audit_baseline": template_baseline,
            "diagnostics": diagnostics,
        }
        for name in TOOL_NAMES:
            local_hash, local_unreadable = _try_fingerprint(spec / "tools" / name, diagnostics)
            template_hash, template_unreadable = template_hashes[name]
            row[name] = ("unreadable" if local_unreadable else
                         "missing" if local_hash is None else
                         "template-unreadable" if template_unreadable else
                         "template-missing" if template_hash is None else
                         "same" if local_hash == template_hash else "different")
            row[f"{name}_hash"] = local_hash
            row[f"{name}_template_hash"] = template_hash
        rows.append(row)
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description="只读盘点全部 core spec 的业务版本和工具基线")
    parser.add_argument("--root", type=pathlib.Path,
                        default=pathlib.Path(__file__).resolve().parents[4],
                        help="项目根目录；默认当前 skill 所在项目")
    parser.add_argument("--json", action="store_true", help="输出供后续处理的 JSON")
    args = parser.parse_args()
    try:
        rows = collect(args.root.resolve())
    except (OSError, UnicodeError) as exc:
        parser.exit(1, f"[FAIL] {exc}\n")
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        print(f"[INVENTORY] {len(rows)} 条 core-spec 盘点记录。same 表示字节相同，different 表示有内容差异。")
        for row in rows:
            tools = ", ".join(f"{name}={row[name]}" for name in TOOL_NAMES)
            design = "有" if row["design_view"] else "缺"
            if row["spec_file_status"] != "present":
                design = "未检查"
            print(f"{row['name']}: 版本={row['spec_version']} 状态={row['status']} "
                  f"设计图={design} manifest={'有' if row['manifest'] else '缺'} "
                  f"审计基线={row['audit_baseline']} 模板基线={row['template_audit_baseline']} {tools}")
            if row["orphaned"]:
                dirs = ", ".join(row["retained_dirs"])
                print(f"  [残留] 规格入口缺失，目录仍在{f'：{dirs}' if dirs else ''}")
            for diagnostic in row["diagnostics"]:
                print(f"  [检查] {diagnostic}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
