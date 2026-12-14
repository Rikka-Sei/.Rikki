"""保留源码偏移的 core-spec Markdown 扫描器。"""
from __future__ import annotations

import re
from dataclasses import dataclass


_LINE = re.compile(r"[^\r\n]*(?:\r\n?|\n)|[^\r\n]+$")
_FENCE = re.compile(r"^( {0,3})(`{3,}|~{3,})(.*)$")
_MARKER = re.compile(
    r" {0,3}<!--[ \t]*(SEMANTICS|ORACLE|RENDERED|RENDERED-ORACLE):"
    r"(\S+)[ \t]+(BEGIN|END)[ \t]*-->[ \t]*"
)
_ATX = re.compile(r" {0,3}(#{1,6})(?:[ \t]+(.*)|$)")
_SETEXT = re.compile(r" {0,3}(=+|-+)[ \t]*")
_QUOTE = re.compile(r"^ {0,3}>[ \t]?")
_LIST_ITEM = re.compile(r"^( {0,3})([-+*]|[0-9]{1,9}[.)])(?:([ \t]+)|$)")
_THEMATIC_BREAK = re.compile(r" {0,3}(?:-(?:[ \t]*-){2,}|\*(?:[ \t]*\*){2,}|_(?:[ \t]*_){2,})[ \t]*")
_DIV = re.compile(r" {0,3}:{3,}(?:[ \t]*(\{.*\}|[\w-]+(?:\[.*\])?)(?:[ \t]+:{3,})?)?[ \t]*")
_ADMONITION = re.compile(r"( {0,3})(?:!!!|\?\?\?\+?)[ \t]+[\w-]+(?:[ \t]+.*)?")
_RAW_HTML = re.compile(r"^ {0,3}<(pre|script|style|textarea)(?=[ \t>/]|$)", re.I)
_HTML_BLOCK = re.compile(
    r"^ {0,3}</?(?:address|article|aside|base|basefont|blockquote|body|caption|center|"
    r"col|colgroup|dd|details|dialog|dir|div|dl|dt|fieldset|figcaption|figure|footer|"
    r"form|frame|frameset|h[1-6]|head|header|hr|html|iframe|legend|li|link|main|menu|"
    r"menuitem|nav|noframes|ol|optgroup|option|p|param|search|section|summary|table|"
    r"tbody|td|tfoot|th|thead|title|tr|track|ul)(?=[ \t>/]|$)", re.I
)
_HTML_TAG_NAME = r"[A-Za-z][A-Za-z0-9-]*"
_HTML_ATTRIBUTE = r"""[A-Za-z_:][A-Za-z0-9_.:-]*(?:[ \t]*=[ \t]*(?:[^ \t"'=<> `]+|"[^"]*"|'[^']*'))?"""
_HTML_TAG = re.compile(
    rf" {{0,3}}(?:<{_HTML_TAG_NAME}(?:[ \t]+{_HTML_ATTRIBUTE})*[ \t]*/?>"
    rf"|</{_HTML_TAG_NAME}[ \t]*>)[ \t]*"
)
_HTML_LITERAL_ENDS = (
    (re.compile(r"^ {0,3}<\?"), re.compile(r"\?>")),
    (re.compile(r"^ {0,3}<![A-Z]"), re.compile(r">")),
    (re.compile(r"^ {0,3}<!\[CDATA\["), re.compile(r"\]\]>")),
)
_HTML_UNTIL_BLANK = re.compile("")
_INLINE_TOKEN = re.compile(r"\\[!-/:-@\[-`{-~]|<!--|`+")
_YAML_KEY = re.compile(r"""[ \t]*(?:[\w.-]+|"[^"]+"|'[^']+')[ \t]*:(?:[ \t]|$)""")


@dataclass(frozen=True)
class Fence:
    info: str
    start: int
    end: int
    body_start: int
    body_end: int
    line: int
    closed: bool
    indent: int
    quote_depth: int
    list_indent: int

    @property
    def language(self) -> str:
        return self.info.split(maxsplit=1)[0] if self.info else ""

    def body(self, text: str) -> str:
        code = text[self.body_start:self.body_end]
        if not (self.indent or self.quote_depth or self.list_indent):
            return code
        lines = []
        for line in _LINE.finditer(code):
            _, prefix = _quote_prefix(line[0], self.quote_depth)
            body = line[0][prefix:]
            drop = min(self.list_indent + self.indent, len(body) - len(body.lstrip(" ")))
            lines.append(body[drop:])
        return "".join(lines)


