"""Fill explicit fields in a DOCX on the local device."""
from __future__ import annotations

import io
import json
import posixpath
import re
import stat
import unicodedata
from dataclasses import dataclass
from urllib.parse import urlsplit
from xml.dom import Node, minidom
from xml.parsers import expat
from zipfile import BadZipFile, ZipFile

from .word_structures import normalize_repeat_value


MAX_DOCX_BYTES = 8 * 1024 * 1024
MAX_WORD_FIELDS = 150
MAX_WORD_FIELD_NAME = 96
MAX_WORD_VALUE = 20_000
MAX_WORD_VALUES = 220_000
_MAX_PACKAGE_BYTES = 80 * 1024 * 1024
_MAX_XML_BYTES = 8 * 1024 * 1024
_MAX_RENDERED_CHARS = 2_000_000
_WORD_NS = {
    "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "http://purl.oclc.org/ooxml/wordprocessingml/main",
}
_OPC_TYPES = "http://schemas.openxmlformats.org/package/2006/content-types"
_OPC_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
_XML_NS = "http://www.w3.org/XML/1998/namespace"
_DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
_SLOT = re.compile(r"(?<!\{)\{\{([^{}\r\n]{1,128})\}\}(?!\})")
_HEADER_FOOTER = re.compile(r"word/(?:header|footer)[^/]*\.xml")
_ACTIVE_FIELD = re.compile(r"^\s*(?:DDEAUTO|DDE|INCLUDETEXT|INCLUDEPICTURE|LINK|DATABASE|MACROBUTTON)\b", re.I)
_INVALID_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
_TEXT = (Node.TEXT_NODE, Node.CDATA_SECTION_NODE)
_WORD_2010 = "http://schemas.microsoft.com/office/word/2010/wordml"
_SCOPED_FIELDS = {"rows", "list", "item"}
_NONREPEATABLE = {
    "bookmarkStart", "bookmarkEnd", "drawing", "pict", "object", "fldSimple", "fldChar", "instrText",
    "commentRangeStart", "commentRangeEnd", "commentReference", "sdt", "customXml",
    "ins", "del", "moveFrom", "moveTo", "footnoteReference", "endnoteReference", "sectPr",
}


def valid_field_name(name):
    """Check that a field has a short, printable and stable identifier."""
    return (isinstance(name, str) and 1 <= len(name) <= MAX_WORD_FIELD_NAME
            and name == name.strip() and any(char.isalnum() for char in name)
            and all(char.isalnum() or char in " _-.()/（）"
                    or unicodedata.category(char) in {"Mn", "Mc"} for char in name))


def _parse_xml(data):
    # Reject declarations regardless of the XML encoding before building the DOM.
    if len(data) > _MAX_XML_BYTES:
        raise ValueError("Word 模板的 XML 部件过大。")
    parser = expat.ParserCreate()
    depth = count = 0

    def start(name, attrs):
        nonlocal depth, count
        depth += 1
        count += 1
        if depth > 128 or count > 180_000:
            raise ValueError("Word 模板的 XML 结构过于复杂。")

    def stop(name):
        nonlocal depth
        depth -= 1

    def no_dtd(*args):
        raise ValueError("Word 模板含不支持的 XML 文档类型声明。")

    parser.StartElementHandler = start
    parser.EndElementHandler = stop
    parser.StartDoctypeDeclHandler = no_dtd
    try:
        parser.Parse(data, True)
        return minidom.parseString(data)
    except (expat.ExpatError, LookupError, UnicodeError) as error:
        raise ValueError("Word 模板包含损坏的 XML。") from error


