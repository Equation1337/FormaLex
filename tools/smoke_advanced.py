"""Exercise encrypted knowledge, Word reverse templating, and native repeats over HTTP."""

import argparse
import base64
from contextlib import contextmanager
import io
import json
import os
from pathlib import Path
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

from smoke import local_app, mock_model, set_model
from smoke_word import AMOUNT, CLIENT, DATE, FIXED_MARKER, NS, PLAN, REL_NS, WORD_NS
from smoke_word import fixture_package, head, suggest_with_model, word_parts


_PAST_CLIENT = "Historical Orchid Company"
_PAST_PLAN = "先清点原有设备，在第二个工作日核对部署状态并核实验收记录。"
_PRIVATE_TITLE = "PRIVATE_VAULT_HEADING_944"
_PRIVATE_TEXT = "PRIVATE_VAULT_SECRET_922"
_PASSWORD = "test-only local vault password"
_ROWS = "报价明细"
_LIST = "实施阶段"
_QUOTE = {"columns": ["工作项", "单价", "备注"],
          "rows": [["一期设备", 320, "优先"], ["附加安装", 79.5, "加固"]]}


def _encoded(data):
    return base64.b64encode(data).decode("ascii")


def _document_package(parts):
    output = io.BytesIO()
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as package:
        for part, value in parts.items():
            package.writestr(part, value)
    return output.getvalue()


def _historical_sample():
    parts = word_parts(fixture_package())
    document = parts["word/document.xml"].decode()
    document = document.replace("{{委", _PAST_CLIENT).replace("托方}}（留档）", "")
    document = document.replace("{{" + PLAN + "}}", f"{PLAN}：{_PAST_PLAN}")
    document = document.replace("{{" + DATE + "}}", f"{DATE}：2025-11-23")
    document = document.replace("{{" + AMOUNT + "}}", f"{AMOUNT}：￥ 3500.01 元")
    fixed = "".join(f"<w:p><w:r><w:t>Fixed context paragraph number {i}.</w:t></w:r></w:p>"
                    for i in range(44))
    parts["word/document.xml"] = document.replace("<w:sectPr>", fixed + "<w:sectPr>").encode()
    parts["word/header1.xml"] = parts["word/header1.xml"].decode().replace("{{" + CLIENT + "}}", _PAST_CLIENT).encode()
    return _document_package(parts)


def _save_values(request, route, project, values):
    changes = {key: {"value": value, "status": "confirmed"} for key, value in values.items()}
    return request(route + "/word-fields", {"expected_version": head(project), "changes": changes})


def _new_word_project(request, template, title):
    project = request("/api/projects", {"title": title, "word_template_id": template["id"]})
    return project, "/api/projects/" + project["id"]


def exercise_reverse(request):
    sample = _historical_sample()
    upload = {"data": _encoded(sample), "filename": "completed-sample.docx", "name": "Reverse fixture"}
    request("/api/word/reverse/analyze", upload, expected=409)
    analysis = request("/api/word/reverse/analyze", {**upload, "inspect": True})
    proposals = analysis["candidates"]
    assert len(proposals) > 42 and len(analysis["sha256"]) == 64
    assert not any(item["suggested"] for item in proposals)
    requested = {_PAST_CLIENT, _PAST_PLAN, "2025-11-23", "3500.01"}
    known = [item for item in proposals if item["text"] in requested]
    assert {item["kind"] for item in known} == {"short", "date", "amount", "paragraph"}
    assert len([item for item in known if item["text"] == _PAST_CLIENT]) == 2
    # The model can suggest metadata only for anchors disclosed in the preview.
    reply = {"fields": []}
    with mock_model(reply) as (endpoint, calls):
        set_model(request, endpoint, "reverse-fixture")
        shown = request("/api/word/reverse/analyze", {**upload, "preview": True})
        preview = shown["preview"]
        bounded = preview["payload"]["candidates"]
        assert not calls and len(bounded) == 42
        allowed_ids = {item["id"] for item in bounded}
        assert {item["id"] for item in known} <= allowed_ids
        excluded = next(item for item in proposals if item["id"] not in allowed_ids)
        reply["fields"] = [
            {**{k: item[k] for k in ("id", "key", "label", "kind")}, "description": "核对选中资料中的证据。"}
            for item in known
        ] + [{"id": excluded["id"], "label": "Outside the selected model context."},
             {"id": "unknown-location", "key": "Untrusted"}]
        assisted = request("/api/word/reverse/analyze", {
            **upload, "confirmed": True, "preview_token": preview["token"],
        })
        assert len(calls) == 1
        path, body = calls[0]
        assert path == "/v1/chat/completions"
        assert json.loads(body["messages"][-1]["content"]) == preview["payload"]
        result = {item["id"]: item for item in assisted["candidates"]}
        suggested = [item for item in result.values() if item["suggested"]]
        assert {item["id"] for item in suggested} == {item["id"] for item in known}
        assert all(item["description"] == "核对选中资料中的证据。" for item in suggested)
        assert not result[excluded["id"]]["suggested"] and "unknown-location" not in result

    set_model(request, "https://forbidden.invalid/v1", "remote-test")
    request("/api/word/reverse/suggest", {**upload, "sha256": analysis["sha256"]}, expected=409)
    cloud = request("/api/word/reverse/suggest", {**upload, "sha256": analysis["sha256"], "preview": True})
    assert cloud["preview"]["endpoint"].startswith("https://forbidden.invalid/")

    save = {**upload, "sha256": analysis["sha256"], "fields": suggested}
    request("/api/word/reverse/save", {**save, "sha256": "0" * 64}, expected=400)
    request("/api/word/reverse/save", {**save, "fields": [{"id": "unknown-location", "key": "No"}]}, expected=400)
    template = request("/api/word/reverse/save", save)["item"]
    project, route = _new_word_project(request, template, "Reverse reuse output")
    data = {"short": "New Fixture Company", "date": "2026-02-10",
            "amount": "561.90", "paragraph": "New Plan Acceptance Paragraph"}
    updated = _save_values(request, route, project, {field["key"]: data[field["kind"]] for field in template["fields"]})
    request(route + "/approve", {"expected_version": head(updated)})
    output = word_parts(request(route + "/export?format=docx"))
    original = word_parts(sample)
    assert {part for part in original if original[part] != output[part]} == {"word/document.xml", "word/header1.xml"}
    xml = output["word/document.xml"].decode()
    assert all(replacement in xml for replacement in data.values())
    assert data["short"].encode() in output["word/header1.xml"]
    assert "￥ 561.90 元" in xml and FIXED_MARKER in xml
    assert "FF0000" in xml and "FixtureBody" in xml and b'firstLine="420"' in output["word/styles.xml"]
    print("PASS reverse sample, loopback suggestions scoped to disclosed anchors, and formatted reuse")
    return template


