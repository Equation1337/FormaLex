"""Account-local Word templates and immutable DOCX packages."""

from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path, PureWindowsPath
import re
import stat
from tempfile import NamedTemporaryFile
from threading import RLock
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from .profile import _ensure_data_directory
from .word_structures import MAX_REPEAT_LENGTH
from .word_template import MAX_DOCX_BYTES, MAX_WORD_FIELDS, inspect_template, inspect_template_fields, valid_field_name


_IDENTIFIER = re.compile(r"[0-9a-f]{32}")
_DIGEST = re.compile(r"[0-9a-f]{64}")
_KINDS = {"short": 256, "paragraph": 8000, "date": 10, "amount": 32,
          "rows": MAX_REPEAT_LENGTH, "list": MAX_REPEAT_LENGTH}
_STRUCTURE_KEYS = {"rows": "columns", "list": "levels"}
_MAX_TEMPLATES = 100
_MAX_CATALOG_BYTES = 16 * 1024 * 1024
_LOCK = RLock()
_EXAMPLE_ID = "f0a2e4b7cbe04205a3c071ee1e560a7f"
_EXAMPLE_NAME = "项目实施方案 · Word 填空示例"


class _DamagedPackage(RuntimeError):
    pass


def _text(value, label, limit, *, required=False, multiline=False):
    if not isinstance(value, str):
        raise ValueError(f"{label}需要是文本。")
    value = value.strip()
    if len(value) > limit or any(
        ord(char) < 32 and not (multiline and char in "\r\n\t")
        or ord(char) == 127 or 0xD800 <= ord(char) <= 0xDFFF
        for char in value
    ):
        raise ValueError(f"{label}含无效字符或超过 {limit} 字。")
    if required and not value:
        raise ValueError(f"请填写{label}。")
    return value


def normalize_word_fields(fields, keys=None):
    """Normalize field metadata while keeping each Word anchor's identity and order."""
    if not isinstance(fields, list) or not 1 <= len(fields) <= MAX_WORD_FIELDS:
        raise ValueError(f"Word 模板需要 1 至 {MAX_WORD_FIELDS} 个字段。")
    rows = []
    seen = set()
    for field in fields:
        if not isinstance(field, dict):
            raise ValueError("Word 字段定义无效。")
        key = field.get("key")
        if not valid_field_name(key) or key in seen:
            raise ValueError("Word 字段标识重复或无效。")
        seen.add(key)
        kind = field.get("kind", "short")
        if not isinstance(kind, str) or kind not in _KINDS:
            raise ValueError(f"字段「{key}」的类型无效。")
        required = field.get("required", True)
        if type(required) is not bool:
            raise ValueError(f"字段「{key}」的必填设置无效。")
        maximum = field.get("max_length", _KINDS[kind])
        upper = MAX_REPEAT_LENGTH if kind in _STRUCTURE_KEYS else 8000
        if type(maximum) is not int or not 1 <= maximum <= upper:
            raise ValueError(f"字段「{key}」的字数上限应为 1 至 {upper}。")
        row = {
            "key": key,
            "label": _text(field.get("label", key), "字段名称", 120, required=True),
            "kind": kind,
            "required": required,
            "description": _text(field.get("description", ""), "填写说明", 600, multiline=True),
            "max_length": maximum,
        }
        if kind == "rows":
            columns = field.get("columns")
            if (not isinstance(columns, list) or not 1 <= len(columns) <= 40
                    or any(not valid_field_name(name) for name in columns) or len(columns) != len(set(columns))):
                raise ValueError(f"字段「{key}」需要有效的表格列。")
            row["columns"] = columns.copy()
        elif kind == "list":
            levels = field.get("levels")
            if (not isinstance(levels, list) or not 1 <= len(levels) <= 9
                    or any(type(level) is not int for level in levels) or levels != list(range(len(levels)))):
                raise ValueError(f"字段「{key}」需要连续的列表层级。")
            row["levels"] = levels.copy()
        rows.append(row)
    if keys is not None and [row["key"] for row in rows] != list(keys):
        raise ValueError("字段必须与原 Word 模板的标记及顺序一致。")
    return rows


def match_word_fields(fields, declarations):
    rows = normalize_word_fields(fields, (field["key"] for field in declarations))
    for row, original in zip(rows, declarations):
        given, expected = row["kind"], original["kind"]
        if given in _STRUCTURE_KEYS or expected in _STRUCTURE_KEYS:
            if given != expected or row[_STRUCTURE_KEYS[given]] != original[_STRUCTURE_KEYS[expected]]:
                raise ValueError(f"字段「{row['key']}」的结构必须与原 Word 模板一致。")
    return rows


def _match(value, pattern, label):
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ValueError(f"{label}无效。")
    return value


