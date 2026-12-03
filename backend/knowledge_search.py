"""Rank passages from an explicitly authorized set of reusable knowledge entries."""

from collections import Counter
from dataclasses import dataclass
from math import fsum, isfinite, log1p, sqrt
import json
import re
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


_QUERY_LIMIT = 4_000
_CHUNK_SIZE = 720
_OVERLAP = 120
_MAX_CHUNKS = 8_000
_MAX_EMBEDDING_CHUNKS = 512
_EMBEDDING_BATCH = 32
_MAX_RESPONSE = 4 * 1024 * 1024
_HAN_RE = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]+")
_WORD_PART_RE = re.compile(r"([\u3400-\u9fff\uf900-\ufaff]+)")
_TOKEN_RE = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]+|[\w]+", re.U)
_STOPWORDS = frozenset(
    "a an and as at be by for from in is it of on or our that the their this to was we with you 的 了 和 与 及 或 是 在".split()
)
# Shared concepts help the built-in matcher bridge search terms and common
# Chinese or English domain vocabulary without network calls or model weights.
_CONCEPTS = (
    ("artificial-intelligence", ("人工智能", "智能化", "机器学习", "深度学习", "生成式", "大模型", "artificial intelligence", "ai", "machine learning", "deep learning", "large language model", "llm")),
    ("retrieval", ("语义检索", "向量检索", "全文搜索", "检索增强", "信息检索", "semantic search", "vector search", "retrieval", "rag")),
    ("project-experience", ("项目经验", "项目业绩", "交付案例", "交付实例", "项目案例", "类似业绩", "实施案例", "project experience", "case study", "portfolio", "past performance")),
    ("delivery-plan", ("实施计划", "实施方案", "交付计划", "实施进度", "进度安排", "里程碑", "implementation plan", "delivery schedule", "milestone", "timeline")),
    ("contract", ("合同", "协议", "法律条款", "法务条款", "标准条款", "contract", "agreement", "legal clauses", "terms and conditions")),
    ("procurement", ("招标", "投标", "采购", "竞标", "标书", "tender", "bidding", "procurement", "proposal")),
    ("organization", ("公司简介", "企业简介", "组织介绍", "单位介绍", "company profile", "about the company", "organization overview")),
    ("resume", ("个人简历", "履历", "工作经历", "任职经历", "简历", "resume", "curriculum vitae", "cv", "work history")),
    ("budget", ("预算", "报价", "项目金额", "合同金额", "成本估算", "budget", "pricing", "quotation", "cost estimate")),
    ("security", ("安全管理", "信息安全", "数据安全", "保密要求", "数据保护", "information security", "data protection", "confidentiality")),
)
_CONCEPT_RE = tuple(
    (name, re.compile("|".join(
        re.escape(alias) if _HAN_RE.search(alias) else r"(?<![a-z0-9_])" + re.escape(alias) + r"(?![a-z0-9_])"
        for alias in aliases
    ))) for name, aliases in _CONCEPTS
)


@dataclass(frozen=True)
class _Passage:
    id: str
    name: str
    kind: str
    excerpt: str
    start: int
    end: int

    def report(self, score):
        return {"id": self.id, "name": self.name, "kind": self.kind,
                "excerpt": self.excerpt, "start": self.start, "end": self.end, "score": round(score, 6)}


def _searchable_text(value):
    if isinstance(value, str):
        return value
    if value is None:
        return ""
    return json.dumps(value, ensure_ascii=False, indent=2)


def _passages(records):
    passages = []
    for record in records:
        kind = record.get("kind", record.get("type", "document"))
        if kind == "folder":
            continue
        name = record.get("name") or record.get("title", "")
        raw = _searchable_text(record.get("text", record.get("content")))
        for start in range(0, len(raw), _CHUNK_SIZE - _OVERLAP):
            end = min(len(raw), start + _CHUNK_SIZE)
            excerpt = raw[start:end]
            if excerpt.strip():
                left = start + len(excerpt) - len(excerpt.lstrip())
                right = start + len(excerpt.rstrip())
                passages.append(_Passage(record["id"], name, kind, raw[left:right], left, right))
                if len(passages) > _MAX_CHUNKS:
                    raise ValueError("所选资料太多，请缩小本次检索范围。")
            if end == len(raw):
                break
    return passages