@contextmanager
def _mock_embeddings():
    calls = []

    class Fixture(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append((self.path, body))
            vectors = [{"index": i, "embedding": [1, 0] if "acceptance" in value or "验收" in value else [0, 1]}
                       for i, value in enumerate(body["input"])]
            payload = json.dumps({"data": vectors}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    with ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as host:
        worker = threading.Thread(target=host.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{host.server_port}/v1", calls
        finally:
            host.shutdown()
            worker.join()


def _knowledge_node(request, kind, title, content=None, parent=None):
    return request("/api/knowledge/save", {"node": {"kind": kind, "title": title, "content": content,
                                                    "parent_id": parent}})["node"]


def exercise_knowledge(request, template, account, workspace=None):
    status = request("/api/knowledge")
    assert status == {"exists": False, "unlocked": False}
    opened = request("/api/knowledge/initialize", {"password": _PASSWORD})
    assert opened["exists"] and opened["unlocked"] and not opened["entries"]
    allowed = _knowledge_node(request, "folder", "Allowed collection")["id"]
    nested = _knowledge_node(request, "folder", "Reusable documents", parent=allowed)["id"]
    visible = _knowledge_node(request, "document", "Reusable plan notes", _PAST_PLAN, parent=nested)
    _knowledge_node(request, "description", "Packaging description", "All deliveries are checked.", parent=allowed)
    company = next(item["key"] for item in template["fields"] if item["kind"] == "short")
    data = _knowledge_node(request, "data", _PRIVATE_TITLE, {company: _PRIVATE_TEXT}, parent=nested)
    table = _knowledge_node(request, "table", _ROWS, _QUOTE, parent=allowed)
    outside = _knowledge_node(request, "document", "Undisclosed notes", "UNDISCLOSED_SCOPE_604")
    entries = request("/api/knowledge")["entries"]
    assert len(entries) == 7 and all("content" not in item for item in entries)
    assert request("/api/knowledge/item?id=" + data["id"])["node"]["content"] == {company: _PRIVATE_TEXT}
    request("/api/knowledge/search", {"ids": [], "query": "验收"}, expected=200)
    local = request("/api/knowledge/search", {"ids": [allowed], "query": "设备 验收"})
    assert local["mode"] == "local" and any(row["id"] == visible["id"] for row in local["results"])
    assert all(row["id"] != outside["id"] for row in local["results"])

    request("/api/knowledge/embedding", {"base_url": "https://forbidden.invalid/v1", "model": "remote"}, expected=400)
    with _mock_embeddings() as (endpoint, calls):
        configured = request("/api/knowledge/embedding", {"base_url": endpoint, "model": "fixture-embed"})["embedding"]
        assert configured["base_url"].endswith("/embeddings")
        semantic = request("/api/knowledge/search", {"ids": [allowed], "query": "acceptance overview"})
        assert semantic["mode"] == "semantic" and semantic["results"][0]["id"] == visible["id"]
        assert calls and all(path == "/v1/embeddings" for path, _ in calls)
        assert "UNDISCLOSED_SCOPE_604" not in json.dumps(calls, ensure_ascii=False)
        request("/api/knowledge/embedding", {"base_url": "", "model": ""})

    project, route = _new_word_project(request, template, "Encrypted knowledge reuse")
    selected = {"expected_version": head(project), "keys": [company], "source_ids": [],
                "knowledge_ids": [nested]}
    request(route + "/word-suggest", {**selected, "use_model": True, "preview": True}, expected=403)
    filled = suggest_with_model(request, route, selected, {
        company: {"value": _PRIVATE_TEXT, "source_ref": "K" + data["id"]},
    })
    field = filled["word_fields"][company]
    assert field["value"] == _PRIVATE_TEXT and field["status"] == "review"
    assert field["source"] == {"ref": "K" + data["id"], "name": "加密资料库", "excerpt": ""}
    assert _PRIVATE_TITLE not in json.dumps(filled, ensure_ascii=False)

    if workspace is not None:
        path = workspace / "workspaces" / account / "knowledge.sqlite3"
        raw = path.read_bytes()
        assert raw.startswith(b"SQLite format 3\x00")
        assert all(marker.encode() not in raw for marker in (_PASSWORD, _PRIVATE_TITLE, _PRIVATE_TEXT, _PAST_PLAN))

    assert request("/api/knowledge/lock", {}) == {"exists": True, "unlocked": False}
    request("/api/knowledge/item?id=" + data["id"], expected=403)
    request("/api/knowledge/unlock", {"password": "wrong test password"}, expected=400)
    request("/api/knowledge/unlock", {"password": _PASSWORD})
    request("/api/accounts", {"action": "create", "name": "Outside vault fixture"})
    assert not request("/api/knowledge")["exists"]
    request("/api/accounts", {"action": "switch", "id": account})
    assert request("/api/knowledge") == {"exists": True, "unlocked": False}
    request("/api/knowledge/unlock", {"password": _PASSWORD})
    assert request("/api/knowledge/item?id=" + table["id"])["node"]["content"] == table["content"]
    print("PASS encrypted tree, account and task scopes, separate semantic endpoint, and protected knowledge reuse")
    return table


def _repeat_template():
    parts = word_parts(fixture_package())
    body = f'''<w:document xmlns:w="{WORD_NS}" xmlns:r="{REL_NS}"><w:body>
      <w:p><w:r><w:t>Fixed before</w:t></w:r></w:p>
      <w:tbl><w:tblPr><w:tblW w:w="7400" w:type="dxa"/></w:tblPr>
        <w:tblGrid><w:gridCol w:w="3700"/><w:gridCol w:w="3700"/></w:tblGrid>
        <w:tr><w:trPr><w:tblHeader/></w:trPr><w:tc><w:p><w:r><w:t>工作项</w:t></w:r></w:p></w:tc>
          <w:tc><w:p><w:r><w:t>单价及备注</w:t></w:r></w:p></w:tc></w:tr>
        <w:tr><w:tc><w:tcPr><w:vMerge w:val="restart"/><w:shd w:fill="DDEEFF"/></w:tcPr>
          <w:p><w:r><w:rPr><w:b/></w:rPr><w:t>{{{{rows:{_ROWS}}}}}{{{{item:工作项}}}}</w:t></w:r></w:p></w:tc>
          <w:tc><w:p><w:r><w:t>{{{{item:单价}}}}</w:t></w:r></w:p></w:tc></w:tr>
        <w:tr><w:tc><w:tcPr><w:vMerge/></w:tcPr><w:p/></w:tc>
          <w:tc><w:p><w:r><w:t>{{{{rows:{_ROWS}}}}}{{{{item:备注}}}}</w:t></w:r></w:p></w:tc></w:tr>
      </w:tbl>
      <w:p><w:pPr><w:pStyle w:val="FixtureBody"/><w:numPr><w:ilvl w:val="0"/><w:numId w:val="9"/></w:numPr></w:pPr>
        <w:r><w:t>{{{{list:{_LIST}}}}}{{{{item:text}}}}</w:t></w:r></w:p>
      <w:p><w:pPr><w:pStyle w:val="FixtureBody"/><w:numPr><w:ilvl w:val="1"/><w:numId w:val="9"/></w:numPr></w:pPr>
        <w:r><w:t>{{{{list:{_LIST}}}}}{{{{item:text}}}}</w:t></w:r></w:p>
      <w:p><w:r><w:t>Fixed after</w:t></w:r></w:p>
      <w:sectPr><w:headerReference w:type="default" r:id="rId1"/><w:footerReference w:type="default" r:id="rId2"/></w:sectPr>
    </w:body></w:document>'''
    parts["word/document.xml"] = body.encode()
    parts["word/header1.xml"] = parts["word/header1.xml"].decode().replace("{{" + CLIENT + "}}", "Fixed header").encode()
    lvl = b'<w:lvl w:ilvl="1"><w:start w:val="1"/><w:numFmt w:val="lowerLetter"/><w:lvlText w:val="%2."/></w:lvl>'
    parts["word/numbering.xml"] = parts["word/numbering.xml"].replace(b"</w:abstractNum>", lvl + b"</w:abstractNum>")
    return _document_package(parts)


def _text(element):
    return "".join(node.text or "" for node in element.findall(".//w:t", NS))


def exercise_repeats(request, table=None):
    raw = _repeat_template()
    template = request("/api/word/templates/import", {"name": "Repeat region fixture", "filename": "repeated.docx",
                                                       "data": _encoded(raw)})["item"]
    fields = {field["key"]: field for field in template["fields"]}
    assert fields[_ROWS]["kind"] == "rows" and fields[_ROWS]["columns"] == ["工作项", "单价", "备注"]
    assert fields[_LIST]["kind"] == "list" and fields[_LIST]["levels"] == [0, 1]
    project, route = _new_word_project(request, template, "Structured Word output")
    filled = project
    if table:
        selected = {"expected_version": head(project), "keys": [_ROWS], "source_ids": [],
                    "knowledge_ids": [table["id"]]}
        filled = suggest_with_model(request, route, selected, {
            _ROWS: {"value": [dict(zip(_QUOTE["columns"], row)) for row in _QUOTE["rows"]],
                    "source_ref": "K" + table["id"]},
        })
        rows = filled["word_fields"][_ROWS]["value"]
        assert len(json.loads(rows)) == 2
    else:
        rows = json.dumps([dict(zip(_QUOTE["columns"], row)) for row in _QUOTE["rows"]], ensure_ascii=False)
    invalid = [{"text": "Root", "children": [{"text": "Child", "children": [{"text": "Too deep"}]}]}]
    request(route + "/word-fields", {"expected_version": head(filled), "changes": {
        _LIST: {"status": "confirmed", "value": json.dumps(invalid)},
    }}, expected=400)
    values = [
        {"text": "阶段一", "children": [{"text": "现场检查"}, {"text": "验收"}]},
        {"text": "阶段二"},
    ]
    populated = _save_values(request, route, filled, {_ROWS: rows, _LIST: json.dumps(values, ensure_ascii=False)})
    request(route + "/approve", {"expected_version": head(populated)})
    output = word_parts(request(route + "/export?format=docx"))
    original = word_parts(raw)
    assert {part for part in original if original[part] != output[part]} == {"word/document.xml"}
    doc = ET.fromstring(output["word/document.xml"])
    rows = doc.findall("./w:body/w:tbl/w:tr", NS)
    assert [_text(row) for row in rows] == ["工作项单价及备注", "一期设备320", "优先", "附加安装79.5", "加固"]
    merges = [node.get(f"{{{WORD_NS}}}val") for node in doc.findall(".//w:vMerge", NS)]
    assert merges == ["restart", None, "restart", None]
    assert len(doc.findall(".//w:shd", NS)) == 2 and len(doc.findall(".//w:rPr/w:b", NS)) == 2
    all_paragraphs = doc.findall("./w:body/w:p", NS)
    assert [_text(paragraph) for paragraph in all_paragraphs] == [
        "Fixed before", "阶段一", "现场检查", "验收", "阶段二", "Fixed after",
    ]
    levels = [node.get(f"{{{WORD_NS}}}val") for node in doc.findall(".//w:numPr/w:ilvl", NS)]
    assert levels == ["0", "1", "1", "0"] and b"{{" not in output["word/document.xml"]
    print("PASS repeat rows with merged cells, nested Word list numbering and unchanged styles")


def exercise_advanced(request, workspace=None, *, include_knowledge=True):
    original_account = request("/api/settings")["account"]["id"]
    account = request("/api/accounts", {"action": "create", "name": "Advanced feature fixture"})["account"]["id"]
    try:
        template = exercise_reverse(request)
        table = exercise_knowledge(request, template, account, workspace) if include_knowledge else None
        exercise_repeats(request, table)
        if include_knowledge:
            request("/api/knowledge/lock", {})
    finally:
        request("/api/accounts", {"action": "switch", "id": original_account})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--word-only", action="store_true", help="Exercise only reverse and repeat Word workflows")
    arguments = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="FormaLex advanced ", ignore_cleanup_errors=os.name == "nt") as temp:
        workspace = Path(temp)
        with local_app(workspace) as request:
            exercise_advanced(request, workspace, include_knowledge=not arguments.word_only)
