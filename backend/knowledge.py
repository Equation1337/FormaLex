"""Account-local SQLite vault. SQLite receives authenticated ciphertext only."""

from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import scrypt
import json
import math
from pathlib import Path
import re
from secrets import token_bytes
import sqlite3
import stat
from threading import RLock
from urllib.parse import urlsplit
from uuid import uuid4

from .knowledge_crypto import AESGCM, InvalidTag
from .knowledge_search import normalize_embedding
from .profile import _ensure_data_directory


_VERSION = 1
_FORMAT = b"FormaLex knowledge vault v1\0"
_VERIFIER = b"FormaLex vault passphrase verifier"
_NONCE_BYTES = 12
_TAG_BYTES = 16
_SALT_BYTES = 16
_KINDS = frozenset(("folder", "document", "description", "data", "table"))
_NODE_ID = re.compile(r"[0-9a-f]{32}")
_MAX_ITEMS = 2000
_MAX_TITLE = 160
_MAX_DOCUMENT = 1_000_000
_MAX_DESCRIPTION = 32_000
_MAX_STRUCTURED = 512 * 1024
_MAX_RECORD = 4 * 1024 * 1024
_MAX_SELECTION = 300
_MAX_SELECTION_BYTES = 32 * 1024 * 1024
_MAX_RESEARCH_BATCH = 30


def _derive(password, salt):
    if not isinstance(password, str) or not 8 <= len(password) <= 256:
        raise ValueError("资料库密码需要 8 至 256 个字符。")
    return scrypt(password.encode("utf-8"), salt=salt, n=2**16, r=8, p=2,
                  maxmem=128 * 1024 * 1024, dklen=32)


def _seal(cipher, data, scope):
    nonce = token_bytes(_NONCE_BYTES)
    return nonce + cipher.encrypt(nonce, data, _FORMAT + scope)


def _open(cipher, blob, scope, limit):
    if not isinstance(blob, bytes) or not _NONCE_BYTES + _TAG_BYTES <= len(blob) <= (
            limit + _NONCE_BYTES + _TAG_BYTES):
        raise ValueError("资料库密文大小无效。")
    try:
        return cipher.decrypt(blob[:_NONCE_BYTES], blob[_NONCE_BYTES:], _FORMAT + scope)
    except InvalidTag:
        raise ValueError("资料库密文无法验证。") from None


def _identifier(value):
    if not isinstance(value, str) or not _NODE_ID.fullmatch(value):
        raise ValueError("资料编号无效。")
    return value


def _regular(path, *, directory=False):
    info = path.lstat()
    valid = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    redirected = getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    if not valid or redirected:
        raise ValueError("资料库存储路径无效。")


def _string(value, limit, *, multiline=False):
    if not isinstance(value, str):
        raise ValueError("资料文本格式无效。")
    if (len(value) > limit or any(
        (ord(c) < 32 and not (multiline and c in "\r\n\t"))
        or ord(c) == 127 or 0xD800 <= ord(c) <= 0xDFFF for c in value
    )):
        raise ValueError(f"资料含无效字符或超过 {limit} 字。")
    return value


def _json_bytes(value, limit):
    try:
        encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    except (ValueError, TypeError, RecursionError) as error:
        raise ValueError("资料包含无效 JSON 数据。") from error
    if len(encoded) > limit:
        raise ValueError("资料超过允许大小。")
    return encoded


def _scalar(value):
    if value is None or type(value) in (bool, int):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    return isinstance(value, str) and _string(value, 16_000, multiline=True) is not None


def _structured(value, depth=0):
    if depth > 12:
        raise ValueError("结构化资料层级过多。")
    if isinstance(value, dict):
        if len(value) > 200:
            raise ValueError("每个数据对象最多包含 200 个字段。")
        for key, item in value.items():
            _string(key, 160)
            _structured(item, depth + 1)
    elif isinstance(value, list):
        if len(value) > 2000:
            raise ValueError("每个数据列表最多包含 2,000 个项目。")
        for item in value:
            _structured(item, depth + 1)
    elif not _scalar(value):
        raise ValueError("结构化资料包含无效数据类型。")


