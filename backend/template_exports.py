"""Export the filled DOCX, or extract its readable structure for other formats."""
from __future__ import annotations

import io
import os
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.dom import Node
from zipfile import BadZipFile, ZipFile

from .formats import FLAGS, MAX_TEXT, _html_doc, _pdf_document, _tex_doc
from .word_template import _local, _manifest, _parse_xml, _texts


_MIME = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf": "application/pdf",
    "html": "text/html; charset=utf-8",
    "md": "text/markdown; charset=utf-8",
    "txt": "text/plain; charset=utf-8",
    "tex": "application/x-tex; charset=utf-8",
}
_PART_RELATIONSHIPS = "word/_rels/document.xml.rels"
_HEADINGS = re.compile(r"(?:heading|标题)\s*([1-6])$", re.I)
_MARKDOWN = re.compile(r"([\\`*_{}\[\]<>()#!|~$])")
_SKIP = {"del", "moveFrom", "drawing", "pict", "object", "instrText", "delText"}
_LIST_MARK = re.compile(r"%([1-9])")


def _children(node):
    return (child for child in node.childNodes if child.nodeType == Node.ELEMENT_NODE)


def _child(node, ns, name):
    return next((child for child in _children(node) if _local(child, ns) == name), None) if node else None


def _attr(node, ns, name="val"):
    return node.getAttributeNS(ns, name) if node else ""


def _number(value, default=0):
    return int(value) if value.isascii() and value.isdigit() and len(value) < 10 else default


def _label(value, kind):
    if kind in {"lowerLetter", "upperLetter"} and 0 < value < 100_000:
        letters = []
        while value:
            value, extra = divmod(value - 1, 26)
            letters.append(chr(ord("a") + extra))
        rendered = "".join(reversed(letters))
        return rendered.upper() if kind == "upperLetter" else rendered
    if kind in {"lowerRoman", "upperRoman"} and 0 < value < 4000:
        digits = []
        for unit, symbol in ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"),
                             (90, "XC"), (50, "L"), (40, "XL"), (10, "X"), (9, "IX"),
                             (5, "V"), (4, "IV"), (1, "I")):
            count, value = divmod(value, unit)
            digits.append(symbol * count)
        rendered = "".join(digits)
        return rendered.lower() if kind == "lowerRoman" else rendered
    return f"{value:02d}" if kind == "decimalZero" else str(value)


class _Numbering:
    def __init__(self, document, ns):
        def level(node):
            return (_attr(_child(node, ns, "numFmt"), ns) or "decimal",
                    _attr(_child(node, ns, "lvlText"), ns),
                    _number(_attr(_child(node, ns, "start"), ns), 1))

        abstracts, self.levels, self.counters = {}, {}, {}
        for node in document.getElementsByTagNameNS(ns, "abstractNum"):
            abstracts[_attr(node, ns, "abstractNumId")] = {
                _number(_attr(child, ns, "ilvl")): level(child)
                for child in _children(node) if _local(child, ns) == "lvl"
            }
        for node in document.getElementsByTagNameNS(ns, "num"):
            identifier = _attr(node, ns, "numId")
            levels = abstracts.get(_attr(_child(node, ns, "abstractNumId"), ns), {}).copy()
            for child in _children(node):
                if _local(child, ns) != "lvlOverride":
                    continue
                depth = _number(_attr(child, ns, "ilvl"))
                override = _child(child, ns, "lvl")
                kind, pattern, start = level(override) if override else levels.get(depth, ("decimal", "", 1))
                levels[depth] = (kind, pattern, _number(_attr(_child(child, ns, "startOverride"), ns), start))
            self.levels[identifier] = levels

    def prefix(self, identifier, depth):
        levels = self.levels.get(identifier, {})
        kind, pattern, start = levels.get(depth, ("bullet", "", 1))
        counters = self.counters.setdefault(identifier, {})
        counters[depth] = counters.get(depth, start - 1) + 1
        for deeper in range(depth + 1, 9):
            counters.pop(deeper, None)
        if kind == "bullet":
            return "• "
        if kind == "none":
            return ""

        def substitute(match):
            position = int(match[1]) - 1
            fmt, _, initial = levels.get(position, ("decimal", "", 1))
            return _label(counters.get(position, initial), fmt)

        return _LIST_MARK.sub(substitute, pattern or f"%{depth + 1}.") + " "


def _text_of(node, ns):
    parts = []

    def visit(element):
        kind = _local(element, ns)
        if kind in _SKIP:
            return
        if kind == "t":
            parts.append(_texts(element))
        elif kind in {"br", "cr", "tab", "noBreakHyphen"}:
            parts.append({"tab": "\t", "noBreakHyphen": "-"}.get(kind, "\n"))
        else:
            for child in _children(element):
                visit(child)

    visit(node)
    return "".join(parts)


