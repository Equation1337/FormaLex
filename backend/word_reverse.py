"""Derive editable Word fields from a completed sample using stable text anchors."""
from __future__ import annotations

from dataclasses import dataclass, replace
from hashlib import sha256
from hmac import compare_digest
import io
from itertools import islice
import json
import re
from zipfile import BadZipFile, ZipFile

from .word_store import normalize_word_fields
from .word_template import (
    MAX_DOCX_BYTES,
    MAX_WORD_FIELD_NAME,
    MAX_WORD_FIELDS,
    _Occurrence,
    _SLOT,
    _WORD_NS,
    _check_fields,
    _controls,
    _local,
    _manifest,
    _parse_xml,
    _patch_xml,
    _patches,
    _text_groups,
    _texts,
    _write_package,
    inspect_template,
)


MAX_CANDIDATES = 180
_MAX_SOURCES = 1800
_MAX_SAMPLE_TEXT = 8000
_MAX_MODEL_RESPONSE = 256 * 1024
_DIGEST = re.compile(r"[0-9a-f]{64}")
_LABEL = re.compile(r"(?:^|(?<=[；;|]))[ \t]*(?P<label>[^:：；;|\r\n]{1,36})[ \t]*[:：][ \t]*")
_DATE = re.compile(r"[0-9]{4}(?:[-/.][0-9]{1,2}[-/.][0-9]{1,2}|年\s*[0-9]{1,2}月\s*[0-9]{1,2}日?)")
_NUMBER = re.compile(r"(?<![0-9.,])[+-]?(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?(?![0-9.,])")
_CONTROLS_OR_BRACES = re.compile(r"[{}\x00-\x1f]")
_LEADING_ORDINAL = re.compile(r"^(?:(?:第?[一二三四五六七八九十百零0-9]+[、.．章节])|(?:[0-9]+(?:\.[0-9]+)+[.、]?))\s*")
_KNOWN_FIELDS = (
    (r"委托方|甲方|采购人|招标人|客户(?:名称|全称)?|client(?: name)?|customer(?: name)?", "委托方", "Client", "short"),
    (r"受托方|乙方|承包方|供应商(?:名称)?|成交供应商|中标人|vendor(?: name)?|supplier(?: name)?", "供应方", "Vendor", "short"),
    (r"公司(?:名称|全称)?|企业(?:名称|全称)?|单位(?:名称|全称)?|company(?: name)?|organization(?: name)?",
     "公司名称", "Company name", "short"),
    (r"项目(?:名称|全称|标题)?|工程名称|方案名称|合同名称|project(?: (?:name|title))?", "项目名称", "Project name", "short"),
    (r"签署日期|签订日期|成文日期|出具日期|文档日期|日期|date|signing date|document date", "成文日期", "Document date", "date"),
    (r"开始日期|开工日期|起始日期|start date", "开始日期", "Start date", "date"),
    (r"完成日期|结束日期|截止日期|交付日期|delivery date|end date|due date", "完成日期", "Due date", "date"),
    (r"项目金额|合同金额|报价总额|总报价|最高限价|预算金额|中标金额|金额|总价|报价|预算|(?:total )?(?:amount|price)|budget",
     "项目金额", "Project amount", "amount"),
    (r"项目编号|文件编号|招标编号|合同编号|文号|project (?:id|number)|reference(?: number)?|contract number",
     "文档编号", "Reference number", "short"),
    (r"联系人|项目负责人|负责人|contact(?: person| name)?|project (?:owner|lead)", "联系人", "Contact", "short"),
    (r"联系电话|联系(?:方式|电话)|项目电话|电话|phone(?: number)?|telephone", "联系电话", "Phone", "short"),
    (r"通信地址|公司地址|单位地址|注册地址|收件地址|联系地址|地址|address", "联系地址", "Address", "short"),
    (r"电子邮件|联系邮箱|邮箱|电子邮箱|e-?mail(?: address)?", "联系邮箱", "Email", "short"),
    (r"项目(?:背景|概况|简介|介绍|需求|说明)|项目目标|background|project (?:background|summary|overview|objectives?)",
     "项目概况", "Project overview", "paragraph"),
    (r"实施(?:方案|计划|安排)|部署(?:计划|方案)|交付(?:方案|计划)|工作计划|implementation(?: plan)?|delivery plan",
     "实施计划", "Implementation plan", "paragraph"),
    (r"项目(?:经验|业绩|案例)|(?:类似|过往)项目(?:经历|经验|业绩|案例)|相关案例|project experience|case studies",
     "项目经验", "Project experience", "paragraph"),
)
_FIELD_PATTERNS = tuple((re.compile(pattern, re.I), zh, en, kind) for pattern, zh, en, kind in _KNOWN_FIELDS)
_HEAD_STYLE = re.compile(r"^(?:heading|title|subtitle|标题|副标题)", re.I)
_CJK = re.compile(r"[\u3400-\u9fff]")
_MONEY_COLUMN = re.compile(r"金额|报价|售价|单价|合价|造价|费用|价格|人民币|(?:^|\b)(?:price|amount|budget|fee|cost)\b", re.I)