def _manifest(package):
    info = package.infolist()
    if len(info) > 2048 or sum(item.file_size for item in info) > _MAX_PACKAGE_BYTES:
        raise ValueError("Word 模板解压后过大。")
    names = set()
    for item in info:
        name = item.filename.rstrip("/")
        folded = name.casefold()
        if (folded in names or any(part in {"", ".", ".."} for part in name.split("/"))
                or "\\" in name or ":" in name or item.orig_filename != item.filename
                or stat.S_ISLNK(item.external_attr >> 16) or item.flag_bits & 1):
            raise ValueError("Word 模板包含不受支持的压缩包部件。")
        names.add(folded)
        if ("vbaproject" in folded or folded.startswith(
                ("word/embeddings", "word/activex", "_xmlsignatures"))):
            raise ValueError("请使用不含宏、嵌入对象或数字签名的 DOCX 模板。")
    required = {"[Content_Types].xml", "_rels/.rels", "word/document.xml"}
    if not required.issubset(package.namelist()):
        raise ValueError("文件不是有效的 DOCX 模板。")
    with _parse_xml(package.read("[Content_Types].xml")) as dom:
        root = dom.documentElement
        if root.namespaceURI != _OPC_TYPES or root.localName != "Types":
            raise ValueError("文件不是有效的 DOCX 模板。")
        has_document = False
        for node in root.childNodes:
            if node.nodeType != Node.ELEMENT_NODE:
                continue
            mime = node.getAttribute("ContentType")
            if any(token in mime.lower() for token in ("macroenabled", "vbaproject", "activex", "oleobject")):
                raise ValueError("请使用不含宏或嵌入对象的 DOCX 模板。")
            if node.getAttribute("PartName") == "/word/document.xml" and mime == _DOCX_TYPE:
                has_document = True
        if not has_document:
            raise ValueError("请选择普通 DOCX 文档作为模板。")

    main_relationship = False
    part_names = {"word/document.xml"}
    for name in package.namelist():
        if not name.endswith(".rels"):
            continue
        with _parse_xml(package.read(name)) as dom:
            root = dom.documentElement
            if root.namespaceURI != _OPC_REL or root.localName != "Relationships":
                raise ValueError("Word 模板的部件关系无效。")
            for rel in root.getElementsByTagNameNS(_OPC_REL, "Relationship"):
                kind = rel.getAttribute("Type").rsplit("/", 1)[-1]
                target = rel.getAttribute("Target")
                mode = rel.getAttribute("TargetMode") or "Internal"
                scheme = urlsplit(target).scheme.lower()
                if mode != "Internal" or scheme or target.startswith(("//", "\\")):
                    if mode != "External" or kind != "hyperlink" or scheme not in {"http", "https", "mailto"}:
                        raise ValueError("Word 模板包含外部资源。请先将图片或链接对象保存到文档。")
                    continue
                if name == "_rels/.rels" and kind == "officeDocument":
                    main_relationship = target.lstrip("/") == "word/document.xml"
                if name == "word/_rels/document.xml.rels" and kind in {"header", "footer"}:
                    part = target.lstrip("/") if target.startswith("/") else posixpath.normpath("word/" + target)
                    if part not in package.namelist() or not part.startswith("word/") or not part.endswith(".xml"):
                        raise ValueError("Word 模板的页眉或页脚部件无效。")
                    part_names.add(part)
    if not main_relationship:
        raise ValueError("未找到 Word 模板的正文部件。")
    # Also cover standard page parts left unused by a section change in Word.
    part_names.update(name for name in package.namelist() if _HEADER_FOOTER.fullmatch(name))
    return ["word/document.xml", *sorted(part_names - {"word/document.xml"})]


def _local(node, ns):
    return node.localName if node and node.nodeType == Node.ELEMENT_NODE and node.namespaceURI == ns else ""


def _texts(node):
    return "".join(child.data for child in node.childNodes if child.nodeType in _TEXT)


@dataclass
class _Occurrence:
    name: str
    spans: list[tuple[minidom.Element, int, int]]
    control: minidom.Element | None = None


