"""Per-account writing templates and declarative extensions."""

import copy
import json
import re
import threading
import uuid
from pathlib import Path

from .profile import PLUGINS, SKILLS, _ensure_data_directory, _save_json


_SKILL_STAGES = {"research", "outline", "draft", "review", "revision", "all"}
_PLUGIN_STAGES = {"draft", "revision", "both"}
_COLLECTIONS = {"template": "templates", "skill": "skills", "plugin": "plugins"}
_EXTENSION_KINDS = ("skill", "plugin")
_EXTENSION_COLLECTIONS = tuple(_COLLECTIONS[kind] for kind in _EXTENSION_KINDS)
_BUILTINS = {"skills": SKILLS, "plugins": PLUGINS}
_BUILTIN_ENGLISH = {
    "citations": ("Citation tracking", "Connect statements to the project's sources and references."),
    "outline": ("Outline planning", "Organize sections and arguments around the writing brief."),
    "proofread": ("Proofreading", "Review structure, citations, and incomplete content."),
    "latex": ("LaTeX typesetting", "Export editable TeX and typeset with a local engine."),
    "readAloud": ("Read aloud", "Preview voices and listen to manuscripts."),
}
_BUILTIN_STAGES = {"citations": "draft", "outline": "outline", "proofread": "review",
                   "latex": "export", "readAloud": "reading"}
_ENTRY_ID = re.compile(r"[0-9a-f]{32}")
_PRESET_ROWS = (
    (
        "report", "工作报告", "Progress report", "汇报项目进展、成果、风险和下一步计划。",
        ("背景与目标", "本期进展", "成果与影响", "问题与风险", "下一步计划"),
        ("Background and goals", "Progress", "Outcomes", "Risks and blockers", "Next steps"),
        "区分事实、判断和计划。说明指标的口径、时间范围和责任人。",
        r"工作报告|项目进展|进度[汇报]|周报|月报|述职|progress report|status report|weekly report",
    ),
    (
        "research", "研究综述", "Research review", "整理文献、比较主要发现并说明证据边界。",
        ("摘要", "研究问题与范围", "资料来源与方法", "主题与证据", "争议与局限", "结论与资料"),
        ("Abstract", "Question and scope", "Sources and methods", "Themes and evidence",
         "Debates and limitations", "Conclusion and references"),
        "按主题综合文献，保留资料编号，明确区分原文结论与作者推断，避免虚构出处。",
        r"研究综述|文献综述|论文|调研|研究|research|literature review|academic|survey",
    ),
    (
        "proposal", "项目方案", "Project proposal", "把目标、实施安排和验收条件写清楚。",
        ("目标与范围", "背景与现状", "实施方案", "资源与时间表", "风险与应对", "验收条件"),
        ("Goals and scope", "Background", "Approach", "Resources and schedule", "Risks", "Acceptance criteria"),
        "明确交付物、负责人和里程碑。把建议与验收标准具体化，标记仍需确认的事项。",
        r"项目方案|申报|提案|计划|方案|proposal|project plan|roadmap",
    ),
    (
        "minutes", "会议纪要", "Meeting minutes", "记录议题、决议和可跟踪的待办。",
        ("会议信息", "议题与讨论", "决议", "行动项", "待确认事项"),
        ("Meeting details", "Agenda and discussion", "Decisions", "Action items", "Open questions"),
        "为行动项记录负责人和期限。仅将实际达成一致的内容列为决议。",
        r"会议纪要|会议记录|议程|meeting minutes|meeting notes|agenda",
    ),
    (
        "experiment", "实验记录", "Experiment report", "记录可复现条件、结果、误差和局限。",
        ("实验目的", "设备与材料", "步骤与条件", "原始结果", "分析与误差", "结论"),
        ("Objective", "Materials and apparatus", "Procedure and conditions", "Observations", "Analysis", "Conclusion"),
        "保留单位、对照条件和观察时间，区分原始记录与分析，标记无法验证的数据。",
        r"实验记录|实验报告|实验|测试报告|experiment|lab report|test report",
    ),
    (
        "interview", "访谈提纲", "Interview guide", "按对象和目标安排访谈问题与追问。",
        ("访谈目标", "对象与场景", "开场与说明", "核心问题", "追问与线索", "记录整理"),
        ("Goals", "Participants and context", "Opening", "Core questions", "Follow-ups", "Recording"),
        "问题保持开放和中立，同时标记备用追问和需要征得同意的环节。",
        r"访谈提纲|访谈|采访|interview|focus group",
    ),
    (
        "brief", "通用写作简报", "Writing brief", "适合需要明确对象、正文要点及交付物的文稿。",
        ("写作目标", "背景与读者", "主要内容", "依据与示例", "结论与行动"),
        ("Writing goals", "Context and audience", "Main points", "Evidence and examples", "Conclusion and actions"),
        "根据目标读者调整术语和篇幅。针对每个章节明确要点，并标记仍需补齐的资料。",
        r"简报|说明|brief",
    ),
)
_STORE_LOCK = threading.RLock()
_REQUEST_FIELD = re.compile(
    r"(?<!\w)(?:(?P<title>模板名称|标题|template[ \t]+name|title)"
    r"|(?P<sections>章节|目录|结构|sections|outline)"
    r"|用途|目标|目的|受众|读者|对象|篇幅|字数|格式|语言|语气|风格|约束|要求|备注"
    r"|purpose|audience|target[ \t]+readers|length|format|language|tone|style|requirements|notes)"
    r"[ \t]*[:：][ \t]*",
    re.I,
)
_REQUEST_SENTENCE_END = re.compile(r"[。！？!?\r\n]|\.(?=[ \t]|$)")