@dataclass(frozen=True)
class _Range:
    part: int
    paragraph: int
    group: int
    start: int
    stop: int

    @property
    def identifier(self):
        return f"a{self.part}-{self.paragraph}-{self.group}-{self.start}-{self.stop}"

    def overlaps(self, other):
        return ((self.part, self.paragraph, self.group) == (other.part, other.paragraph, other.group)
                and self.start < other.stop and other.start < self.stop)


@dataclass(frozen=True)
class _Paragraph:
    part: int
    paragraph: int
    group: int
    location: str
    text: str

    def anchor(self, start, stop):
        return _Range(self.part, self.paragraph, self.group, start, stop)


@dataclass(frozen=True)
class _Candidate:
    anchor: _Range
    location: str
    text: str
    context: str
    key: str
    kind: str
    suggested: bool

    def public(self):
        return {
            "id": self.anchor.identifier, "location": self.location, "text": self.text,
            "context": self.context, "key": self.key, "label": self.key, "kind": self.kind,
            "description": _prompt(self.key, self.kind), "suggested": self.suggested,
        }


def _concept(label):
    label = _LEADING_ORDINAL.sub("", label.strip()).strip(" ：:。")
    for pattern, zh, en, kind in _FIELD_PATTERNS:
        if pattern.fullmatch(label):
            return (zh if _CJK.search(label) else en), kind
    return None


def _prompt(label, kind):
    if _CJK.search(label):
        detail = {
            "paragraph": "仅使用选中资料中的事实，补充与本节直接相关的要点。",
            "date": "填写资料中核实的日期，格式为 YYYY-MM-DD。",
            "amount": "从资料提取已确认的金额，只写数字，保留必要的小数位。",
            "short": "按选中资料中的准确名称或原文填写。",
        }[kind]
        return f"填写「{label}」。{detail}资料缺失时留待核对。"
    detail = {
        "paragraph": "Use the authorized source material to summarize facts relevant to this section.",
        "date": "Provide the verified date in YYYY-MM-DD format.",
        "amount": "Provide the verified numeric amount with the relevant decimal precision.",
        "short": "Copy the exact name or fact from the authorized sources.",
    }[kind]
    return f"Fill {label}. {detail} Leave unresolved facts for review."


def _suggestions(paragraph, heading, inside_table, column):
    value = paragraph.text
    labels = list(_LABEL.finditer(value))
    for index, label in enumerate(labels):
        concept = _concept(label["label"])
        if not concept:
            continue
        key, kind = concept
        stop = labels[index + 1].start() if index + 1 < len(labels) else len(value)
        start, stop = _outer_space(value, label.end(), stop)
        subset = value[start:stop]
        # Retain currency symbols, units, and trailing explanatory text in the template.
        if kind in {"amount", "date"}:
            pattern = _DATE if kind == "date" else _NUMBER
            match = pattern.search(subset)
            if not match:
                continue
            stop = start + match.end()
            start += match.start()
        candidate = _candidate(paragraph, start, stop, key, kind, True)
        if candidate:
            yield candidate
    if not labels and heading and not inside_table and len(value.strip()) >= 18:
        start, stop = _outer_space(value, 0, len(value))
        candidate = _candidate(paragraph, start, stop, heading, "paragraph", True)
        if candidate:
            yield candidate
    if not labels and column:
        key, kind = column
        match = (_DATE if kind == "date" else _NUMBER).search(value)
        if match:
            prefix, suffix = value[:match.start()], value[match.end():]
            if re.fullmatch(r"[\s¥￥$€£]*(?:人民币|RMB|CNY|USD)?[\s¥￥$€£]*", prefix, re.I) and re.fullmatch(
                    r"[\s¥￥$€£]*(?:元|万元|RMB|CNY|USD)?\s*", suffix, re.I):
                candidate = _candidate(paragraph, match.start(), match.end(), key, kind, True)
                if candidate:
                    yield candidate