def _text_groups(root, ns, controls):
    group = []
    groups = []
    field_depth = 0

    def end_group():
        if group:
            groups.append(group.copy())
            group.clear()

    def walk(node):
        nonlocal field_depth
        for child in node.childNodes:
            if child.nodeType != Node.ELEMENT_NODE:
                continue
            kind = _local(child, ns)
            if kind == "fldChar":
                end_group()
                field_type = child.getAttributeNS(ns, "fldCharType")
                if field_type == "begin":
                    field_depth += 1
                elif field_type == "end":
                    field_depth = max(0, field_depth - 1)
                continue
            if child in controls or kind in {
                "p", "del", "moveFrom", "fldSimple", "instrText", "delText", "br", "cr", "tab",
                "drawing", "pict", "object", "sym", "noBreakHyphen", "softHyphen",
            }:
                end_group()
                continue
            if kind == "t" and _local(child.parentNode, ns) == "r":
                if not field_depth:
                    group.append(child)
            else:
                walk(child)

    walk(root)
    end_group()
    return groups


def _scoped_name(name):
    prefix, separator, name = name.partition(":")
    prefix, name = prefix.strip(), name.strip()
    return (prefix, name) if separator and prefix in _SCOPED_FIELDS and valid_field_name(name) else None


def _slots(group, allow_dynamic=False):
    chunks = [_texts(node) for node in group]
    start = index = 0
    for match in _SLOT.finditer("".join(chunks)):
        name = match[1].strip()
        scoped = _scoped_name(name) if allow_dynamic else None
        if scoped:
            name = ":".join(scoped)
        elif not valid_field_name(name):
            if allow_dynamic and ":" in name and name.split(":", 1)[0].strip() in _SCOPED_FIELDS:
                raise ValueError("动态字段标记需要有效名称。")
            continue
        while start + len(chunks[index]) <= match.start():
            start += len(chunks[index])
            index += 1
        spans = []
        part = index
        offset = start
        while offset < match.end():
            end = offset + len(chunks[part])
            if end > max(offset, match.start()):
                spans.append((group[part], max(0, match.start() - offset), min(end, match.end()) - offset))
            part += 1
            offset = end
        yield _Occurrence(name, spans)


def _controls(dom, ns):
    found = {}
    controls = dom.getElementsByTagNameNS(ns, "sdt")
    for control in controls:
        props = next((node for node in control.childNodes if _local(node, ns) == "sdtPr"), None)
        if props is None:
            continue
        tag = next((node.getAttributeNS(ns, "val") for node in props.childNodes if _local(node, ns) == "tag"), "")
        if not tag.startswith("formalex:"):
            continue
        name = tag[len("formalex:"):].strip()
        blocked = {"dataBinding", "date", "comboBox", "dropDownList", "picture", "citation", "docPartList",
                   "docPartObj", "repeatingSection", "repeatingSectionItem", "checkbox"}
        if not valid_field_name(name) or any(
                getattr(child, "localName", "") in blocked for child in props.childNodes):
            raise ValueError("formalex: 标签需要有效字段名和普通文本内容控件。")
        content = next((node for node in control.childNodes if _local(node, ns) == "sdtContent"), None)
        if content is None or content.getElementsByTagNameNS(ns, "sdt"):
            raise ValueError("模板内容控件需要单段文本，且不能嵌套。")
        paragraphs = content.getElementsByTagNameNS(ns, "p")
        groups = _text_groups(paragraphs[0] if len(paragraphs) == 1 else content, ns, ())
        if len(paragraphs) > 1 or len(groups) != 1 or not any(_texts(node) for node in groups[0]):
            raise ValueError("模板内容控件需保留一段有样式的示例文字。")
        found[control] = _Occurrence(name, [(node, 0, len(_texts(node))) for node in groups[0]], props)
    return found


def _check_fields(dom, ns):
    commands = []
    nested = []
    for node in dom.getElementsByTagName("*"):
        kind = _local(node, ns)
        if kind == "altChunk":
            raise ValueError("Word 模板包含需要重新导入的外部内容。请先用 Word 将它转换为正文。")
        if kind == "fldSimple":
            commands.append(node.getAttributeNS(ns, "instr"))
        elif kind == "fldChar":
            action = node.getAttributeNS(ns, "fldCharType")
            if action == "begin":
                nested.append([])
            elif action in {"separate", "end"} and nested:
                if nested[-1] is not None:
                    commands.append("".join(nested[-1]))
                if action == "separate":
                    nested[-1] = None
                else:
                    nested.pop()
        elif kind == "instrText":
            instruction = _texts(node)
            if nested and nested[-1] is not None:
                nested[-1].append(instruction)
            elif not nested:
                commands.append(instruction)
    commands.extend("".join(group) for group in nested if group is not None)
    if any(_ACTIVE_FIELD.match(command) for command in commands):
        raise ValueError("Word 模板包含外部数据字段。请替换为普通文本。")