def _text(value, field, limit, *, required=False, strip=True):
    if not isinstance(value, str):
        raise ValueError(f"{field}需要填写文本。")
    if len(value) > limit:
        raise ValueError(f"{field}最多支持 {limit} 个字符。")
    if any(ord(char) < 32 and char not in "\n\r\t" for char in value) or "\x7f" in value:
        raise ValueError(f"{field}含无效字符。")
    value.encode("utf-8")
    value = value.strip() if strip else value
    if required and not value:
        raise ValueError(f"{field}不能为空。")
    return value


def _name(value):
    value = _text(value, "名称", 120, required=True)
    if any(char in value for char in "\n\r\t"):
        raise ValueError("名称应填写在一行内。")
    return value


def _template_outline(sections, english=False):
    detail = "[Add the material for this section.]" if english else "［在此填写本节内容］"
    rows = ["# {{title}}", "", "{{brief}}", ""]
    for section in sections:
        rows.extend((f"## {section}", "", detail, ""))
    rows.extend(("{{sources}}", ""))
    return "\n".join(rows).strip()


def _preset(row, language):
    key, name, english_name, description, sections, english_sections, instructions, _ = row
    english = language in {"en", "en-US"}
    return {
        "id": f"preset-{key}",
        "name": english_name if english else name,
        "description": ("A reusable structure for " + english_name.lower() + " documents.") if english else description,
        "outline": _template_outline(english_sections if english else sections, english),
        "instructions": (
            "Preserve the section structure. Ground claims in the available sources and mark missing evidence."
            if english else instructions
        ),
        "builtin": True,
    }


def normalize_template(candidate):
    """Validate a generated or imported template before exposing or storing it."""
    if isinstance(candidate, str):
        candidate = _text(candidate, "模板结果", 48000, required=True)
        fenced = re.fullmatch(r"\x60{3}(?:json)?[ \t]*\r?\n(.*)\r?\n\x60{3}", candidate, flags=re.S | re.I)
        try:
            candidate = json.loads(fenced[1] if fenced else candidate)
        except json.JSONDecodeError:
            raise ValueError("模板结果需要是有效的 JSON 对象。") from None
    if not isinstance(candidate, dict):
        raise ValueError("模板内容需要是 JSON 对象。")
    return {
        "name": _name(candidate.get("name", candidate.get("title", ""))),
        "description": _text(candidate.get("description", ""), "模板说明", 1000),
        "outline": _text(candidate.get("outline", candidate.get("markdown", candidate.get("template", ""))),
                         "模板骨架", 24000, required=True),
        "instructions": _text(candidate.get("instructions", candidate.get("prompt", "")), "模板指令", 12000),
    }


def _request_fields(requirements):
    """Extract named writing fields from either a sentence or a multiline brief."""
    matches = list(_REQUEST_FIELD.finditer(requirements))
    result = {}
    for index, match in enumerate(matches):
        field = match.lastgroup
        if not field or field in result:
            continue
        end = matches[index + 1].start() if index + 1 < len(matches) else len(requirements)
        value = _REQUEST_SENTENCE_END.split(requirements[match.end():end], maxsplit=1)[0]
        if field == "title":
            value = re.split(r"[;；]", value, maxsplit=1)[0]
        result[field] = value.strip(" \t,，、;；")
    return result