def _outer_space(text, start, stop):
    while start < stop and text[start].isspace():
        start += 1
    while stop > start and (text[stop - 1].isspace() or text[stop - 1] in ";；|"):
        stop -= 1
    return start, stop


def _candidate(paragraph, start, stop, key, kind, suggested):
    value = paragraph.text[start:stop]
    if not value or len(value) > _MAX_SAMPLE_TEXT or _CONTROLS_OR_BRACES.search(value):
        return None
    left, right = max(0, start - 100), min(len(paragraph.text), max(start + 180, stop + 100))
    context = ("…" if left else "") + paragraph.text[left:right][:400]
    if right < len(paragraph.text) or right - left > 400:
        context += "…"
    return _Candidate(paragraph.anchor(start, stop), paragraph.location, value, context, key, kind, suggested)


def _hierarchy(paragraph, root, ns):
    parent = paragraph.parentNode
    cell = None
    while parent is not root:
        if parent is None or _local(parent, ns) in {"del", "moveFrom"}:
            return False, None
        if cell is None and _local(parent, ns) == "tc":
            cell = parent
        parent = parent.parentNode
    return True, cell


def _column_labels(table, ns):
    rows = [row for row in table.childNodes if _local(row, ns) == "tr"]
    if len(rows) < 2:
        return {}
    columns = [cell for cell in rows[0].childNodes if _local(cell, ns) == "tc"]
    if not columns or any(cell.getElementsByTagNameNS(ns, "gridSpan") for cell in columns):
        return {}
    concepts = []
    for cell in columns:
        label = "".join(map(_texts, cell.getElementsByTagNameNS(ns, "t"))).strip()
        concept = _concept(label)
        if concept and concept[1] in {"date", "amount"}:
            concepts.append(concept)
        elif _MONEY_COLUMN.search(label):
            concepts.append(("项目金额" if _CJK.search(label) else "Project amount", "amount"))
        else:
            concepts.append(None)
    labels = {}
    for row in rows[1:]:
        cells = [cell for cell in row.childNodes if _local(cell, ns) == "tc"]
        if len(cells) == len(columns) and not any(cell.getElementsByTagNameNS(ns, "gridSpan") for cell in cells):
            labels.update((cell, concept) for cell, concept in zip(cells, concepts) if concept)
    return labels


def _heading(paragraph, ns, value):
    props = next((child for child in paragraph.childNodes if _local(child, ns) == "pPr"), None)
    properties = [child for child in props.childNodes if _local(child, ns)] if props else ()
    styled = any(_local(item, ns) == "outlineLvl" or
                 (_local(item, ns) == "pStyle" and _HEAD_STYLE.match(item.getAttributeNS(ns, "val")))
                 for item in properties)
    concept = _concept(value)
    if concept and concept[1] == "paragraph":
        return True, concept[0]
    return styled, None