def _occurrences(dom, *, allow_dynamic=False):
    root = dom.documentElement
    ns = root.namespaceURI
    if ns not in _WORD_NS or root.localName not in {"document", "hdr", "ftr"}:
        raise ValueError("Word 模板的文档部件无效。")
    _check_fields(dom, ns)
    controls = _controls(dom, ns)
    found = list(controls.values())
    for paragraph in dom.getElementsByTagNameNS(ns, "p"):
        parent = paragraph.parentNode
        while parent != root and parent not in controls and _local(parent, ns) not in {"del", "moveFrom"}:
            parent = parent.parentNode
        if parent != root:
            continue
        for group in _text_groups(paragraph, ns, controls):
            found.extend(_slots(group, allow_dynamic))
            if len(found) > 4000:
                raise ValueError("Word 模板中的字段位置过多。")
    order = {node: index for index, node in enumerate(dom.getElementsByTagNameNS(ns, "t"))}
    return sorted(found, key=lambda row: (order[row.spans[0][0]], row.spans[0][1]))


def _set_node_text(node, value):
    for child in list(node.childNodes):
        if child.nodeType in _TEXT:
            node.removeChild(child).unlink()
    if value:
        node.appendChild(node.ownerDocument.createTextNode(value))
    if value[:1].isspace() or value[-1:].isspace():
        node.setAttributeNS(_XML_NS, "xml:space", "preserve")


@dataclass
class _Repeat:
    marker: str
    prototypes: list
    rows: list
    field: dict


def _child(node, ns, name):
    if node is None:
        return None
    return next((child for child in node.childNodes if _local(child, ns) == name), None)


def _scope(node, ns, kind):
    expected = "tr" if kind == "rows" else "p"
    while node and _local(node, ns) != expected:
        node = node.parentNode
    if not node or (kind == "rows" and _local(node.parentNode, ns) != "tbl"):
        raise ValueError("表格标记必须位于 Word 的实有表格行。")
    return node


def _numbering_info(node, ns):
    props = _child(_child(node, ns, "pPr"), ns, "numPr")
    level = _child(props, ns, "ilvl")
    number = _child(props, ns, "numId")
    try:
        level = int(level.getAttributeNS(ns, "val")) if level else 0
        number = int(number.getAttributeNS(ns, "val")) if number else 0
    except ValueError:
        level, number = -1, 0
    if not 0 <= level <= 8 or number <= 0:
        raise ValueError("列表模板示例必须在 Word 中设置为实际编号或项目符号列表。")
    return level, number


def _next_element(node):
    following = node.nextSibling
    while following and following.nodeType != Node.ELEMENT_NODE:
        following = following.nextSibling
    return following


def _merges_continue(node, ns):
    return any(merge.getAttributeNS(ns, "val") in {"", "continue"}
               for merge in node.getElementsByTagNameNS(ns, "vMerge"))


def _repeat_prototypes(repeat, ns):
    for node in repeat.prototypes:
        if any(_local(child, ns) in _NONREPEATABLE for child in node.getElementsByTagName("*")):
            raise ValueError("动态示例行或列表含批注、修订、图片、书签、字段或嵌套控件，请移出重复范围。")
    if repeat.field["kind"] == "rows":
        if any(node.getElementsByTagNameNS(ns, "vMerge") for node in repeat.prototypes):
            following = _next_element(repeat.prototypes[-1])
            if _merges_continue(repeat.prototypes[0], ns) or (
                _local(following, ns) == "tr" and _merges_continue(following, ns)
            ):
                raise ValueError("垂直合并单元格的全部行须放在连续的同名动态示例范围内。")
    else:
        pairs = [_numbering_info(node, ns) for node in repeat.prototypes]
        levels = [level for level, _ in pairs]
        if levels != list(range(len(pairs))) or len({number for _, number in pairs}) != 1:
            raise ValueError("同名动态列表示例必须连续，使用同一编号，并从第 0 层依次设置各层。")
        repeat.field["levels"] = levels