def local_template(requirements, language=None):
    """Build an editable template from the user's requested form and sections."""
    requirements = _text(requirements, "模板需求", 8000, required=True)
    english = language in {"en", "en-US"} or (language is None and not re.search(r"[\u3400-\u9fff]", requirements))
    row = next((item for item in _PRESET_ROWS if re.search(item[-1], requirements, flags=re.I)), _PRESET_ROWS[-1])
    template = _preset(row, "en" if english else "zh")
    fields = _request_fields(requirements)
    requested_title = fields.get("title", "").strip('"“”「」')[:120].strip()
    if requested_title:
        template["name"] = requested_title
    else:
        template["name"] += " Template" if english else "模板"
    explicit_sections = fields.get("sections")
    numbered_sections = re.findall(r"(?m)^[ \t]*(?:#{1,6}[ \t]+|\d{1,2}[.、)）][ \t]*)([^\n]{1,80})$", requirements)
    sections = numbered_sections
    if explicit_sections:
        parts = re.split(r"[,，;；、|]", explicit_sections)
        sections = [part.strip() for part in parts if part.strip()]
    if not sections:
        enumerated = re.search(
            r"(?i)(?:包含|包括|涵盖|sections?\s+(?:for|include|cover))\s*[:：]?\s*([^。.!?？！\n]+)",
            requirements,
        )
        if enumerated:
            parts = [part.strip() for part in re.split(r"[,，;；、|]", enumerated[1]) if part.strip()]
            if 2 <= len(parts) <= 24 and all(len(part) <= 50 for part in parts):
                sections = parts
    sections = list(dict.fromkeys(section.strip()[:80] for section in sections if section.strip()))[:24]
    if sections:
        template["outline"] = _template_outline(sections, english)
    template["description"] = " ".join(requirements.split())[:220]
    heading = "## User requirements" if english else "## 用户需求"
    template["instructions"] += f"\n\n{heading}\n{requirements}"
    return normalize_template(template)


def _enabled(value):
    if not isinstance(value, bool):
        raise ValueError("启用状态需要使用布尔值。")
    return value


def _skill(payload):
    stage = payload.get("stage", "all")
    if not isinstance(stage, str) or stage not in _SKILL_STAGES:
        raise ValueError("技能阶段无效。")
    return {
        "name": _name(payload.get("name", payload.get("title", ""))),
        "description": _text(payload.get("description", ""), "技能说明", 1000),
        "stage": stage,
        "instructions": _text(payload.get("instructions", payload.get("prompt", "")),
                              "技能指令", 12000, required=True),
        "enabled": _enabled(payload.get("enabled", True)),
    }


def _plugin(payload):
    stage = payload.get("stage", "both")
    if not isinstance(stage, str) or stage not in _PLUGIN_STAGES:
        raise ValueError("插件阶段无效。")
    operations = payload.get("operations")
    if not isinstance(operations, list) or not 1 <= len(operations) <= 20:
        raise ValueError("插件需要包含 1 至 20 个操作。")
    normalized = []
    for operation in operations:
        if not isinstance(operation, dict):
            raise ValueError("插件操作需要是对象。")
        name = operation.get("op")
        if name == "replace" and set(operation) <= {"op", "find", "replace"}:
            normalized.append({
                "op": "replace",
                "find": _text(operation.get("find", ""), "查找文字", 4096, required=True, strip=False),
                "replace": _text(operation.get("replace", ""), "替换文字", 4096, strip=False),
            })
        elif name == "append" and set(operation) <= {"op", "text"}:
            normalized.append({"op": "append", "text": _text(operation.get("text", ""), "追加文字", 8192, required=True)})
        else:
            raise ValueError("插件操作应为字面量 replace 或 append。")
    return {
        "name": _name(payload.get("name", payload.get("title", ""))),
        "description": _text(payload.get("description", ""), "插件说明", 1000),
        "stage": stage,
        "operations": normalized,
        "enabled": _enabled(payload.get("enabled", True)),
    }


def _normalize(kind, payload):
    if not isinstance(payload, dict):
        raise ValueError("条目需要是 JSON 对象。")
    validators = {"template": normalize_template, "skill": _skill, "plugin": _plugin}
    if not isinstance(kind, str) or kind not in validators:
        raise ValueError("条目类型无效。")
    return validators[kind](payload)