def _read_part(dom, part_index, candidates):
    root = dom.documentElement
    ns = root.namespaceURI
    if ns not in _WORD_NS or root.localName not in {"document", "hdr", "ftr"}:
        raise ValueError("样例缺少有效的 Word 正文部件。")
    _check_fields(dom, ns)
    if _controls(dom, ns):
        raise ValueError("样例已经包含字段，请直接导入 Word 模板。")
    section = {"document": "正文", "hdr": "页眉", "ftr": "页脚"}[root.localName]
    rows, tables = [], {}
    next_heading = None
    for index, paragraph in enumerate(dom.getElementsByTagNameNS(ns, "p")):
        included, cell = _hierarchy(paragraph, root, ns)
        if not included:
            continue
        groups = ["".join(map(_texts, group)) for group in _text_groups(paragraph, ns, ())]
        if any(_SLOT.search(text) for text in groups):
            raise ValueError("样例已经包含字段，请直接导入 Word 模板。")
        contexts = [text for text in groups if text.strip()]
        if not contexts:
            continue
        is_heading, heading = _heading(paragraph, ns, contexts[0].strip())
        if is_heading and cell is None:
            next_heading = heading
        column = None
        if cell is not None and _local(cell.parentNode.parentNode, ns) == "tbl":
            table = cell.parentNode.parentNode
            if table not in tables:
                tables[table] = _column_labels(table, ns)
            column = tables[table].get(cell)
        for group, text in enumerate(groups):
            if not 0 < len(text) <= _MAX_SAMPLE_TEXT or not text.strip():
                continue
            position = f"{'表格' if cell is not None else section} · 第 {index + 1} 段"
            entry = _Paragraph(part_index, index, group, position, text)
            candidates.extend(_suggestions(entry, None if is_heading else next_heading,
                                           cell is not None, column))
            if len(candidates) > _MAX_SOURCES:
                raise ValueError("样例中的候选字段过多，请先拆分文档。")
            if len(rows) < _MAX_SOURCES:
                rows.append(entry)
        if not is_heading and cell is None:
            next_heading = None
    return rows


def _repeated_names(rows, known):
    variants = {}
    for item in known:
        if item.kind == "short" and 4 <= len(item.text) <= 120:
            pattern = (r"(?<![A-Za-z0-9_])" + re.escape(item.text) + r"(?![A-Za-z0-9_])"
                       if item.text.isascii() else re.escape(item.text))
            variants.setdefault(item.text, set()).add((item.key, pattern))
    supports = [(key, re.compile(pattern)) for entries in variants.values() if len(entries) == 1
                for key, pattern in entries][:24]
    occupied = {}
    for item in known:
        anchor = item.anchor
        occupied.setdefault((anchor.part, anchor.paragraph, anchor.group), []).append(anchor)
    for row in rows:
        if row.part == 0:
            continue
        section = (row.part, row.paragraph, row.group)
        anchors = occupied.setdefault(section, [])
        for key, pattern in supports:
            for match in pattern.finditer(row.text):
                entry = _candidate(row, match.start(), match.end(), key, "short", True)
                if entry and not any(entry.anchor.overlaps(anchor) for anchor in anchors):
                    anchors.append(entry.anchor)
                    yield entry


def _manual(rows, known):
    used = {item.anchor for item in known}
    for row in rows:
        start, stop = _outer_space(row.text, 0, len(row.text))
        if row.anchor(start, stop) in used:
            continue
        text = row.text[start:stop]
        concept = _concept(text)
        kind = "paragraph" if len(text) > 110 else "short"
        key = concept[0] if concept else f"字段 {row.paragraph + 1}"
        entry = _candidate(row, start, stop, key, kind, False)
        if entry:
            yield entry


def _unique_keys(candidates):
    groups = {}
    used = set()
    for item in candidates:
        group = (item.key, item.kind, item.text) if item.suggested else (item.anchor,)
        if group not in groups:
            groups[group] = item.key
            suffix = 2
            while groups[group] in used:
                groups[group] = f"{item.key} {suffix}"
                suffix += 1
            used.add(groups[group])
        yield replace(item, key=groups[group])