def _features(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    words = Counter()
    for term in _TOKEN_RE.findall(text):
        for piece in _WORD_PART_RE.split(term):
            if not piece or piece in _STOPWORDS:
                continue
            if not _HAN_RE.fullmatch(piece):
                words[piece] += 1
            elif len(piece) == 1:
                words[piece] += 1
            else:
                words.update(piece[i:i + 2] for i in range(len(piece) - 1))
    for name, pattern in _CONCEPT_RE:
        if pattern.search(text):
            words["@" + name] += 1
    return words


def _lexical_scores(query, passages):
    wanted = _features(query)
    if not wanted:
        return [0.0] * len(passages)
    stats, document_frequency = [], Counter()
    title_cache = {}
    for passage in passages:
        body = _features(passage.excerpt)
        if passage.name not in title_cache:
            title_cache[passage.name] = _features(passage.name)
        title = title_cache[passage.name]
        overlap = {term: body[term] + 2 * title[term] for term in wanted if term in body or term in title}
        document_frequency.update(overlap.keys())
        stats.append((max(1, body.total() + title.total()), overlap))
    average = sum(length for length, _ in stats) / len(stats)
    corpus_size = len(stats)
    weights = {term: log1p((corpus_size - count + 0.5) / (count + 0.5)) * (1.9 if term.startswith("@") else 1)
               for term, count in document_frequency.items()}
    return [fsum(weights[term] * (2.2 * frequency) / (frequency + 1.2 * (0.25 + 0.75 * length / average))
                 for term, frequency in overlap.items()) for length, overlap in stats]


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def normalize_embedding(config):
    """Validate a local embedding setting, or return an empty setting."""
    if config is None:
        return {}
    if not isinstance(config, dict):
        raise ValueError("本机语义模型设置无效。")
    base = config.get("base_url", config.get("baseUrl", ""))
    model = config.get("model", "")
    provider = config.get("provider", "openai")
    if not isinstance(base, str) or not isinstance(model, str):
        raise ValueError("本机语义模型设置无效。")
    base, model = base.strip(), model.strip()
    if not base and not model:
        return {}
    if not base or len(base) > 500 or any(ord(c) <= 32 or ord(c) > 126 for c in base):
        raise ValueError("请填写本机语义模型地址。")
    if not model or len(model) > 180:
        raise ValueError("请填写本机语义模型名称。")
    if re.search(r"(?i)(?:^|[-:/])cloud(?:$|[-:/])", model):
        raise ValueError("语义检索只允许使用已部署到本机的模型。")
    parsed = urlsplit(base)
    port = parsed.port
    if (parsed.scheme not in {"http", "https"} or parsed.hostname not in {"localhost", "127.0.0.1", "::1"}
            or parsed.username or parsed.password or "@" in parsed.netloc or parsed.query or parsed.fragment
            or (port is not None and port == 0)):
        raise ValueError("语义模型地址只允许使用本机回环地址 127.0.0.1 或 [::1]。")
    if provider not in ("openai", "ollama"):
        raise ValueError("不支持此本机语义模型协议。")
    host = "[::1]" if parsed.hostname == "::1" else "127.0.0.1"
    if port is not None:
        host += f":{port}"
    path = parsed.path.rstrip("/")
    if provider == "ollama":
        if not path.endswith("/api/embed"):
            path = path.rstrip("/") + ("/embed" if path.endswith("/api") else "/api/embed")
    elif not path.endswith("/embeddings"):
        if path and not path.endswith("/v1"):
            raise ValueError("OpenAI 兼容语义模型地址须以 /v1 或 /embeddings 结尾。")
        path = (path or "/v1") + "/embeddings"
    return {"base_url": urlunsplit((parsed.scheme, host, path, "", "")), "model": model, "provider": provider}


def _ordered_vectors(data, count, native_ollama):
    if not isinstance(data, dict):
        raise ValueError("本机语义模型返回了无效结果。")
    if native_ollama:
        raw = data.get("embeddings")
    else:
        rows = data.get("data")
        if not isinstance(rows, list) or len(rows) != count:
            raise ValueError("本机语义模型的向量数量不匹配。")
        raw = [None] * count
        for row in rows:
            index = row.get("index") if isinstance(row, dict) else None
            if type(index) is not int or not 0 <= index < count or raw[index] is not None:
                raise ValueError("本机语义模型返回了无效的向量索引。")
            raw[index] = row.get("embedding")
    if not isinstance(raw, list) or len(raw) != count:
        raise ValueError("本机语义模型的向量数量不匹配。")
    for vector in raw:
        if (not isinstance(vector, list) or not 1 <= len(vector) <= 8_192
                or any(type(component) not in (int, float) or not -1e20 <= component <= 1e20 for component in vector)):
            raise ValueError("本机语义模型返回了无效的向量。")
        norm = sqrt(fsum(component * component for component in vector))
        if not isfinite(norm) or norm <= 0.0:
            raise ValueError("本机语义模型返回了空向量。")
        yield [component / norm for component in vector]


def _embedding_scores(query, passages, config):
    if len(passages) > _MAX_EMBEDDING_CHUNKS:
        raise ValueError("所选资料过多，建议缩小范围后进行本机语义检索。")
    # Never use environmental proxy configuration or follow redirects: these
    # inputs can contain sensitive material and are sent only to loopback.
    opener = build_opener(ProxyHandler({}), _NoRedirect())
    inputs = [query, *(f"{p.name}\n{p.excerpt}" for p in passages)]
    query_vector, scores = None, []
    for start in range(0, len(inputs), _EMBEDDING_BATCH):
        items = inputs[start:start + _EMBEDDING_BATCH]
        body = json.dumps({"model": config["model"], "input": items}, ensure_ascii=False).encode("utf-8")
        request = Request(config["base_url"], data=body, headers={"Content-Type": "application/json"}, method="POST")
        try:
            with opener.open(request, timeout=20) as response:
                result = response.read(_MAX_RESPONSE + 1)
        except (HTTPError, URLError, OSError) as error:
            if isinstance(error, HTTPError):
                error.close()
            raise RuntimeError("本机语义模型连接失败，请检查地址、模型名称和运行状态。") from None
        if len(result) > _MAX_RESPONSE:
            raise ValueError("本机语义模型的响应超出大小限制。")
        try:
            decoded = json.loads(result)
        except (ValueError, UnicodeError):
            raise ValueError("本机语义模型返回了无效结果。") from None
        for vector in _ordered_vectors(decoded, len(items), config["provider"] == "ollama"):
            if query_vector is None:
                query_vector = vector
                continue
            if len(vector) != len(query_vector):
                raise ValueError("本机语义模型返回了不一致的向量维度。")
            scores.append(fsum(a * b for a, b in zip(query_vector, vector)))
    return scores


def search_records(query, records, *, limit=8, embedding=None):
    """Return ranked excerpts and source positions from the provided records only.

    Records are supplied by the owning account after authorization. Offsets are
    Python character offsets into the original text or rendered structured data.
    No passage, query, or vectors are persisted by this module.
    """
    if not isinstance(query, str) or not query.strip() or len(query) > _QUERY_LIMIT:
        raise ValueError(f"请输入不超过 {_QUERY_LIMIT:,} 字的检索内容。")
    if type(limit) is not int or not 1 <= limit <= 30:
        raise ValueError("检索结果数量须在 1 至 30 之间。")
    embedding = normalize_embedding(embedding)
    mode = "semantic" if embedding else "local"
    passages = _passages(records)
    if not passages:
        return {"mode": mode, "results": []}
    scores = _embedding_scores(query.strip(), passages, embedding) if embedding else _lexical_scores(query, passages)
    rows, selected = [], {}
    for index in sorted(range(len(scores)), key=lambda i: scores[i], reverse=True):
        score, passage = scores[index], passages[index]
        if score <= 0.0:
            break
        siblings = selected.setdefault(passage.id, [])
        if len(siblings) >= 2 or any(min(end, passage.end) - max(start, passage.start) > _OVERLAP
                                     for start, end in siblings):
            continue
        siblings.append((passage.start, passage.end))
        rows.append(passage.report(score))
        if len(rows) == limit:
            break
    return {"mode": mode, "results": rows}
