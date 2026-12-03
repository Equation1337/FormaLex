"""Normalize local samples to the anchors used by reusable document templates."""

from __future__ import annotations

import csv
from html.parser import HTMLParser
from io import BytesIO, StringIO
from itertools import islice
from pathlib import Path
import re
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from .formats import MAX_TEXT, _blocks, _decode, _xml_docx, import_document
from .word_template import MAX_DOCX_BYTES


_SUFFIXES = {
    ".docx": "docx", ".pdf": "pdf", ".md": "md", ".markdown": "md",
    ".txt": "txt", ".html": "html", ".htm": "html", ".csv": "csv", ".tsv": "tsv",
}
_HEADING = re.compile(r"^(?:(?:第[一二三四五六七八九十0-9]+[章节篇])|(?:[一二三四五六七八九十]+[、．]))\s*\S")
_LABEL = re.compile(r"^[^:：；;|\n]{1,36}[:：]")
_XML_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
_MAX_COLUMNS = 40
_MAX_ROWS = 1000
_MAX_PARAGRAPH = 7000


def _plain_blocks(text, wrap):
    blocks, lines = [], []
    size = 0

    def finish():
        nonlocal size
        if lines:
            # PDF extraction breaks CJK at the page's right margin without a space.
            parts = [lines[0]]
            for previous, current in zip(lines, lines[1:]):
                if not (re.search(r"[\u3400-\u9fff]$", previous) and re.match(r"^[\u3400-\u9fff]", current)):
                    parts.append(" ")
                parts.append(current)
            blocks.append(("p", "".join(parts)))
            lines.clear()
        size = 0

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            finish()
        elif _HEADING.match(line) and len(line) <= 80 and not _LABEL.match(line):
            finish()
            blocks.append(("h2", line))
        elif _LABEL.match(line) and len(line) <= _MAX_PARAGRAPH:
            # A following unlabelled PDF line may be fixed prose, not a value.
            finish()
            blocks.append(("p", line))
        else:
            if not wrap or size + len(line) >= _MAX_PARAGRAPH:
                finish()
            for start in range(0, len(line), _MAX_PARAGRAPH):
                if start:
                    finish()
                part = line[start:start + _MAX_PARAGRAPH]
                lines.append(part)
                size += len(part) + 1
    finish()
    return blocks


def _table_block(rows):
    if not rows:
        return []
    if len(rows) > _MAX_ROWS or max(map(len, rows)) > _MAX_COLUMNS:
        raise ValueError("样例表格过大，请拆分为每表最多 1,000 行、40 列。")
    return [("table", rows)] if any(cell.strip() for row in rows for cell in row) else []


_BLOCK_TAGS = dict.fromkeys(("address", "article", "aside", "div", "footer", "header", "main", "p", "section"), "p")
_BLOCK_TAGS.update({f"h{level}": f"h{level}" for level in range(1, 7)})
_BLOCK_TAGS.update(blockquote="quote", li="li", pre="code")
_IGNORED = {"head", "script", "style", "template"}