def _analyze(data):
    if not isinstance(data, bytes) or not 0 < len(data) <= MAX_DOCX_BYTES:
        raise ValueError("请选择不超过 8 MB 的 DOCX 样例。")
    rows, known = [], []
    try:
        with ZipFile(io.BytesIO(data)) as package:
            parts = _manifest(package)
            for index, part in enumerate(parts):
                with _parse_xml(package.read(part)) as dom:
                    available = _read_part(dom, index, known)
                    rows.extend(available[:max(0, _MAX_SOURCES - len(rows))])
            for part in ("word/footnotes.xml", "word/endnotes.xml", "word/comments.xml"):
                if part in package.namelist():
                    with _parse_xml(package.read(part)) as dom:
                        _check_fields(dom, dom.documentElement.namespaceURI)
    except (BadZipFile, NotImplementedError, RuntimeError, KeyError, OSError) as error:
        raise ValueError("无法读取 Word 样例，请检查文件是否完整且未加密。") from error
    known.extend(islice(_repeated_names(rows, known), max(0, _MAX_SOURCES - len(known))))
    known.sort(key=lambda item: (item.anchor.part, item.anchor.paragraph, item.anchor.group, item.anchor.start))
    chosen = known[:MAX_WORD_FIELDS]
    chosen.extend(islice(_manual(rows, known), MAX_CANDIDATES - len(chosen)))
    return parts, list(_unique_keys(chosen))


def analyze_sample(data: bytes) -> dict:
    """Find candidate spans and associate them with an exact source document."""
    _, candidates = _analyze(data)
    return {"sha256": sha256(data).hexdigest(), "candidates": [item.public() for item in candidates]}


def _anchor_from_id(identifier):
    return _Range(*map(int, identifier[1:].split("-")))


def _resolve_key(field, peers, keys):
    key = field["key"]
    if not any(other["key"] == key and any(other[name] != field[name]
               for name in ("label", "kind", "description")) for other in peers):
        return key
    suffix = 2
    while True:
        postfix = f" {suffix}"
        candidate = key[:MAX_WORD_FIELD_NAME - len(postfix)].rstrip() + postfix
        if candidate not in keys:
            return candidate
        suffix += 1


def merge_model_suggestions(analysis, content: str | dict, *, allowed_ids=None) -> dict:
    """Attach model proposals to known spans and skip invalid or overlapping selections."""
    if isinstance(content, str):
        if len(content) > _MAX_MODEL_RESPONSE:
            raise ValueError("模型返回的字段建议过长。")
        content = content.strip()
        match = re.fullmatch(r"\x60{3}(?:json)?\s*(.*?)\s*\x60{3}", content, re.I | re.S)
        try:
            content = json.loads(match[1] if match else content)
        except (ValueError, RecursionError) as error:
            raise ValueError("模型未返回有效的字段建议。") from error
    if not isinstance(content, dict) or not isinstance(content.get("fields"), list):
        raise ValueError("模型未返回有效的字段建议。")
    rows = {row["id"]: dict(row) for row in analysis["candidates"]}
    supplied = {identifier: _anchor_from_id(identifier) for identifier in rows}
    selected = {identifier for identifier, row in rows.items() if row["suggested"]}
    permitted = supplied.keys() if allowed_ids is None else set(allowed_ids) & supplied.keys()
    seen = set()
    for proposal in content["fields"][:MAX_CANDIDATES]:
        if not isinstance(proposal, dict) or not isinstance(proposal.get("id"), str):
            continue
        identifier = proposal["id"]
        if identifier not in permitted or identifier in seen:
            continue
        seen.add(identifier)
        row = rows[identifier]
        fields = {key: proposal.get(key, row[key]) for key in ("key", "label", "kind", "description")}
        try:
            field = normalize_word_fields([fields])[0]
        except ValueError:
            continue
        anchor = supplied[identifier]
        allowed = not any(other != identifier and supplied[other].overlaps(anchor) for other in selected)
        if allowed and (identifier in selected or len(selected) < MAX_WORD_FIELDS):
            selected.add(identifier)
        original_key = row["key"]
        linked = {other for other in selected & permitted if rows[other]["key"] == original_key}
        peers = [rows[other] for other in selected - linked]
        field["key"] = _resolve_key(field, peers, {other["key"] for other in rows.values()})
        update = {key: field[key] for key in fields}
        for other in linked | {identifier}:
            rows[other].update(update)
        seen.update(linked)
        row["suggested"] = identifier in selected
    return {"sha256": analysis["sha256"], "candidates": list(rows.values())}