@dataclass(frozen=True)
class Marker:
    kind: str
    name: str
    action: str
    start: int
    end: int
    line: int


@dataclass(frozen=True)
class Heading:
    level: int
    title: str
    start: int
    end: int
    line: int


@dataclass(frozen=True)
class MarkdownDocument:
    text: str
    visible_text: str
    uncommented_text: str
    fences: tuple[Fence, ...]
    nested_fences: tuple[Fence, ...]
    markers: tuple[Marker, ...]
    headings: tuple[Heading, ...]
    comments: tuple[tuple[int, int], ...]
    front_matter_end: int
    _nested_lines: tuple[tuple[int, int], ...]

    @property
    def header_end(self) -> int:
        return next((h.start for h in self.headings if h.level >= 2), len(self.text))

    @property
    def preamble_text(self) -> str:
        end = self.header_end
        parts = []
        cursor = 0
        for start, stop in self._nested_lines:
            if start >= end:
                break
            parts.extend((self.visible_text[cursor:start], _mask(self.visible_text[start:stop])))
            cursor = stop
        parts.append(self.visible_text[cursor:end])
        return "".join(parts)

    def section_span(self, level: int, title: str, *,
                     within: tuple[int, int] | None = None) -> tuple[int, int] | None:
        title = _heading_title(title)
        for index, heading in enumerate(self.headings):
            if heading.level != level or heading.title != title:
                continue
            if within is not None and not within[0] <= heading.start < within[1]:
                continue
            end = next((h.start for h in self.headings[index + 1:] if h.level <= level),
                       len(self.text))
            return heading.end, end
        return None

    def has_section_body(self, level: int, title: str, *,
                         within: tuple[int, int] | None = None) -> bool:
        span = self.section_span(level, title, within=within)
        return span is not None and self._has_section_body(span)

    def _has_section_body(self, span: tuple[int, int]) -> bool:
        start, end = span
        return bool(self.visible_text[start:end].strip()) or any(
            start <= fence.start and fence.end <= end and fence.closed
            and fence.body(self.text).strip() for fence in self.fences)

    def design_view_span(self) -> tuple[int, int] | None:
        """只在第一章正文中查找设计图景，兼容项目自定的第一章标题。"""
        first_section = next((heading for heading in self.headings
                              if heading.level == 2 and heading.title.startswith("1. ")), None)
        if first_section is None:
            return None
        span = self.section_span(2, first_section.title)
        return self.section_span(3, "1.0 设计图景", within=span)

    def has_design_view(self) -> bool:
        span = self.design_view_span()
        return span is not None and self._has_section_body(span)


@dataclass(frozen=True)
class _OpeningFence:
    marker: str
    info: str
    indent: int
    start: int
    body_start: int
    line: int
    container: tuple[int, int]
    in_div: bool

    @property
    def top_level(self) -> bool:
        return not self.in_div and self.container == (0, 0)

    def close(self, body_end: int, end: int, *, closed: bool) -> Fence:
        return Fence(self.info, self.start, end, self.body_start, body_end,
                     self.line, closed, self.indent, *self.container)


def _mask(text: str) -> str:
    return re.sub(r"[^\r\n]", " ", text)


def _front_matter_end(lines: list[re.Match[str]]) -> int:
    if not lines or lines[0][0].rstrip("\r\n") != "---":
        return 0
    first = next((line for line in lines[1:] if line[0].strip()), None)
    if first is None or not _YAML_KEY.match(first[0].rstrip("\r\n")):
        return 0
    return next((line.end() for line in lines[1:] if line[0].rstrip("\r\n") in ("---", "...")), 0)


def _quote_prefix(line: str, limit: int | None = None) -> tuple[int, int]:
    depth = offset = 0
    while depth != limit and (match := _QUOTE.match(line[offset:])):
        offset += match.end()
        depth += 1
    return depth, offset


def _fence_opener(line: str) -> re.Match[str] | None:
    match = _FENCE.match(line)
    if match and (match[2][0] == "~" or "`" not in match[3]):
        return match
    return None


def _heading_title(text: str) -> str:
    return re.sub(r"[ \t]+", " ", text.strip(" \t"))