class _HTMLBlocks(HTMLParser):
    """Extract reading-order blocks without loading HTML resources."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks = []
        self.text = []
        self.kind = "p"
        self.ignored = []
        self.table = None
        self.row = None
        self.cell = False
        self.span = 1

    def _finish_block(self):
        raw = "".join(self.text)
        value = raw.strip() if self.kind == "code" else " ".join(raw.split())
        if value:
            if self.kind == "li":
                value = "• " + value
            self.blocks.append((self.kind, value))
        self.text.clear()
        self.kind = "p"

    def _finish_cell(self):
        if self.cell:
            self.row.extend([" ".join("".join(self.text).split())] + [""] * (self.span - 1))
            if len(self.row) > _MAX_COLUMNS:
                raise ValueError("样例表格超过 40 列，请先拆分。")
            self.text.clear()
            self.cell = False

    def _finish_row(self):
        self._finish_cell()
        if self.row:
            self.table.append(self.row)
            if len(self.table) > _MAX_ROWS:
                raise ValueError("样例表格超过 1,000 行，请先拆分。")
        self.row = None

    def _finish_table(self):
        self._finish_row()
        self.blocks.extend(_table_block(self.table))
        self.table = None

    def handle_starttag(self, tag, attrs):
        if tag in _IGNORED:
            self.ignored.append(tag)
        if self.ignored:
            return
        if tag == "table":
            if self.table is not None:
                raise ValueError("请先将 HTML 中的嵌套表格拆为独立表格。")
            self._finish_block()
            self.table = []
        elif self.table is not None:
            if tag == "tr":
                self._finish_row()
                self.row = []
            elif tag in {"td", "th"}:
                self._finish_cell()
                if self.row is None:
                    self.row = []
                span = dict(attrs).get("colspan") or ""
                self.span = max(1, int(span)) if re.fullmatch(r"[0-9]{1,2}", span) else 1
                self.cell = True
            elif self.cell and (tag == "br" or tag in _BLOCK_TAGS):
                self.text.append(" ")
        elif tag in _BLOCK_TAGS:
            self._finish_block()
            self.kind = _BLOCK_TAGS[tag]
        elif tag in {"br", "hr"}:
            self._finish_block()

    def handle_endtag(self, tag):
        if self.ignored:
            if tag == self.ignored[-1]:
                self.ignored.pop()
            return
        if self.table is not None:
            if tag in {"td", "th"}:
                self._finish_cell()
            elif tag == "tr":
                self._finish_row()
            elif tag == "table":
                self._finish_table()
            elif self.cell and tag in _BLOCK_TAGS:
                self.text.append(" ")
        elif tag in _BLOCK_TAGS:
            self._finish_block()

    def handle_data(self, data):
        if not self.ignored and (self.table is None or self.cell):
            self.text.append(data)

    def finish(self):
        self.close()
        if self.table is not None:
            self._finish_table()
        self._finish_block()
        return self.blocks


def _canonical_docx(blocks, *, literal):
    # ZipFile stamps freshly written entries with the current time by default.
    # Use fixed member metadata so reprocessing the same upload has stable anchors.
    output = BytesIO()
    with ZipFile(BytesIO(_xml_docx(blocks, literal=literal))) as source, ZipFile(output, "w") as target:
        for member in source.namelist():
            target.writestr(ZipInfo(member), source.read(member), compress_type=ZIP_DEFLATED)
    data = output.getvalue()
    if len(data) > MAX_DOCX_BYTES:
        raise ValueError("转换后的样例过大，请拆分后重新导入。")
    return data


def _read_sample_text(data):
    text = _decode(data)
    if "\x00" in text:
        raise ValueError("该样例含有非文本内容，请检查文件类型。")
    if len(text) > MAX_TEXT:
        raise ValueError("样例正文过长，请拆分后重新导入。")
    return _XML_CONTROL.sub("", text)


def prepare_sample(filename: str, data: bytes) -> tuple[bytes, str]:
    """Return an anchor-ready DOCX and the original input format identifier."""
    if not isinstance(filename, str) or not filename or len(filename) > 255 or "\x00" in filename:
        raise ValueError("请选择有效的样例文件名称。")
    if not isinstance(data, bytes) or not 0 < len(data) <= MAX_DOCX_BYTES:
        raise ValueError("请选择不超过 8 MB 的样例。")
    kind = _SUFFIXES.get(Path(filename).suffix.lower())
    if not kind:
        raise ValueError("样例支持 Word（DOCX）、PDF、Markdown、TXT、HTML、CSV 和 TSV。")
    if kind == "docx":
        # The reverse engine validates and reads this exact package later.
        return data, kind
    if kind == "pdf" and b"%PDF-" not in data[:1024]:
        raise ValueError("无法识别 PDF 样例，请检查文件类型。")
    if kind == "html":
        parser = _HTMLBlocks()
        parser.feed(_read_sample_text(data))
        blocks = parser.finish()
    elif kind in {"csv", "tsv"}:
        delimiter = "\t" if kind == "tsv" else ","
        try:
            reader = csv.reader(StringIO(_read_sample_text(data), newline=""), delimiter=delimiter, strict=True)
            rows = list(islice((row for row in reader if row), _MAX_ROWS + 1))
        except csv.Error as exc:
            raise ValueError("样例表格无法读取，请检查分隔符或引号。") from exc
        blocks = _table_block(rows)
    else:
        text = _XML_CONTROL.sub("", import_document(filename, data))
        if kind == "md":
            blocks = _blocks("", text)
        else:
            blocks = _plain_blocks(text, wrap=kind == "pdf")
    if not blocks:
        raise ValueError("样例没有可读取的正文。")
    return _canonical_docx(blocks, literal=kind != "md"), kind