def _selected(candidates, fields):
    if not isinstance(fields, list) or not 1 <= len(fields) <= MAX_CANDIDATES:
        raise ValueError("请至少选择一处字段。")
    options = {item.anchor.identifier: item for item in candidates}
    metadata, selections, touched = {}, {}, set()
    for field in fields:
        if not isinstance(field, dict) or not isinstance(field.get("id"), str):
            raise ValueError("字段位置无效，请重新分析 Word 样例。")
        candidate = options.get(field["id"])
        if candidate is None or field["id"] in touched:
            raise ValueError("字段位置已变化或重复，请重新分析 Word 样例。")
        touched.add(field["id"])
        anchor = candidate.anchor
        selection = field.get("sample_text", candidate.text)
        if not isinstance(selection, str) or not selection.strip() or candidate.text.count(selection) != 1:
            raise ValueError("请在该候选项中选择一处能够唯一定位的原文。")
        offset = candidate.text.index(selection)
        anchor = replace(anchor, start=anchor.start + offset, stop=anchor.start + offset + len(selection))
        default_kind = candidate.kind if selection == candidate.text else "short"
        record = {
            "key": field.get("key", candidate.key), "kind": field.get("kind", default_kind),
            "label": field.get("label", field.get("key", candidate.key)),
            "description": field.get("description", _prompt(candidate.key, default_kind)),
        }
        record.update({key: field[key] for key in ("required", "max_length") if key in field})
        normalized = normalize_word_fields([record])[0]
        key = normalized["key"]
        if key in metadata and metadata[key] != normalized:
            raise ValueError(f"同名字段「{key}」的显示名称、类型和填写设置必须一致。")
        metadata[key] = normalized
        if len(metadata) > MAX_WORD_FIELDS:
            raise ValueError(f"单份 Word 模板最多支持 {MAX_WORD_FIELDS} 个不同字段。")
        part_selections = selections.setdefault(anchor.part, [])
        if any(anchor.overlaps(existing) for existing, _, _ in part_selections):
            raise ValueError("选择了重叠的文本范围，请取消其中一项。")
        part_selections.append((anchor, key, selection))
    return selections, metadata


def _spans(group, start, stop):
    nodes, offset = [], 0
    for node in group:
        end = offset + len(_texts(node))
        if end > max(offset, start) and stop > offset:
            nodes.append((node, max(0, start - offset), min(end, stop) - offset))
        if end >= stop:
            break
        offset = end
    return nodes


def _rewrite(package, parts, selected):
    changes = {}
    for index, entries in selected.items():
        name = parts[index]
        original = package.read(name)
        with _parse_xml(original) as dom:
            ns = dom.documentElement.namespaceURI
            paragraphs = dom.getElementsByTagNameNS(ns, "p")
            occurrences = []
            for anchor, key, sample in entries:
                nodes = _text_groups(paragraphs[anchor.paragraph], ns, ())[anchor.group]
                text = "".join(map(_texts, nodes))
                if text[anchor.start:anchor.stop] != sample:
                    raise ValueError("字段原文与预览不一致，请重新分析样例。")
                occurrences.append(_Occurrence(key, _spans(nodes, anchor.start, anchor.stop)))
            values = {item.name: "{{" + item.name + "}}" for item in occurrences}
            changes[name] = _patch_xml(original, dom, _patches(occurrences, values))
    return _write_package(package, changes)


def make_template(data: bytes, expected_sha: str, fields: list[dict]) -> tuple[bytes, list[dict]]:
    """Turn checked anchors into scalar DOCX fields without replacing other XML."""
    if not isinstance(data, bytes) or not 0 < len(data) <= MAX_DOCX_BYTES:
        raise ValueError("请选择不超过 8 MB 的 DOCX 样例。")
    if (not isinstance(expected_sha, str) or not _DIGEST.fullmatch(expected_sha)
            or not compare_digest(sha256(data).hexdigest(), expected_sha)):
        raise ValueError("样例与刚才的分析不一致，请重新选择原文件。")
    parts, candidates = _analyze(data)
    selected, metadata = _selected(candidates, fields)
    with ZipFile(io.BytesIO(data)) as package:
        output = _rewrite(package, parts, selected)
    keys = inspect_template(output)
    if set(keys) != set(metadata):
        raise ValueError("模板字段无法与原样例位置对应，请检查相邻字段。")
    return output, [metadata[key] for key in keys]