def _content(kind, value):
    if kind == "folder":
        if value is not None:
            raise ValueError("文件夹只能包含子资料。")
    elif kind == "document":
        _string(value, _MAX_DOCUMENT, multiline=True)
    elif kind == "description":
        _string(value, _MAX_DESCRIPTION, multiline=True)
    elif kind == "data":
        if not isinstance(value, dict):
            raise ValueError("数据资料需要一个 JSON 对象。")
        _structured(value)
    elif kind == "table":
        if not isinstance(value, dict) or set(value) != {"columns", "rows"}:
            raise ValueError("表格资料需要列标题和数据行。")
        columns, rows = value["columns"], value["rows"]
        if not isinstance(columns, list) or not 1 <= len(columns) <= 40:
            raise ValueError("表格需包含 1 至 40 列。")
        for name in columns:
            if not _string(name, 160).strip():
                raise ValueError("表格列标题不能为空。")
        if len(set(columns)) != len(columns):
            raise ValueError("表格列标题不能重复。")
        if not isinstance(rows, list) or len(rows) > 2000:
            raise ValueError("表格最多接受 2,000 行。")
        for row in rows:
            if not isinstance(row, list) or len(row) != len(columns) or not all(map(_scalar, row)):
                raise ValueError("表格行内容无效或列数不一致。")
    limit = _MAX_RECORD if kind == "document" else _MAX_STRUCTURED
    return _json_bytes(value, limit)


def knowledge_text(node):
    """Produce text for a node that the caller has already authorized."""
    content = node.get("content")
    if isinstance(content, str):
        return content
    if node["kind"] == "table":
        header = " | ".join(content["columns"])
        rows = (" | ".join(str(value) if value is not None else "" for value in row)
                for row in content["rows"])
        return "\n".join((header, *rows))
    if node["kind"] == "data":
        return json.dumps(content, ensure_ascii=False, indent=2)
    return ""


def _research_document(row):
    if not isinstance(row, dict):
        raise ValueError("联网资料格式无效。")
    title = _string(row.get("title"), 640).strip()
    provider = _string(row.get("provider"), 80).strip()
    url = _string(row.get("url"), 2048).strip()
    if not title or not provider or not url.isascii() or any(char.isspace() for char in url):
        raise ValueError("联网资料缺少来源、标题或有效链接。")
    try:
        parts = urlsplit(url)
        host = parts.hostname
        if (parts.scheme != "https" or not host
                or not re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z][a-z0-9-]*", host)
                or parts.username is not None or parts.password is not None
                or parts.port not in (None, 443)):
            raise ValueError
    except ValueError:
        raise ValueError("联网资料需要有效的 HTTPS 来源链接。") from None
    url = parts._replace(netloc=host, fragment="").geturl()
    year = row.get("year")
    if year is not None and (type(year) is not int or not 1 <= year <= 9999):
        raise ValueError("联网资料的年份无效。")
    excerpt = row.get("excerpt")
    excerpt = _string("" if excerpt is None else excerpt, 12_000, multiline=True).strip()
    name = {"crossref": "Crossref", "wikimedia": "维基百科"}.get(provider, provider)
    lines = [title, f"来源：{name}", f"原文：{url}"]
    if year is not None:
        lines.append(f"年份：{year}")
    lines.extend(("", excerpt or "来源未提供摘要。"))
    origin = {"url": url, "provider": provider, "year": year}
    return title[:_MAX_TITLE], origin, _content("document", "\n".join(lines))