def _strip_comments(line: str, offset: int, comment_start: int | None,
                    comments: list[tuple[int, int]]) -> tuple[str, int | None]:
    out = []
    cursor = 0
    while cursor < len(line):
        if comment_start is not None:
            closing = line.find("-->", cursor)
            if closing < 0:
                out.append(_mask(line[cursor:]))
                return "".join(out), comment_start
            end = closing + 3
            out.append(_mask(line[cursor:end]))
            comments.append((comment_start, offset + end))
            comment_start = None
            cursor = end
            continue
        token = _INLINE_TOKEN.search(line, cursor)
        if token is None:
            out.append(line[cursor:])
            break
        if token[0] == "<!--":
            comment_start = offset + token.start()
            out.append(line[cursor:token.start()])
            out.append(_mask(token[0]))
            cursor = token.end()
        elif token[0].startswith("`"):
            closing = next((m for m in re.finditer(r"`+", line[token.end():])
                            if len(m[0]) == len(token[0])), None)
            end = token.end() + closing.end() if closing else token.end()
            out.append(line[cursor:end])
            cursor = end
        else:
            out.append(line[cursor:token.end()])
            cursor = token.end()
    return "".join(out), comment_start


def scan(text: str) -> MarkdownDocument:
    """识别工具所需的顶层块、标题和注释，保留所有源码坐标。"""
    lines = list(_LINE.finditer(text))
    front_matter_end = _front_matter_end(lines)
    visible = []
    uncommented = []
    fences = []
    nested_fences = []
    markers = []
    headings = []
    comments = []
    nested_lines = []
    opening = None
    comment_start = None
    html_end = None
    container = (0, 0)
    list_indent = 0
    div_depth = 0
    previous_paragraph = None

    for number, source in enumerate(lines, start=1):
        raw = source[0].rstrip("\r\n")
        newline = source[0][len(raw):]
        masked = _mask(raw) + newline
        if source.start() < front_matter_end:
            visible.append(masked)
            uncommented.append(masked)
            continue
        # 围栏、HTML 和注释只在所属容器内解释。
        protected = opening is not None or html_end is not None or comment_start is not None
        depth, prefix = _quote_prefix(raw, container[0] if protected else None)
        if container[0] == 0 and list_indent and (not raw.strip() or raw.startswith(" " * list_indent)):
            depth, prefix = 0, 0
        if depth != container[0]:
            list_indent = 0
        body = raw[prefix:]
        indentation = len(body) - len(body.lstrip(" "))
        if body.strip() and indentation < list_indent:
            list_indent = 0
        new_container = (depth, list_indent)
        if new_container != container:
            if comment_start is not None:
                comments.append((comment_start, source.start()))
                comment_start = None
            html_end = None
        container = new_container
        inside = body[list_indent:] if list_indent and body.strip() else body

        if opening is not None:
            collection = fences if opening.top_level else nested_fences
            if opening.container != container:
                collection.append(opening.close(source.start(), source.start(), closed=False))
                opening = None
            else:
                closer = _FENCE.match(inside)
                if closer and closer[2].startswith(opening.marker) and not closer[3].strip(" \t"):
                    collection.append(opening.close(source.start(), source.end(), closed=True))
                    opening = None
                visible.append(masked)
                uncommented.append(source[0])
                continue

        if html_end is not None:
            closed = (not inside.strip() if html_end is _HTML_UNTIL_BLANK
                      else bool(html_end.search(inside)))
            if closed:
                html_end = None
            visible.append(masked)
            uncommented.append(source[0])
            continue

        if comment_start is None:
            if admonition := _ADMONITION.fullmatch(inside):
                if not list_indent:
                    list_indent = len(admonition[1]) + 4
                    container = (depth, list_indent)
            elif not _THEMATIC_BREAK.fullmatch(inside) and (item := _LIST_ITEM.match(inside)):
                # 四格以上的标记后空白属于列表项内的缩进代码。
                width = len(item[3].expandtabs(4)) if item[3] else 0
                if width and width <= 4:
                    start = list_indent + item.end()
                    inside = body[start:]
                else:
                    start = list_indent + item.end(2) + 1
                    inside = body[start:]
                if not list_indent:
                    list_indent = start
                    container = (depth, list_indent)
            if (container == (0, 0) and (div := _DIV.fullmatch(inside))
                    and (div_depth or div[1])):
                div_depth += 1 if div[1] else -1
                previous_paragraph = None
                visible.append(masked)
                uncommented.append(source[0])
                continue
            html_closer = next((end for start, end in _HTML_LITERAL_ENDS if start.match(inside)), None)
            if raw_html := _RAW_HTML.match(inside):
                html_closer = re.compile(r"</" + raw_html[1] + r"[ \t]*>", re.I)
            html_block = _HTML_BLOCK.match(inside)
            generic_tag = previous_paragraph is None and _HTML_TAG.fullmatch(inside)
            if html_closer or html_block or generic_tag:
                if html_closer is None:
                    html_end = _HTML_UNTIL_BLANK
                elif not html_closer.search(inside):
                    html_end = html_closer
                previous_paragraph = None
                visible.append(masked)
                uncommented.append(source[0])
                continue

            if opener := _fence_opener(inside):
                opening = _OpeningFence(opener[2], opener[3].strip(" \t"), len(opener[1]),
                                        source.start(), source.end(), number, container, bool(div_depth))
                previous_paragraph = None
                visible.append(masked)
                uncommented.append(source[0])
                continue
            if container == (0, 0) and not div_depth:
                if marker := _MARKER.fullmatch(raw):
                    markers.append(Marker(*marker.groups(), source.start(), source.end(), number))
            if inside.startswith(("    ", "\t")):
                previous_paragraph = None
                visible.append(masked)
                uncommented.append(source[0])
                continue

        line, comment_start = _strip_comments(raw, source.start(), comment_start, comments)
        visible.append(line + newline)
        uncommented.append(line + newline)

        if container != (0, 0) or div_depth:
            nested_lines.append(source.span())
            previous_paragraph = None
        elif not line.strip():
            previous_paragraph = None
        elif title := _ATX.fullmatch(line):
            body = _heading_title(re.sub(r"(?:^|[ \t]+)#+[ \t]*$", "", title[2] or ""))
            headings.append(Heading(len(title[1]), body, source.start(), source.end(), number))
            previous_paragraph = None
        elif (underline := _SETEXT.fullmatch(line)) and previous_paragraph:
            body, start, start_line = previous_paragraph
            level = 1 if underline[1].startswith("=") else 2
            headings.append(Heading(level, body, start, source.end(), start_line))
            previous_paragraph = None
        elif _THEMATIC_BREAK.fullmatch(line):
            previous_paragraph = None
        else:
            previous_paragraph = (_heading_title(line), source.start(), number)

    if opening is not None:
        collection = fences if opening.top_level else nested_fences
        collection.append(opening.close(len(text), len(text), closed=False))
    if comment_start is not None:
        comments.append((comment_start, len(text)))
    return MarkdownDocument(text, "".join(visible), "".join(uncommented), tuple(fences),
                            tuple(nested_fences), tuple(markers), tuple(headings),
                            tuple(comments), front_matter_end, tuple(nested_lines))