def _template_layout(rows, ns):
    """Build scoped repeat regions without changing the original Word XML."""
    starts = {}
    for row in rows:
        scoped = _scoped_name(row.name)
        if scoped and scoped[0] != "item":
            kind, field = scoped
            node = _scope(row.spans[0][0], ns, kind)
            if node in starts:
                raise ValueError("一个动态示例行或列表项只能有一个重复标记。")
            starts[node] = (kind, field, row.name)
    groups, belongs = [], {}
    for node, (kind, field, marker) in starts.items():
        parent = node.parentNode
        while parent:
            if parent in starts:
                raise ValueError("表格和列表的多个重复范围不能嵌套。")
            parent = parent.parentNode
        group = groups[-1] if groups else None
        if not group or group.marker != marker or _next_element(group.prototypes[-1]) is not node:
            group = _Repeat(marker, [], [], {"key": field, "kind": kind})
            groups.append(group)
        group.prototypes.append(node)
        group.rows.append([])
        belongs[node] = (group, len(group.prototypes) - 1)
    for group in groups:
        _repeat_prototypes(group, ns)

    scalar = []
    occurrence_fields = []
    for row in rows:
        scoped = _scoped_name(row.name)
        parent = row.spans[0][0].parentNode
        while parent and parent not in belongs:
            parent = parent.parentNode
        if parent:
            group, prototype = belongs[parent]
            group.rows[prototype].append(row)
            if scoped and scoped[0] != "item":
                occurrence_fields.append(group.field)
        elif scoped:
            raise ValueError("item: 标记必须在同一动态表格或列表示例范围中。")
        else:
            scalar.append(row)
        if not scoped:
            occurrence_fields.append({"key": row.name, "kind": "short"})

    for group in groups:
        columns = list(dict.fromkeys(row.name.removeprefix("item:") for rows in group.rows for row in rows
                                    if row.name.startswith("item:")))
        if group.field["kind"] == "rows":
            if not columns or len(columns) > 48:
                raise ValueError("动态表格需要 1 至 48 个 item:列名 标记。")
            group.field["columns"] = columns
        elif not all([row.name for row in prototype if row.name.startswith("item:")] == ["item:text"]
                     for prototype in group.rows):
            raise ValueError("动态列表的每层需要一个 {{item:text}} 标记。")
    return occurrence_fields, scalar, groups


def _clone_text(node, value):
    chunks = re.split(r"([\n\t])", value)
    _set_node_text(node, chunks[0])
    parent = node.parentNode
    tail = node.nextSibling
    for index, chunk in enumerate(chunks[1:], 1):
        if index % 2:
            prefix = (parent.prefix + ":") if parent.prefix else ""
            kind = "br" if chunk == "\n" else "tab"
            child = node.ownerDocument.createElementNS(node.namespaceURI, prefix + kind)
        elif chunk:
            child = node.cloneNode(False)
            _set_node_text(child, chunk)
        else:
            continue
        parent.insertBefore(child, tail)


def _render_prototype(node, rows, item, values, marker):
    with node.cloneNode(True) as clone:
        original = node.getElementsByTagName("*")
        cloned = clone.getElementsByTagName("*")
        mapping = dict(zip(original, cloned))
        for element in [clone, *cloned]:
            for name in ("paraId", "textId"):
                if element.hasAttributeNS(_WORD_2010, name):
                    element.removeAttributeNS(_WORD_2010, name)

        def resolve(row):
            if row.name == marker:
                return ""
            if row.name.startswith("item:"):
                return item[row.name.removeprefix("item:")]
            return values[row.name]

        patches, _ = _patch_values(rows, resolve)
        for element, value in patches.items():
            _clone_text(mapping[element], value)
        return clone.toxml()