class KnowledgeStore:
    """One password-protected vault for a local account."""

    def __init__(self, directory):
        self.directory = Path(directory)
        self.path = self.directory / "knowledge.sqlite3"
        self._cipher = None
        self._guard = RLock()

    @contextmanager
    def _db(self, *, create=False, write=False):
        if create:
            _ensure_data_directory(self.directory)
        _regular(self.directory, directory=True)
        try:
            _regular(self.path)
        except FileNotFoundError:
            if not create:
                raise ValueError("请先创建本地资料库。") from None
        db = sqlite3.connect(self.path, timeout=5)
        try:
            with db:
                db.execute("PRAGMA trusted_schema=OFF")
                db.execute("PRAGMA temp_store=MEMORY")
                if write:
                    db.execute("PRAGMA secure_delete=ON")
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield db
        except sqlite3.DatabaseError as error:
            raise RuntimeError("本地资料库无法读取或保存。") from error
        finally:
            db.close()

    @staticmethod
    def _header(db):
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version != _VERSION:
            raise RuntimeError("资料库版本无法识别。")
        row = db.execute("SELECT salt, verifier FROM header WHERE id=1").fetchone()
        if not row or not isinstance(row[0], bytes) or len(row[0]) != _SALT_BYTES:
            raise RuntimeError("资料库头部记录不完整。")
        return row

    def _unlocked(self):
        if self._cipher is None:
            raise PermissionError("请先解锁本地资料库。")
        return self._cipher

    def status(self):
        with self._guard:
            try:
                _regular(self.directory, directory=True)
                _regular(self.path)
                exists = self.path.lstat().st_size != 0
            except FileNotFoundError:
                exists = False
            if not exists:
                self._cipher = None
                return {"exists": False, "unlocked": False}
            return {"exists": True, "unlocked": self._cipher is not None}

    def initialize(self, password):
        with self._guard:
            if self.status()["exists"]:
                raise ValueError("本地资料库已经创建，请解锁。")
            salt = token_bytes(_SALT_BYTES)
            cipher = AESGCM(_derive(password, salt))
            verifier = _seal(cipher, _VERIFIER, b"header")
            with self._db(create=True, write=True) as db:
                if db.execute("PRAGMA user_version").fetchone()[0] != 0:
                    raise ValueError("本地资料库已经创建，请解锁。")
                db.execute("CREATE TABLE header (id INTEGER PRIMARY KEY CHECK(id=1), "
                           "salt BLOB NOT NULL, verifier BLOB NOT NULL, embedding BLOB NOT NULL)")
                db.execute("CREATE TABLE item (id TEXT PRIMARY KEY, metadata BLOB NOT NULL, "
                           "content BLOB NOT NULL) WITHOUT ROWID")
                embedding = _seal(cipher, b"{}", b"embedding")
                db.execute("INSERT INTO header VALUES (1, ?, ?, ?)", (salt, verifier, embedding))
                db.execute(f"PRAGMA user_version={_VERSION}")
            self._cipher = cipher
            return self.status()

    def unlock(self, password):
        with self._guard, self._db() as db:
            salt, verifier = self._header(db)
            cipher = AESGCM(_derive(password, salt))
            try:
                if _open(cipher, verifier, b"header", len(_VERIFIER)) != _VERIFIER:
                    raise ValueError
            except ValueError:
                raise ValueError("资料库密码错误或文件损坏。") from None
            self._cipher = cipher
            return self.status()

    def lock(self):
        with self._guard:
            self._cipher = None
            return self.status()

    def embedding(self):
        with self._guard:
            cipher = self._unlocked()
            with self._db() as db:
                result = db.execute("SELECT embedding FROM header WHERE id=1").fetchone()
                if result is None:
                    raise RuntimeError("资料库头部记录不完整。")
                try:
                    return normalize_embedding(json.loads(_open(cipher, result[0], b"embedding", 4096)))
                except (ValueError, UnicodeError) as error:
                    raise RuntimeError("资料库检索设置无法验证。") from error

    def set_embedding(self, config):
        if not isinstance(config, dict) or config.keys() - {"base_url", "model", "provider"}:
            raise ValueError("资料库检索设置无效。")
        value = normalize_embedding(config)
        with self._guard:
            cipher = self._unlocked()
            blob = _seal(cipher, _json_bytes(value, 4096), b"embedding")
            with self._db(write=True) as db:
                if db.execute("UPDATE header SET embedding=? WHERE id=1", (blob,)).rowcount != 1:
                    raise RuntimeError("资料库头部记录不完整。")
            return value

    @staticmethod
    def _decode(cipher, item_id, blob, part):
        limit = _MAX_RECORD if part == b"content" else 4096
        try:
            return json.loads(_open(cipher, blob, part + b":" + item_id.encode("ascii"), limit))
        except (ValueError, UnicodeError, RecursionError) as error:
            raise RuntimeError("资料内容无法验证，请检查资料库文件。") from error

    @staticmethod
    def _metadata(db, cipher):
        entries = {}
        for item_id, payload in db.execute("SELECT id, metadata FROM item LIMIT ?", (_MAX_ITEMS + 1,)):
            _identifier(item_id)
            entry = KnowledgeStore._decode(cipher, item_id, payload, b"metadata")
            entries[item_id] = {"id": item_id, **entry}
        if len(entries) > _MAX_ITEMS:
            raise RuntimeError("资料库条目数超过上限。")
        return entries

    @staticmethod
    def _item(db, cipher, entry):
        item_id = entry["id"]
        result = db.execute("SELECT content FROM item WHERE id=?", (item_id,)).fetchone()
        if result is None:
            raise KeyError("资料不存在。")
        return {**entry, "content": KnowledgeStore._decode(cipher, item_id, result[0], b"content")}

    def list(self):
        with self._guard:
            cipher = self._unlocked()
            with self._db() as db:
                entries = self._metadata(db, cipher).values()
                return sorted(entries, key=lambda entry: (
                    entry["kind"] != "folder", entry["title"].casefold(), entry["id"]))

    def get(self, item_id):
        item_id = _identifier(item_id)
        with self._guard:
            cipher = self._unlocked()
            with self._db() as db:
                result = db.execute("SELECT metadata, content FROM item WHERE id=?", (item_id,)).fetchone()
                if not result:
                    raise KeyError("资料不存在。")
                metadata = self._decode(cipher, item_id, result[0], b"metadata")
                return {**metadata, "id": item_id,
                        "content": self._decode(cipher, item_id, result[1], b"content")}

    @staticmethod
    def _write_item(db, cipher, item_id, entry, payload):
        encoded_id = item_id.encode("ascii")
        metadata = _seal(cipher, _json_bytes(entry, 4096), b"metadata:" + encoded_id)
        encrypted = _seal(cipher, payload, b"content:" + encoded_id)
        db.execute("INSERT INTO item VALUES (?, ?, ?) ON CONFLICT(id) DO UPDATE SET "
                   "metadata=excluded.metadata, content=excluded.content",
                   (item_id, metadata, encrypted))

    def save(self, data):
        if not isinstance(data, dict):
            raise ValueError("资料格式无效。")
        supplied_id = data.get("id")
        item_id = _identifier(supplied_id) if supplied_id is not None else uuid4().hex
        kind = data.get("kind")
        if not isinstance(kind, str) or kind not in _KINDS:
            raise ValueError("资料类型无效。")
        parent_id = data.get("parent_id")
        if parent_id is not None:
            _identifier(parent_id)
        title = _string(data.get("title"), _MAX_TITLE).strip()
        if not title:
            raise ValueError("请填写资料名称。")
        value = data.get("content")
        payload = _content(kind, value)

        with self._guard:
            cipher = self._unlocked()
            with self._db(write=True) as db:
                entries = self._metadata(db, cipher)
                existing = entries.get(item_id)
                if supplied_id is not None and existing is None:
                    raise KeyError("资料不存在。")
                if existing and existing["kind"] != kind:
                    raise ValueError("已保存的资料不能改变类型。")
                if not existing and len(entries) >= _MAX_ITEMS:
                    raise ValueError(f"资料库最多保存 {_MAX_ITEMS:,} 项。")
                self._validate_parent(entries, item_id, parent_id)
                now = datetime.now(timezone.utc).isoformat(timespec="seconds")
                entry = dict(parent_id=parent_id, kind=kind, title=title,
                             created_at=existing["created_at"] if existing else now, updated_at=now)
                if existing and "origin" in existing:
                    entry["origin"] = existing["origin"]
                self._write_item(db, cipher, item_id, entry, payload)
                return {"id": item_id, **entry, "content": value}

    def import_research(self, rows, parent_id=None):
        """Store a reviewed batch from the online search cache."""
        with self._guard:
            cipher = self._unlocked()
            if not isinstance(rows, list) or not 1 <= len(rows) <= _MAX_RESEARCH_BATCH:
                raise ValueError(f"请选择 1 至 {_MAX_RESEARCH_BATCH} 条联网资料。")
            if parent_id is not None:
                _identifier(parent_id)
            documents = [_research_document(row) for row in rows]
            with self._db(write=True) as db:
                entries = self._metadata(db, cipher)
                self._validate_parent(entries, None, parent_id)
                seen = {entry["origin"]["url"] for entry in entries.values()
                        if entry["parent_id"] == parent_id and "origin" in entry}
                now = datetime.now(timezone.utc).isoformat(timespec="seconds")
                added = 0
                for title, origin, payload in documents:
                    url = origin["url"]
                    if url in seen:
                        continue
                    if len(entries) + added >= _MAX_ITEMS:
                        raise ValueError(f"资料库最多保存 {_MAX_ITEMS:,} 项。")
                    metadata = dict(parent_id=parent_id, kind="document", title=title, origin=origin,
                                    created_at=now, updated_at=now)
                    self._write_item(db, cipher, uuid4().hex, metadata, payload)
                    seen.add(url)
                    added += 1
                return {"added": added, "skipped": len(documents) - added}

    @staticmethod
    def _validate_parent(entries, item_id, parent_id):
        ancestors = {item_id}
        while parent_id is not None:
            if parent_id in ancestors:
                raise ValueError("文件夹不能移到自身或自己的子文件夹中。")
            ancestors.add(parent_id)
            parent = entries.get(parent_id)
            if not parent or parent["kind"] != "folder":
                raise ValueError("目标文件夹不存在。")
            parent_id = parent["parent_id"]

    @staticmethod
    def _descendants(entries, roots):
        children = defaultdict(list)
        for entry in entries.values():
            children[entry["parent_id"]].append(entry["id"])
        seen = set()
        stack = list(reversed(roots))
        while stack:
            item_id = stack.pop()
            if item_id in seen:
                continue
            if item_id not in entries:
                raise KeyError("所选资料不存在，请重新勾选。")
            seen.add(item_id)
            yield item_id
            stack.extend(reversed(children[item_id]))

    def delete(self, item_id, recursive=False):
        item_id = _identifier(item_id)
        if type(recursive) is not bool:
            raise ValueError("删除选项无效。")
        with self._guard:
            cipher = self._unlocked()
            with self._db(write=True) as db:
                entries = self._metadata(db, cipher)
                items = list(self._descendants(entries, [item_id]))
                if len(items) > 1 and not recursive:
                    raise ValueError("请先清空文件夹，或明确选择删除其中的资料。")
                db.executemany("DELETE FROM item WHERE id=?", ((value,) for value in items))

    def selected(self, item_ids):
        """Open only the content covered by explicit leaf or folder selections."""
        if not isinstance(item_ids, (list, tuple)) or len(item_ids) > _MAX_SELECTION:
            raise ValueError(f"请选择不超过 {_MAX_SELECTION} 项资料。")
        ids = [_identifier(item_id) for item_id in item_ids]
        if not ids:
            return []
        with self._guard:
            cipher = self._unlocked()
            with self._db() as db:
                entries = self._metadata(db, cipher)
                leaves = [item_id for item_id in self._descendants(entries, ids)
                          if entries[item_id]["kind"] != "folder"]
                if len(leaves) > _MAX_SELECTION:
                    raise ValueError(f"所选文件夹超过 {_MAX_SELECTION} 项资料，请缩小范围。")
                budget = _MAX_SELECTION_BYTES
                result = []
                for item_id in leaves:
                    entry = entries[item_id]
                    size = db.execute("SELECT length(content) FROM item WHERE id=?", (item_id,)).fetchone()[0]
                    budget -= size
                    if budget < 0:
                        raise ValueError("选中的资料过大，请缩小本次检索范围。")
                    result.append(self._item(db, cipher, entry))
                return result

