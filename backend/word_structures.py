"""Validate user values for native Word row and list templates."""

import json
import re


MAX_REPEAT_ROWS = 100
MAX_REPEAT_ITEMS = 200
MAX_REPEAT_CELL = 4000
MAX_REPEAT_LENGTH = 20_000
_INVALID_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def _text(value):
    if not isinstance(value, str) or len(value) > MAX_REPEAT_CELL or _INVALID_XML.search(value):
        raise ValueError(f"表格单元格或列表项目需要 {MAX_REPEAT_CELL} 字以内的有效文字。")
    return value.replace("\r\n", "\n").replace("\r", "\n")


def _rows(items, columns):
    if not isinstance(columns, list) or not columns or any(not isinstance(column, str) for column in columns):
        raise ValueError("Word 表格字段缺少有效的列定义。")
    if len(items) > MAX_REPEAT_ROWS:
        raise ValueError(f"一个 Word 表格字段最多可填写 {MAX_REPEAT_ROWS} 组。")
    result = []
    for item in items:
        if not isinstance(item, dict) or any(column not in columns for column in item):
            raise ValueError("Word 表格字段需要按示例列填写每行的 JSON 对象。")
        row = {}
        for column in columns:
            cell = item.get(column, "")
            if cell is None:
                cell = ""
            elif type(cell) in (int, float, bool):
                cell = json.dumps(cell, allow_nan=False)
            row[column] = _text(cell)
        result.append(row)
    return result


def _list(items, levels):
    if not isinstance(levels, list) or not 1 <= len(levels) <= 9 or levels != list(range(len(levels))):
        raise ValueError("Word 列表字段缺少连续的有效层级定义。")
    count = 0

    def visit(nodes, depth):
        nonlocal count
        if not isinstance(nodes, list) or (nodes and depth >= len(levels)):
            raise ValueError("列表层级超过 Word 模板示例，或子列表格式无效。")
        result = []
        for node in nodes:
            count += 1
            if count > MAX_REPEAT_ITEMS:
                raise ValueError(f"一个 Word 列表字段最多可填写 {MAX_REPEAT_ITEMS} 项。")
            if isinstance(node, str):
                node = {"text": node}
            if not isinstance(node, dict) or set(node) - {"text", "children"}:
                raise ValueError("Word 列表项目需要文字，子项目请使用 children 数组。")
            row = {"text": _text(node.get("text"))}
            if "children" in node:
                children = visit(node["children"], depth + 1)
                if children:
                    row["children"] = children
            result.append(row)
        return result

    return visit(items, 0)


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("表格或列表字段不能有重复的 JSON 键。")
        result[key] = value
    return result


def normalize_repeat_value(field, value):
    """Return a canonical JSON string compatible with existing field snapshots."""
    maximum = min(field.get("max_length", MAX_REPEAT_LENGTH), MAX_REPEAT_LENGTH)
    if isinstance(value, str):
        value = value.strip()
        if not value:
            return ""
        if len(value) > maximum:
            raise ValueError(f"表格或列表内容超过 {maximum} 字。")
        try:
            value = json.loads(value, object_pairs_hook=_unique_pairs)
        except (json.JSONDecodeError, RecursionError) as error:
            raise ValueError("表格或列表字段需要有效 JSON 数组。") from error
    if not isinstance(value, list):
        raise ValueError("表格或列表字段需要 JSON 数组。")
    if field["kind"] == "rows":
        normalized = _rows(value, field.get("columns"))
    elif field["kind"] == "list":
        normalized = _list(value, field.get("levels"))
    else:
        raise ValueError("Word 重复字段类型无效。")
    text = json.dumps(normalized, ensure_ascii=False, separators=(",", ":")) if normalized else ""
    if len(text) > maximum:
        raise ValueError(f"表格或列表内容超过 {maximum} 字。")
    return text