def _relationships(package):
    if _PART_RELATIONSHIPS not in package.namelist():
        return {}
    with _parse_xml(package.read(_PART_RELATIONSHIPS)) as document:
        return {
            node.getAttribute("Id"): (node.getAttribute("Type").rsplit("/", 1)[-1],
                                      posixpath.normpath(posixpath.join("word", node.getAttribute("Target"))).lstrip("/"))
            for node in _children(document.documentElement)
            if (node.getAttribute("TargetMode") or "Internal") == "Internal"
        }


class _Structure:
    def __init__(self, ns, styles, numbering):
        self.ns = ns
        self.styles = {_attr(node, ns, "styleId"): node for node in styles.getElementsByTagNameNS(ns, "style")} if styles else {}
        self.numbering = _Numbering(numbering, ns) if numbering else None

    def _properties(self, paragraph):
        ns = self.ns
        direct = _child(paragraph, ns, "pPr")
        heading, numbering = _child(direct, ns, "outlineLvl"), _child(direct, ns, "numPr")
        style_id = _attr(_child(direct, ns, "pStyle"), ns)
        style_heading = _HEADINGS.fullmatch(style_id)
        seen = set()
        while style_id in self.styles and style_id not in seen and len(seen) < 32:
            seen.add(style_id)
            style = self.styles[style_id]
            properties = _child(style, ns, "pPr")
            heading = heading or _child(properties, ns, "outlineLvl")
            numbering = numbering or _child(properties, ns, "numPr")
            style_heading = style_heading or _HEADINGS.fullmatch(_attr(_child(style, ns, "name"), ns))
            style_id = _attr(_child(style, ns, "basedOn"), ns)
        return heading, numbering, style_heading

    def _paragraph(self, paragraph):
        ns = self.ns
        value = _text_of(paragraph, ns)
        if not value.strip():
            return None
        heading, numbering, style_heading = self._properties(paragraph)
        level = _number(_attr(heading, ns), 9) + 1 if heading else int(style_heading[1]) if style_heading else 0
        identifier = _attr(_child(numbering, ns, "numId"), ns)
        depth = min(8, _number(_attr(_child(numbering, ns, "ilvl"), ns)))
        if identifier and identifier != "0" and self.numbering:
            value = "  " * depth + self.numbering.prefix(identifier, depth) + value
        return (f"h{level}" if 1 <= level <= 6 else "p", value)

    def _table(self, table):
        ns = self.ns
        rows = []
        for row in self._of(table, "tr"):
            values = []
            for cell in self._of(row, "tc"):
                values.append("\n".join(_plain(block) for block in self.blocks(cell)))
                columns = _number(_attr(_child(_child(cell, ns, "tcPr"), ns, "gridSpan"), ns), 1)
                values.extend([""] * (min(64, max(1, columns)) - 1))
            if values:
                rows.append(values)
        return rows

    def _of(self, node, kind):
        for child in _children(node):
            name = _local(child, self.ns)
            if name == kind:
                yield child
            elif name in {"sdt", "sdtContent", "customXml", "ins", "moveTo"}:
                yield from self._of(child, kind)

    def blocks(self, body):
        for child in _children(body):
            kind = _local(child, self.ns)
            if kind == "p":
                if block := self._paragraph(child):
                    yield block
            elif kind == "tbl":
                if rows := self._table(child):
                    yield "table", rows
            elif kind in {"sdt", "sdtContent", "customXml", "ins", "moveTo"}:
                yield from self.blocks(child)


def _plain(block):
    kind, value = block
    return "\n".join("\t".join(row) for row in value) if kind == "table" else value


def _part(package, rels, kind):
    filename = next((part for category, part in rels.values() if category == kind), f"word/{kind}.xml")
    return _parse_xml(package.read(filename)) if filename in package.namelist() else None


def _page_parts(package, body, rels, ns, category):
    parts = []
    for node in body.getElementsByTagNameNS(ns, category + "Reference"):
        identifier = next((attribute.value for attribute in node.attributes.values() if attribute.localName == "id"), "")
        matched, name = rels.get(identifier, (None, None))
        if matched == category and name not in parts and name in package.namelist():
            parts.append(name)
    return parts