def _regular(path, directory=False):
    info = path.lstat()
    valid = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    redirected = getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    if not valid or redirected:
        raise ValueError("Word 模板存储路径无效。")


def _read_bytes(path, limit):
    _regular(path)
    with path.open("rb") as file:
        data = file.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Word 模板文件超过存储上限。")
    return data


def _write_bytes(path, data):
    with NamedTemporaryFile(dir=path.parent, prefix=".word-", suffix=".tmp", delete=False) as file:
        pending = Path(file.name)
        try:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
            file.close()
            os.replace(pending, path)
        finally:
            file.close()
            pending.unlink(missing_ok=True)


class WordStore:
    """Keep Word metadata editable and document packages addressable by SHA-256."""

    def __init__(self, account_data_dir):
        self.account = Path(account_data_dir)
        self.directory = self.account / "word-templates"
        self.catalog = self.directory / "catalog.json"
        self.packages = self.directory / "packages"

    def _check_directories(self):
        _regular(self.account, directory=True)
        _regular(self.directory, directory=True)

    def _ensure_directory(self, packages=False):
        _ensure_data_directory(self.account)
        _regular(self.account, directory=True)
        try:
            self.directory.mkdir(mode=0o777 if os.name == "nt" else 0o700)
        except FileExistsError:
            pass
        _regular(self.directory, directory=True)
        if packages:
            try:
                self.packages.mkdir(mode=0o777 if os.name == "nt" else 0o700)
            except FileExistsError:
                pass
            _regular(self.packages, directory=True)

    def _load(self):
        try:
            self._check_directories()
            data = json.loads(_read_bytes(self.catalog, _MAX_CATALOG_BYTES))
            items = data["items"]
            if data["version"] != 1 or not isinstance(items, dict) or len(items) > _MAX_TEMPLATES:
                raise ValueError
            for template_id, row in items.items():
                _match(template_id, _IDENTIFIER, "模板编号")
                if row != {
                    "id": template_id,
                    "name": _text(row["name"], "模板名称", 160, required=True),
                    "sha256": _match(row["sha256"], _DIGEST, "模板校验码"),
                    "fields": normalize_word_fields(row["fields"]),
                }:
                    raise ValueError
            return items
        except FileNotFoundError:
            return {}
        except (TypeError, KeyError, ValueError) as exc:
            raise RuntimeError("Word 模板目录无法读取，请恢复有效的目录文件。") from exc

    def _commit(self, items):
        data = json.dumps({"version": 1, "items": items}, ensure_ascii=False, indent=2).encode("utf-8")
        if len(data) > _MAX_CATALOG_BYTES:
            raise ValueError("Word 模板目录已满，请精简字段说明或删除不用的模板。")
        self._ensure_directory()
        _write_bytes(self.catalog, data)

    def _blob(self, digest):
        self._check_directories()
        _regular(self.packages, directory=True)
        path = self.packages / (digest + ".docx")
        _regular(path)
        with path.open("rb") as file:
            data = file.read(MAX_DOCX_BYTES + 1)
        if len(data) > MAX_DOCX_BYTES or sha256(data).hexdigest() != digest:
            raise _DamagedPackage("Word 模板原文件的校验失败，请从有效备份恢复。")
        return data

    def _store_blob(self, data, digest, *, repair=False):
        self._ensure_directory(packages=True)
        try:
            self._blob(digest)
        except FileNotFoundError:
            pass
        except _DamagedPackage:
            if not repair:
                raise
        else:
            return
        _write_bytes(self.packages / (digest + ".docx"), data)

    @staticmethod
    def _add(items, template_id, name, digest, fields):
        if len(items) >= _MAX_TEMPLATES:
            raise ValueError(f"每个本地账号最多保存 {_MAX_TEMPLATES} 个 Word 模板。")
        row = {"id": template_id, "name": name, "sha256": digest, "fields": fields}
        items[template_id] = row
        return row

    def list(self):
        with _LOCK:
            return list(self._load().values())

    def get(self, template_id):
        template_id = _match(template_id, _IDENTIFIER, "模板编号")
        with _LOCK:
            return self._load()[template_id]

    def get_package(self, digest):
        digest = _match(digest, _DIGEST, "模板校验码")
        with _LOCK:
            try:
                return self._blob(digest)
            except FileNotFoundError:
                raise KeyError("找不到 Word 模板原文件。") from None

    def save(self, name, data, filename="", *, fields=None):
        name = _text(name, "模板名称", 160)
        if not name:
            name = _text(PureWindowsPath(_text(filename, "文件名", 512)).stem, "模板名称", 160)
        declarations = inspect_template_fields(data)
        if not declarations:
            raise ValueError("没有找到填写标记，请在 Word 文档里用 {{公司名称}} 这样的标记指定可填写位置。")
        fields = match_word_fields(fields if fields is not None else declarations, declarations)
        digest = sha256(data).hexdigest()
        with _LOCK:
            items = self._load()
            row = self._add(items, uuid4().hex, name or "新建 Word 模板", digest, fields)
            self._store_blob(data, digest)
            self._commit(items)
            return row

    def update(self, template_id, name, fields):
        template_id = _match(template_id, _IDENTIFIER, "模板编号")
        name = _text(name, "模板名称", 160, required=True)
        with _LOCK:
            items = self._load()
            row = items[template_id]
            fields = match_word_fields(fields, row["fields"])
            row.update(name=name, fields=fields)
            self._commit(items)
            return row

    def delete(self, template_id):
        template_id = _match(template_id, _IDENTIFIER, "模板编号")
        with _LOCK:
            items = self._load()
            removed = items.pop(template_id)
            # The package may still be referenced by existing projects or versions.
            self._commit(items)
            return removed

    def restore_package(self, data, expected_sha):
        digest = _match(expected_sha, _DIGEST, "模板校验码")
        if not isinstance(data, bytes) or len(data) > MAX_DOCX_BYTES or sha256(data).hexdigest() != digest:
            raise ValueError("备份中的 Word 模板原文件校验失败。")
        if not inspect_template(data):
            raise ValueError("备份中的 Word 模板缺少填空字段。")
        with _LOCK:
            self._store_blob(data, digest, repair=True)
        return digest

    def example(self):
        with _LOCK:
            items = self._load()
            if _EXAMPLE_ID in items:
                return items[_EXAMPLE_ID]
            data = _example_package()
            keys = inspect_template(data)
            definitions = {
                "公司名称": {"description": "填写资料中给出的公司全称。"},
                "成文日期": {"kind": "date", "description": "填写方案签发日期，格式为 YYYY-MM-DD。"},
                "项目金额": {"kind": "amount", "description": "填写已确认的人民币报价，仅填写数字。"},
                "实施计划": {"kind": "paragraph", "max_length": 1200,
                             "description": "依据选定资料写明实施顺序、主要交付与验收安排。"},
            }
            fields = normalize_word_fields([{"key": key, **definitions[key]} for key in keys])
            digest = sha256(data).hexdigest()
            row = self._add(items, _EXAMPLE_ID, _EXAMPLE_NAME, digest, fields)
            self._store_blob(data, digest)
            self._commit(items)
            return row


