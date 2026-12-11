"""共享工具复用可随规格独立复制的 Markdown 扫描器。"""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys

_source = Path(__file__).resolve().parents[1] / "templates" / "tools" / "spec_markdown.py"
_spec = spec_from_file_location("_core_spec_template_markdown", _source)
assert _spec is not None and _spec.loader is not None
_module = module_from_spec(_spec)
sys.modules[_spec.name] = _module
_spec.loader.exec_module(_module)

Fence = _module.Fence
MarkdownDocument = _module.MarkdownDocument
Marker = _module.Marker
fence_between = _module.fence_between
marked_fences = _module.marked_fences
scan = _module.scan