def _blocks(docx):
    try:
        with ZipFile(io.BytesIO(docx)) as package:
            _manifest(package)
            rels = _relationships(package)
            with _parse_xml(package.read("word/document.xml")) as main:
                ns = main.documentElement.namespaceURI
                body = _child(main.documentElement, ns, "body")
                if body is None:
                    raise ValueError("Word 文档缺少正文。")
                styles = _part(package, rels, "styles")
                numbering = _part(package, rels, "numbering")
                try:
                    builder = _Structure(ns, styles, numbering)
                    content = []
                    for name in _page_parts(package, body, rels, ns, "header"):
                        with _parse_xml(package.read(name)) as part:
                            content.extend(builder.blocks(part.documentElement))
                    content.extend(builder.blocks(body))
                    for name in _page_parts(package, body, rels, ns, "footer"):
                        with _parse_xml(package.read(name)) as part:
                            content.extend(builder.blocks(part.documentElement))
                finally:
                    for document in (styles, numbering):
                        if document is not None:
                            document.unlink()
    except (BadZipFile, KeyError) as exc:
        raise ValueError("无法读取用于转换的 Word 文档。") from exc
    if sum(len(_plain(block)) for block in content) > MAX_TEXT:
        raise ValueError("文稿正文过长，请分章导出。")
    return content


def _markdown(blocks):
    def inline(value):
        return _MARKDOWN.sub(r"\\\1", value)

    lines = []
    for kind, value in blocks:
        if kind == "table":
            columns = max(map(len, value))
            table = ["| " + " | ".join(inline(cell).replace("\n", "<br>")
                                       for cell in row + [""] * (columns - len(row))) + " |" for row in value]
            table.insert(1, "|" + " --- |" * columns)
            lines.append("\n".join(table))
        elif kind.startswith("h"):
            lines.append("#" * int(kind[1]) + " " + inline(" ".join(value.splitlines())))
        else:
            lines.append(inline(value))
    return "\n\n".join(lines) + "\n"


def _office():
    if os.name == "nt":
        for name in ("ProgramFiles", "ProgramFiles(x86)"):
            if base := os.environ.get(name):
                candidate = Path(base) / "LibreOffice" / "program" / "soffice.com"
                if candidate.is_file():
                    return str(candidate)
    elif sys.platform == "darwin":
        candidate = Path("/Applications/LibreOffice.app/Contents/MacOS/soffice")
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return shutil.which("soffice") or shutil.which("libreoffice")


def _office_pdf(exe, docx):
    try:
        with tempfile.TemporaryDirectory(prefix="formalex-word-pdf-", ignore_cleanup_errors=os.name == "nt") as folder:
            work = Path(folder).resolve()
            source, output = work / "document.docx", work / "document.pdf"
            source.write_bytes(docx)
            job = subprocess.run([exe, "--headless", "-env:UserInstallation=" + (work / "profile").as_uri(),
                                  "--convert-to", "pdf:writer_pdf_Export", "--outdir", str(work), str(source)],
                                 cwd=work, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, timeout=18, creationflags=FLAGS)
            if job.returncode == 0 and output.is_file() and output.stat().st_size <= 80 * 1024 * 1024:
                payload = output.read_bytes()
                if payload.startswith(b"%PDF-"):
                    return payload
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None


def export_filled_template(title, rendered_docx, fmt, *, use_latex=False):
    """Return export bytes, MIME and filename. DOCX is the exact filled package."""
    fmt = fmt.strip().lower().lstrip(".")
    if fmt not in _MIME:
        raise ValueError("不支持该导出格式。")
    title = re.sub(r"[\x00-\x1f]", " ", title).strip() or "FormaLex"
    filename = re.sub(r'[<>:"/\\|?*]', "_", title).strip(" .")[:90] or "FormaLex"
    if re.fullmatch(r"(?:CON|AUX|PRN|NUL|COM\d|LPT\d)(?:\..*)?", filename, re.I):
        filename = "_" + filename
    result = (_MIME[fmt], filename + "." + fmt)
    if fmt == "docx":
        return rendered_docx, *result
    if fmt == "pdf" and (office := _office()):
        with ZipFile(io.BytesIO(rendered_docx)) as package:
            _manifest(package)
        if payload := _office_pdf(office, rendered_docx):
            return payload, *result
    blocks = _blocks(rendered_docx) or [("h1", title)]
    if fmt == "pdf":
        return _pdf_document(title, blocks, use_latex, literal=True), *result
    if fmt == "html":
        body = _html_doc(title, blocks, literal=True)
    elif fmt == "tex":
        body = _tex_doc(blocks, literal=True)
    elif fmt == "md":
        body = _markdown(blocks)
    else:
        body = "\n\n".join(map(_plain, blocks)) + "\n"
    return body.encode("utf-8"), *result