def _split_frontmatter(content):
    """Read only recognized Markdown metadata. Import never loads a YAML object."""
    match = re.match(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", content, flags=re.S)
    if not match:
        return {}, content
    lines = match[1].splitlines()
    fields = {}
    index = 0
    while index < len(lines):
        field = re.fullmatch(r"(name|title|description|stage):[ \t]*(.*)", lines[index])
        index += 1
        if not field:
            continue
        key, value = field.groups()
        if value and value[0] in "|>" and value.rstrip("+-") in {"|", ">"}:
            folded = value[0] == ">"
            block = []
            while index < len(lines) and (not lines[index] or lines[index][0] in " \t"):
                block.append(lines[index].strip())
                index += 1
            value = (" " if folded else "\n").join(block).strip()
        elif len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        fields[key] = value
    return fields, content[match.end():].strip()


def import_package(kind, content, filename=""):
    """Parse a single UTF-8 package uploaded by the current user."""
    if not isinstance(kind, str) or kind not in _COLLECTIONS:
        raise ValueError("条目类型无效。")
    content = _text(content, "导入文件", 256000, required=True).removeprefix("\ufeff").lstrip()
    filename = _text(filename, "文件名", 260)
    suffix = Path(filename).suffix.lower()
    if suffix == ".json" or content.startswith(("{", "[")):
        try:
            payload = json.loads(content)
        except json.JSONDecodeError:
            raise ValueError("导入文件不是有效的 JSON。") from None
        if not isinstance(payload, dict):
            raise ValueError("导入包需要包含一个 JSON 对象。")
        if "kind" in payload and payload["kind"] not in (kind, _COLLECTIONS.get(kind)):
            raise ValueError("文件类型与当前分类不匹配。")
        payload = payload.get("data", payload)
    elif kind in {"template", "skill"} and suffix in {"", ".md", ".markdown", ".txt"}:
        fields, body = _split_frontmatter(content)
        heading = re.search(r"(?m)^#[ \t]+([^\n]+)", body)
        fallback = "导入的写作技能" if kind == "skill" else "导入的模板"
        stem = Path(filename).stem
        name = fields.get("name") or fields.get("title") or (
            heading[1].strip() if heading else stem if stem and stem.lower() != "skill" else fallback
        )
        payload = {"name": name, "description": fields.get("description", "")}
        if kind == "skill":
            payload.update(stage=fields.get("stage", "all"), instructions=body)
        else:
            payload["outline"] = body
    else:
        raise ValueError("请使用 FormaLex 插件 JSON 包。")
    return _normalize(kind, payload)


def apply_plugins(text, plugins, stage, limit=240000):
    """Apply ordered, literal operations to the draft inside the account session."""
    for plugin in plugins:
        if plugin.get("builtin") or not plugin["enabled"] or plugin["stage"] not in {stage, "both"}:
            continue
        for operation in plugin["operations"]:
            if operation["op"] == "replace":
                before, after = operation["find"], operation["replace"]
                growth = text.count(before) * (len(after) - len(before))
                if len(text) + growth > limit:
                    raise ValueError(f"插件「{plugin['name']}」的替换结果超过文稿长度限制。")
                text = text.replace(before, after)
            else:
                current = text.rstrip()
                suffix = operation["text"]
                if "\n\n" + suffix + "\n\n" in "\n\n" + current + "\n\n":
                    continue
                separator = "\n\n" if current else ""
                if len(current) + len(separator) + len(suffix) > limit:
                    raise ValueError(f"插件「{plugin['name']}」的追加结果超过文稿长度限制。")
                text = current + separator + suffix
    return text


def _validate_builtin_flags(flags):
    if not isinstance(flags, dict) or any(group not in _BUILTINS for group in flags):
        raise ValueError("内置扩展开关格式无效。")
    for group, values in flags.items():
        if not isinstance(values, dict) or any(
            identifier not in _BUILTINS[group] or type(enabled) is not bool
            for identifier, enabled in values.items()
        ):
            raise ValueError("内置扩展开关格式无效。")


def _builtin_flags(data):
    saved = data.get("builtin", {})
    try:
        _validate_builtin_flags(saved)
    except ValueError as exc:
        raise RuntimeError("内置扩展设置文件格式无效。") from exc
    return {group: {identifier: saved.get(group, {}).get(identifier, True) for identifier in rows}
            for group, rows in _BUILTINS.items()}


def _builtin_entry(group, identifier, enabled, language):
    labels = _BUILTIN_ENGLISH[identifier] if language in {"en", "en-US"} else _BUILTINS[group][identifier]
    return {"id": identifier, "name": labels[0], "description": labels[1],
            "stage": _BUILTIN_STAGES[identifier], "enabled": enabled, "builtin": True}


def _extension_entries(data, language):
    enabled = _builtin_flags(data)
    return {
        group: [_builtin_entry(group, identifier, flag, language) for identifier, flag in flags.items()]
               + list(data[group].values())
        for group, flags in enabled.items()
    }


class StudioStore:
    """Keep templates per account and installed extensions shared by the workspace."""

    def __init__(self, account_data_dir, language="zh", shared_dir=None):
        self.directory = Path(account_data_dir)
        self.path = self.directory / "studio.json"
        self.shared_path = None if shared_dir is None else Path(shared_dir) / "extensions.json"
        self.language = language

    @staticmethod
    def _read_catalog(path, kinds):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or data["version"] != 1:
                raise ValueError
            for kind in kinds:
                rows = data[_COLLECTIONS[kind]]
                if not isinstance(rows, dict):
                    raise ValueError
                for key, row in rows.items():
                    if not _ENTRY_ID.fullmatch(key) or row != {**_normalize(kind, row), "id": key, "builtin": False}:
                        raise ValueError
            return data
        except FileNotFoundError:
            return None
        except (KeyError, TypeError, ValueError) as exc:
            raise RuntimeError("模板与扩展文件格式无效，请恢复有效备份后再试。") from exc

    def _load(self):
        data = self._read_catalog(self.path, _COLLECTIONS)
        return data if data is not None else {collection: {} for collection in _COLLECTIONS.values()}

    @staticmethod
    def _write(path, data):
        _ensure_data_directory(path.parent)
        _save_json(path, {"version": 1, **data})

    def _legacy_catalogs(self, migrated):
        if self.directory.name not in migrated:
            yield self.path
        workspaces = self.shared_path.parent / "workspaces"
        try:
            root = workspaces.resolve()
            for sibling in sorted(workspaces.iterdir()):
                if sibling == self.directory or sibling.name in migrated or not _ENTRY_ID.fullmatch(sibling.name):
                    continue
                old_file = sibling / self.path.name
                try:
                    # Skip redirected directories and files in inactive profiles.
                    if old_file.resolve() == root / sibling.name / self.path.name:
                        yield old_file
                except (OSError, RuntimeError):
                    continue
        except OSError:
            # An inaccessible inactive profile must not prevent the current one opening.
            return

    @staticmethod
    def _validate_extension_ids(record):
        if not isinstance(record, dict) or set(record) != set(_EXTENSION_COLLECTIONS):
            raise ValueError
        for ids in record.values():
            if not isinstance(ids, list) or not all(isinstance(i, str) and _ENTRY_ID.fullmatch(i) for i in ids):
                raise ValueError

    def _read_shared(self):
        shared = self._read_catalog(self.shared_path, _EXTENSION_KINDS)
        if shared is None:
            shared = {"skills": {}, "plugins": {}, "migrated": [], "removed": {"skills": [], "plugins": []}}
        try:
            self._validate_extension_ids(shared["removed"])
            if not isinstance(shared["migrated"], list) or not all(isinstance(i, str) for i in shared["migrated"]):
                raise ValueError
        except (ValueError, KeyError) as exc:
            raise RuntimeError("共享扩展目录格式无效，请恢复有效备份后再试。") from exc
        return shared

    def _load_shared(self):
        shared = self._read_shared()
        migrations = set(shared["migrated"])
        removed = {collection: set(shared["removed"][collection]) for collection in _EXTENSION_COLLECTIONS}
        changed = False
        for old_file in self._legacy_catalogs(migrations):
            account_id = old_file.parent.name
            try:
                data = self._read_catalog(old_file, _EXTENSION_KINDS)
            except (OSError, RuntimeError):
                # Try unreadable legacy catalogs again later. The account's full
                # library still reports errors when it reads its own studio.json.
                continue
            if data is None or not any(data[collection] for collection in _EXTENSION_COLLECTIONS):
                continue
            migrations.add(account_id)
            shared["migrated"].append(account_id)
            for collection in _EXTENSION_COLLECTIONS:
                for entry_id, row in data[collection].items():
                    if entry_id not in removed[collection]:
                        shared[collection].setdefault(entry_id, row)
            changed = True
        if changed:
            self._write(self.shared_path, shared)
        return shared

    def _data_for(self, collection):
        if collection != "templates" and self.shared_path is not None:
            return self.shared_path, self._load_shared()
        return self.path, self._load()

    def legacy_selection(self):
        """Return the extensions an old project inherited from its original account."""
        with _STORE_LOCK:
            # Legacy account rows are retained as the upgrade snapshot. Project
            # reads do not depend on access to, or migration of, the shared catalog.
            try:
                data = self._read_catalog(self.path, _EXTENSION_KINDS) or {}
            except (OSError, RuntimeError):
                data = {}
            return {collection: [row["id"] for row in data.get(collection, {}).values() if row["enabled"]]
                    for collection in _EXTENSION_COLLECTIONS}

    def builtin_flags(self):
        with _STORE_LOCK:
            data = self._read_catalog(self.shared_path or self.path, ())
            return _builtin_flags(data or {})

    def set_builtin_flags(self, changes):
        _validate_builtin_flags(changes)
        with _STORE_LOCK:
            path = self.shared_path or self.path
            data = self._load() if self.shared_path is None else self._read_shared()
            current = _builtin_flags(data)
            updated = {group: {**flags, **changes.get(group, {})} for group, flags in current.items()}
            if updated != current:
                data["builtin"] = updated
                self._write(path, data)
            return updated

    def list_extensions(self, language=None):
        with _STORE_LOCK:
            data = self._load() if self.shared_path is None else self._load_shared()
            return _extension_entries(data, language or self.language)

    @staticmethod
    def _collection(kind):
        if not isinstance(kind, str) or kind not in _COLLECTIONS:
            raise ValueError("条目类型无效。")
        return _COLLECTIONS[kind]

    def list(self, language=None):
        with _STORE_LOCK:
            data = self._load()
            templates = [_preset(row, language or self.language) for row in _PRESET_ROWS]
            templates.extend(data["templates"].values())
            catalog = data if self.shared_path is None else self._load_shared()
            return {"templates": templates, **_extension_entries(catalog, language or self.language)}

    def get_template(self, entry_id, language=None):
        entry_id = _text(entry_id, "模板编号", 64, required=True)
        for row in _PRESET_ROWS:
            if entry_id == "preset-" + row[0]:
                return _preset(row, language or self.language)
        with _STORE_LOCK:
            return self._load()["templates"][entry_id]

    def save(self, kind, payload):
        collection = self._collection(kind)
        if not isinstance(payload, dict):
            raise ValueError("条目需要是 JSON 对象。")
        entry_id = _text(payload.get("id", ""), "条目编号", 64)
        if entry_id.startswith("preset-"):
            raise ValueError("内置模板可另存为自定义副本。")
        if entry_id in _BUILTINS.get(collection, {}):
            raise ValueError("内置扩展只支持启用和停用。")
        row = _normalize(kind, payload)
        with _STORE_LOCK:
            path, data = self._data_for(collection)
            if entry_id and entry_id not in data[collection]:
                raise KeyError(entry_id)
            entry_id = entry_id or uuid.uuid4().hex
            limit = 100 if path == self.path else 1000
            if entry_id not in data[collection] and len(data[collection]) >= limit:
                raise ValueError(f"该分类最多可保存 {limit} 个自定义条目。")
            row.update(id=entry_id, builtin=False)
            data[collection][entry_id] = row
            self._write(path, data)
            return copy.deepcopy(row)

    def delete(self, kind, entry_id):
        collection = self._collection(kind)
        entry_id = _text(entry_id, "条目编号", 64, required=True)
        if entry_id.startswith("preset-"):
            raise ValueError("内置模板由应用提供，可删除自定义副本。")
        if entry_id in _BUILTINS.get(collection, {}):
            raise ValueError("内置扩展可以停用。")
        with _STORE_LOCK:
            path, data = self._data_for(collection)
            removed = data[collection].pop(entry_id)
            if path == self.shared_path:
                data["removed"][collection].append(entry_id)
            self._write(path, data)
            return removed

    def set_enabled(self, kind, entry_id, enabled, language=None):
        collection = self._collection(kind)
        if kind == "template":
            raise ValueError("模板可在项目中选择使用。")
        entry_id = _text(entry_id, "条目编号", 64, required=True)
        enabled = _enabled(enabled)
        if entry_id in _BUILTINS[collection]:
            flags = self.set_builtin_flags({collection: {entry_id: enabled}})
            return _builtin_entry(collection, entry_id, flags[collection][entry_id],
                                  language or self.language)
        with _STORE_LOCK:
            path, data = self._data_for(collection)
            row = data[collection][entry_id]
            if row["enabled"] != enabled:
                row["enabled"] = enabled
                self._write(path, data)
            return row