def _list_rows(items, depth=0):
    for item in items:
        yield depth, item
        yield from _list_rows(item.get("children", ()), depth + 1)


def _repeat_edits(groups, values):
    changes = {}
    rendered = 0
    for group in groups:
        field = group.field
        value = normalize_repeat_value(field, values[field["key"]])
        items = json.loads(value) if value else []
        if field["kind"] == "rows":
            indexed = ((i, item) for item in items for i in range(len(group.prototypes)))
        else:
            indexed = _list_rows(items)
        fragments = []
        for number, item in indexed:
            part = _render_prototype(group.prototypes[number], group.rows[number], item, values, group.marker)
            rendered += len(part)
            if rendered > _MAX_RENDERED_CHARS:
                raise ValueError("动态表格和列表生成的内容过长。")
            fragments.append(part)
        changes[group.prototypes[0]] = "".join(fragments)
        changes.update(dict.fromkeys(group.prototypes[1:], ""))
    return changes


def _text_xml(node, value):
    chunks = re.split(r"([\n\t])", value)
    prefix = (node.parentNode.prefix + ":") if node.parentNode.prefix else ""
    fragments = []
    for index, chunk in enumerate(chunks):
        if index % 2:
            kind = "br" if chunk == "\n" else "tab"
            fragments.append(f"<{prefix}{kind}/>")
        elif chunk or index == 0:
            with node.cloneNode(index == 0) as text:
                _set_node_text(text, chunk)
                fragments.append(text.toxml())
    return "".join(fragments)


def _patch_values(rows, resolve):
    patches = {}
    edits = {}
    for row in rows:
        value = resolve(row)
        for index, (node, start, end) in enumerate(row.spans):
            patches.setdefault(node, []).append((start, end, value if index == 0 else ""))
        if row.control:
            for child in row.control.childNodes:
                if _local(child, row.control.namespaceURI) == "showingPlcHdr":
                    edits[child] = ""
    texts = {}
    for node, replacements in patches.items():
        original = _texts(node)
        offset = 0
        chunks = []
        for start, end, value in sorted(replacements):
            chunks.extend((original[offset:start], value))
            offset = end
        chunks.append(original[offset:])
        texts[node] = "".join(chunks)
    return texts, edits


def _patches(rows, values):
    texts, edits = _patch_values(rows, lambda row: values[row.name])
    edits.update({node: _text_xml(node, value) for node, value in texts.items()})
    return edits


def _patch_xml(data, dom, edits):
    # Use original byte offsets so untouched markup, including namespace prefixes
    # and whitespace outside the selected text nodes, is never reserialized.
    ordered = {index: edits[node] for index, node in enumerate(dom.getElementsByTagName("*")) if node in edits}
    parser = expat.ParserCreate()
    offset_stack = []
    spans = []
    index = 0
    encoding = None
    if data.startswith((b"\xff\xfe", b"<\x00")):
        encoding = "utf-16-le"
    elif data.startswith((b"\xfe\xff", b"\x00<")):
        encoding = "utf-16-be"

    def declaration(version, declared, standalone):
        nonlocal encoding
        if encoding is None:
            encoding = declared

    def start(name, attrs):
        nonlocal index
        replacement = ordered.get(index)
        offset_stack.append(None if replacement is None else (parser.CurrentByteIndex, replacement))
        index += 1

    def stop(name):
        item = offset_stack.pop()
        if item is None:
            return
        start, replacement = item
        end = parser.CurrentByteIndex
        codec = encoding or "utf-8"
        close = ("</" + name).encode(codec)
        if data.startswith(close, end):
            # Expat places the closing cursor after a self-closing tag and at
            # the opening angle bracket of an explicit closing tag.
            end = data.index(">".encode(codec), end + len(close)) + len(">".encode(codec))
        spans.append((start, end, replacement.encode(codec, errors="xmlcharrefreplace")))

    parser.XmlDeclHandler = declaration
    parser.StartElementHandler = start
    parser.EndElementHandler = stop
    parser.Parse(data, True)
    output = io.BytesIO()
    offset = 0
    for start, end, replace in sorted(spans):
        if offset > start:
            raise ValueError("Word 模板包含嵌套文本部件。")
        output.write(data[offset:start])
        output.write(replace)
        offset = end
    output.write(data[offset:])
    return output.getvalue()