def _example_package():
    """Build a small reusable example with styled fields, numbering and a fixed quote table."""
    word = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    office = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    relationships = "http://schemas.openxmlformats.org/package/2006/relationships"
    content_types = "http://schemas.openxmlformats.org/package/2006/content-types"
    mime = "application/vnd.openxmlformats-officedocument.wordprocessingml"
    declaration = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'

    def field(key):
        return (
            '<w:r><w:rPr><w:b/><w:color w:val="0B594A"/><w:highlight w:val="lightGray"/>'
            f'</w:rPr><w:t>{{{{{key}}}}}</w:t></w:r>'
        )

    def relation(index, kind, target):
        return f'<Relationship Id="rId{index}" Type="{office}/{kind}" Target="{target}"/>'

    def heading(title):
        return (
            '<w:p><w:pPr><w:pStyle w:val="Heading1"/><w:numPr><w:ilvl w:val="0"/>'
            '<w:numId w:val="1"/></w:numPr></w:pPr>'
            f'<w:r><w:t>{title}</w:t></w:r></w:p>'
        )

    parts = {
        "[Content_Types].xml": f'<Types xmlns="{content_types}">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        + "".join(f'<Override PartName="/word/{name}.xml" ContentType="{mime}.{kind}+xml"/>'
                  for name, kind in (("document", "document.main"), ("styles", "styles"),
                                     ("numbering", "numbering"), ("header1", "header"), ("footer1", "footer")))
        + "</Types>",
        "_rels/.rels": f'<Relationships xmlns="{relationships}">'
        + relation(1, "officeDocument", "word/document.xml") + "</Relationships>",
        "word/_rels/document.xml.rels": f'<Relationships xmlns="{relationships}">'
        + "".join(relation(index, kind, name) for index, (kind, name) in enumerate((
            ("styles", "styles.xml"), ("numbering", "numbering.xml"),
            ("header", "header1.xml"), ("footer", "footer1.xml")), 1)) + "</Relationships>",
        "word/document.xml": f"""<w:document xmlns:w="{word}" xmlns:r="{office}"><w:body>
<w:p><w:pPr><w:spacing w:before="160" w:after="400"/><w:jc w:val="center"/></w:pPr>
<w:r><w:rPr><w:b/><w:color w:val="153B32"/><w:sz w:val="48"/></w:rPr><w:t>项目实施方案</w:t></w:r></w:p>
<w:p><w:r><w:t>公司名称：</w:t></w:r>{field("公司名称")}</w:p>
<w:p><w:r><w:t>成文日期：</w:t></w:r>{field("成文日期")}</w:p>
{heading("项目概览")}
<w:p><w:r><w:t>本方案适用于项目实施与交付，报价构成如下。</w:t></w:r></w:p>
<w:tbl><w:tblPr><w:tblW w:w="9000" w:type="dxa"/>
<w:tblBorders><w:bottom w:val="single" w:sz="4" w:color="BDCFC8"/>
<w:insideH w:val="single" w:sz="4" w:color="BDCFC8"/></w:tblBorders>
<w:tblLayout w:type="fixed"/></w:tblPr><w:tblGrid><w:gridCol w:w="6000"/><w:gridCol w:w="3000"/></w:tblGrid>
<w:tr><w:trPr><w:tblHeader/></w:trPr>
<w:tc><w:tcPr><w:tcW w:w="6000" w:type="dxa"/><w:shd w:fill="EAF3EF"/></w:tcPr>
<w:p><w:r><w:rPr><w:b/></w:rPr><w:t>交付内容</w:t></w:r></w:p></w:tc>
<w:tc><w:tcPr><w:tcW w:w="3000" w:type="dxa"/><w:shd w:fill="EAF3EF"/></w:tcPr>
<w:p><w:r><w:rPr><w:b/></w:rPr><w:t>人民币（元）</w:t></w:r></w:p></w:tc></w:tr>
<w:tr><w:tc><w:tcPr><w:tcW w:w="6000" w:type="dxa"/></w:tcPr>
<w:p><w:r><w:t>项目实施、交付及验收</w:t></w:r></w:p></w:tc>
<w:tc><w:tcPr><w:tcW w:w="3000" w:type="dxa"/></w:tcPr><w:p>{field("项目金额")}</w:p></w:tc></w:tr></w:tbl>
{heading("实施计划")}
<w:p><w:pPr><w:spacing w:line="360" w:lineRule="auto"/><w:ind w:firstLine="480"/></w:pPr>
{field("实施计划")}</w:p>
{heading("验收说明")}
<w:p><w:r><w:t>以双方确认的交付清单为验收依据。</w:t></w:r></w:p>
<w:sectPr><w:headerReference w:type="default" r:id="rId3"/><w:footerReference w:type="default" r:id="rId4"/>
<w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"
w:header="720" w:footer="720" w:gutter="0"/></w:sectPr></w:body></w:document>""",
        "word/styles.xml": f"""<w:styles xmlns:w="{word}"><w:docDefaults>
<w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:eastAsia="宋体"/>
<w:sz w:val="23"/><w:szCs w:val="23"/></w:rPr></w:rPrDefault>
<w:pPrDefault><w:pPr><w:spacing w:after="120" w:line="320" w:lineRule="auto"/></w:pPr></w:pPrDefault>
</w:docDefaults>
<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>
<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/>
<w:pPr><w:keepNext/><w:spacing w:before="300" w:after="110"/><w:outlineLvl w:val="0"/></w:pPr>
<w:rPr><w:b/><w:color w:val="153B32"/><w:sz w:val="30"/></w:rPr></w:style></w:styles>""",
        "word/numbering.xml": f"""<w:numbering xmlns:w="{word}"><w:abstractNum w:abstractNumId="0">
<w:multiLevelType w:val="singleLevel"/><w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="decimal"/>
<w:lvlText w:val="%1."/><w:lvlJc w:val="left"/><w:pPr><w:ind w:left="480" w:hanging="480"/></w:pPr>
</w:lvl></w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num></w:numbering>""",
        "word/header1.xml": f"""<w:hdr xmlns:w="{word}"><w:p>
<w:pPr><w:jc w:val="right"/></w:pPr><w:r><w:t>项目文档 · </w:t></w:r>
{field("公司名称")}</w:p></w:hdr>""",
        "word/footer1.xml": f"""<w:ftr xmlns:w="{word}"><w:p><w:pPr><w:jc w:val="center"/></w:pPr>
<w:r><w:t>第 </w:t></w:r><w:fldSimple w:instr=" PAGE "><w:r><w:t>1</w:t></w:r></w:fldSimple>
<w:r><w:t xml:space="preserve"> 页</w:t></w:r></w:p></w:ftr>""",
    }
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        for name, xml in parts.items():
            archive.writestr(ZipInfo(name), declaration + xml, compress_type=ZIP_DEFLATED)
    return output.getvalue()