def fence_between(document: MarkdownDocument, begin: Marker, end: Marker,
                  language: str) -> Fence | None:
    """定位一对标记包裹的唯一闭合围栏。"""
    enclosed = [fence for fence in document.fences if begin.end <= fence.start < end.start]
    if len(enclosed) != 1:
        return None
    fence = enclosed[0]
    text = document.uncommented_text
    if (fence.language != language or not fence.closed or fence.end > end.start
            or text[begin.end:fence.start].strip() or text[fence.end:end.start].strip()):
        return None
    if any(begin.end <= marker.start < end.start for marker in document.markers):
        return None
    return fence


def marked_fences(document: MarkdownDocument, kind: str, language: str) -> dict[str, Fence]:
    """按同代标记配对，检查每个名字恰好对应一个指定语言的闭合围栏。"""
    found: dict[str, Fence] = {}
    begin = None
    for marker in document.markers:
        if marker.kind != kind:
            continue
        if marker.action == "BEGIN":
            if begin is not None:
                raise ValueError(f"{kind}:{begin.name} 第 {begin.line} 行 BEGIN 未闭合")
            if marker.name in found:
                raise ValueError(f"{kind}:{marker.name} 第 {marker.line} 行围栏重复")
            begin = marker
        else:
            if begin is None:
                raise ValueError(f"{kind}:{marker.name} 第 {marker.line} 行 END 先于 BEGIN")
            if begin.name != marker.name:
                raise ValueError(f"{kind} BEGIN({begin.name}) 与 END({marker.name}) 名称不符"
                                 f"（第 {begin.line}、{marker.line} 行）")
            fence = fence_between(document, begin, marker, language)
            if fence is None:
                display = "Mermaid" if language == "mermaid" else language
                raise ValueError(f"{kind}:{begin.name} 第 {begin.line} 行必须只包含一个"
                                 f"已闭合的 {display} 围栏")
            found[begin.name] = fence
            begin = None
    if begin is not None:
        raise ValueError(f"{kind}:{begin.name} 第 {begin.line} 行 BEGIN 未配对："
                         "围栏必须 BEGIN/END 闭合")
    return found