def _validated_values(values):
    if not isinstance(values, dict) or len(values) > MAX_WORD_FIELDS:
        raise ValueError("Word 模板字段值无效。")
    result = {}
    for name, value in values.items():
        if not valid_field_name(name) or not isinstance(value, str) or len(value) > MAX_WORD_VALUE:
            raise ValueError("Word 模板字段值无效或过长。")
        if _INVALID_XML.search(value):
            raise ValueError("Word 模板字段值包含不可显示的控制字符。")
        result[name] = value.replace("\r\n", "\n").replace("\r", "\n")
    if sum(map(len, result.values())) > MAX_WORD_VALUES:
        raise ValueError("Word 模板字段值总长度过大。")
    return result


def _write_package(package, changes):
    result = io.BytesIO()
    with ZipFile(result, "w") as output:
        output.comment = package.comment
        for item in package.infolist():
            content = changes.get(item.filename)
            # Leave unrelated part contents byte-identical and retain archive metadata.
            output.writestr(item, package.read(item) if content is None else content)
    return result.getvalue()


def _process(data, values=None):
    if not isinstance(data, bytes) or not 0 < len(data) <= MAX_DOCX_BYTES:
        raise ValueError("请选择不超过 8 MB 的 DOCX 模板。")
    found = {}
    changes = {}
    rendered_chars = 0
    try:
        with ZipFile(io.BytesIO(data)) as package:
            for name in _manifest(package):
                original = package.read(name)
                with _parse_xml(original) as dom:
                    rows = _occurrences(dom, allow_dynamic=True)
                    fields, scalar_rows, groups = _template_layout(rows, dom.documentElement.namespaceURI)
                    for field in fields:
                        prior = found.setdefault(field["key"], field)
                        if field != prior:
                            raise ValueError("同名 Word 字段的类型、表格列或列表层级不一致。")
                    if len(found) > MAX_WORD_FIELDS:
                        raise ValueError("单个 Word 模板最多支持 150 个不同字段。")
                    if values is None or not rows:
                        continue
                    missing = [field for field in found if field not in values]
                    if missing:
                        raise ValueError("尚未填写模板字段：" + "、".join(missing))
                    rendered_chars += sum(len(values[row.name]) for row in scalar_rows)
                    if rendered_chars > _MAX_RENDERED_CHARS:
                        raise ValueError("模板重复字段生成的正文过长。")
                    changes[name] = _patch_xml(original, dom, {
                        **_patches(scalar_rows, values),
                        **_repeat_edits(groups, values),
                    })
            for name in ("word/footnotes.xml", "word/endnotes.xml", "word/comments.xml"):
                if name in package.namelist():
                    with _parse_xml(package.read(name)) as dom:
                        _check_fields(dom, dom.documentElement.namespaceURI)
            if values is None:
                return list(found.values())
            if set(values) - found.keys():
                raise ValueError("包含不属于当前 Word 模板的字段。")
            if not changes:
                return data
            return _write_package(package, changes)
    except (BadZipFile, NotImplementedError, RuntimeError, KeyError, OSError) as error:
        raise ValueError("无法读取 Word 模板，请检查文件是否完整且未加密。") from error


def inspect_template(data: bytes) -> list[str]:
    """Return the unique field names in document order."""
    return [field["key"] for field in inspect_template_fields(data)]


def inspect_template_fields(data: bytes) -> list[dict]:
    """Return field keys and dynamic schemas in document order."""
    return _process(data)


def render_template(data: bytes, values: dict[str, str]) -> bytes:
    """Fill all explicit fields and return the dependency-preserving DOCX."""
    return _process(data, _validated_values(values))
