"""Exercise the Word template workflow through the app with disposable data."""

import argparse
import base64
import io
import json
import os
import runpy
import sys
import tempfile
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

from smoke import ROOT, local_app, mock_model, set_model


WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CONTENT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
NS = {"w": WORD_NS}
CLIENT = "委托方"
DATE = "交付日期"
AMOUNT = "合同金额"
PLAN = "实施计划"
FIRST_PLAN = "先验收 A 类设备。"
MODEL_PLAN = "按区逐项盘点设备，完成后与项目负责人核对清单。"
SECRET_MARKER = "INTERNAL_PRIVATE_FIXTURE_DO_NOT_SEND"
FIXED_MARKER = "ORIGINAL_WORD_TEXT_DO_NOT_SEND"


def fixture_package(extra_fields=()):
    """A DOCX where rebuilding the document would lose formatting or content."""
    extra_paragraphs = "".join("<w:p><w:r><w:t>{{" + key + "}}</w:t></w:r></w:p>" for key in extra_fields)
    parts = {
        "_rels/.rels": f'''<Relationships xmlns="{PKG_NS}">
          <Relationship Id="rId1" Type="{REL_NS}/officeDocument" Target="word/document.xml"/>
        </Relationships>''',
        "word/_rels/document.xml.rels": f'''<Relationships xmlns="{PKG_NS}">
          <Relationship Id="rId1" Type="{REL_NS}/header" Target="header1.xml"/>
          <Relationship Id="rId2" Type="{REL_NS}/footer" Target="footer1.xml"/>
          <Relationship Id="rId3" Type="{REL_NS}/styles" Target="styles.xml"/>
          <Relationship Id="rId4" Type="{REL_NS}/numbering" Target="numbering.xml"/>
        </Relationships>''',
        "word/styles.xml": f'''<w:styles xmlns:w="{WORD_NS}">
          <w:style w:type="paragraph" w:styleId="FixtureBody"><w:name w:val="Fixture Body"/>
          <w:pPr><w:spacing w:line="360" w:lineRule="auto"/><w:ind w:firstLine="420"/></w:pPr></w:style>
        </w:styles>''',
        "word/numbering.xml": f'''<w:numbering xmlns:w="{WORD_NS}">
          <w:abstractNum w:abstractNumId="5"><w:lvl w:ilvl="0"><w:start w:val="1"/>
          <w:numFmt w:val="decimal"/><w:lvlText w:val="%1."/></w:lvl></w:abstractNum>
          <w:num w:numId="9"><w:abstractNumId w:val="5"/></w:num>
        </w:numbering>''',
        "word/header1.xml": f'''<w:hdr xmlns:w="{WORD_NS}">
          <w:p><w:r><w:t>原始页眉：{{{{{CLIENT}}}}}</w:t></w:r></w:p></w:hdr>''',
        "word/footer1.xml": f'''<w:ftr xmlns:w="{WORD_NS}">
          <w:p><w:r><w:t>原始页脚</w:t></w:r><w:fldSimple w:instr="PAGE"><w:r><w:t>1</w:t></w:r></w:fldSimple></w:p>
        </w:ftr>''',
        "word/document.xml": f'''<w:document xmlns:w="{WORD_NS}" xmlns:r="{REL_NS}"><w:body>
          <w:p><w:pPr><w:pStyle w:val="FixtureBody"/></w:pPr>
            <w:r><w:rPr><w:b/><w:color w:val="FF0000"/></w:rPr><w:t>委托方：{{{{委</w:t></w:r>
            <w:r><w:rPr><w:i/></w:rPr><w:t>托方}}}}（留档）</w:t></w:r></w:p>
          <w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="9"/></w:numPr></w:pPr>
            <w:r><w:t>{FIXED_MARKER}</w:t></w:r></w:p>
          <w:p><w:r><w:t>{{{{{PLAN}}}}}</w:t></w:r></w:p>
          <w:tbl><w:tblPr><w:tblW w:w="7500" w:type="dxa"/></w:tblPr>
            <w:tblGrid><w:gridCol w:w="3750"/><w:gridCol w:w="3750"/></w:tblGrid>
            <w:tr><w:tc><w:p><w:r><w:t>{{{{{DATE}}}}}</w:t></w:r></w:p></w:tc>
            <w:tc><w:p><w:r><w:t>{{{{{AMOUNT}}}}}</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
          {extra_paragraphs}
          <w:sectPr><w:headerReference w:type="default" r:id="rId1"/>
            <w:footerReference w:type="default" r:id="rId2"/><w:pgMar w:top="1440" w:right="1440"
            w:bottom="1440" w:left="2880" w:header="720" w:footer="720" w:gutter="0"/></w:sectPr>
        </w:body></w:document>''',
    }
    declared = {
        "document": "document.main+xml", "styles": "styles+xml", "numbering": "numbering+xml",
        "header1": "header+xml", "footer1": "footer+xml",
    }
    overrides = "".join(
        f'<Override PartName="/word/{part}.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.{kind}"/>'
        for part, kind in declared.items()
    )
    parts["[Content_Types].xml"] = f'''<Types xmlns="{CONTENT_NS}">
        <Default Extension="xml" ContentType="application/xml"/>
        <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
        {overrides}</Types>'''
    buffer = io.BytesIO()
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as package:
        for name, contents in parts.items():
            package.writestr(name, contents)
    return buffer.getvalue()


def head(project):
    return project["versions"][-1]["id"]


def current(project, key):
    return project["word_fields"][key]


def xml_text(node):
    return "".join(node.itertext()).strip()


def word_parts(payload):
    with ZipFile(io.BytesIO(payload)) as package:
        assert package.testzip() is None
        return {member: package.read(member) for member in package.namelist()}


def check_layout(before, after, client, plan, date, amount):
    original, filled = word_parts(before), word_parts(after)
    assert original.keys() == filled.keys()
    changed = {name for name in original if original[name] != filled[name]}
    assert changed == {"word/document.xml", "word/header1.xml"}, changed
    document = ET.fromstring(filled["word/document.xml"])
    header = ET.fromstring(filled["word/header1.xml"])
    paragraphs = document.findall("w:body/w:p", NS)
    assert len(paragraphs) == 3
    assert "".join(n.text or "" for n in paragraphs[0].findall(".//w:t", NS)) == f"委托方：{client}（留档）"
    assert f"原始页眉：{client}" in xml_text(header)
    assert paragraphs[0].find("w:pPr/w:pStyle", NS).attrib[f"{{{WORD_NS}}}val"] == "FixtureBody"
    assert paragraphs[0].find("./w:r/w:rPr/w:b", NS) is not None
    color = paragraphs[0].find("./w:r/w:rPr/w:color", NS)
    assert color.attrib[f"{{{WORD_NS}}}val"] == "FF0000"
    assert paragraphs[0].find("./w:r/w:rPr/w:i", NS) is not None
    assert paragraphs[1].find("./w:pPr/w:numPr/w:numId", NS).attrib[f"{{{WORD_NS}}}val"] == "9"
    assert FIXED_MARKER in xml_text(paragraphs[1])
    actual = [n.text for n in paragraphs[2].findall(".//w:t", NS) if n.text]
    assert actual == plan.splitlines(), actual
    assert len(paragraphs[2].findall(".//w:br", NS)) == max(0, len(plan.splitlines()) - 1)
    cells = document.findall(".//w:tbl/w:tr/w:tc", NS)
    assert [xml_text(cell) for cell in cells] == [date, amount]
    assert document.find(".//w:tblPr/w:tblW", NS).attrib[f"{{{WORD_NS}}}w"] == "7500"
    margin = document.find(".//w:sectPr/w:pgMar", NS)
    assert margin.attrib[f"{{{WORD_NS}}}left"] == "2880"
    assert b"{{" not in filled["word/document.xml"] and b"{{" not in filled["word/header1.xml"]


def suggest_with_model(request, route, selection, fields):
    with mock_model({"fields": fields}) as (endpoint, calls):
        set_model(request, endpoint, "word-fixture")
        preview = request(route + "/word-suggest", {**selection, "preview": True})["preview"]
        assert not calls
        updated = request(route + "/word-suggest", {**selection, "confirmed": True, "preview_token": preview["token"]})
        assert len(calls) == 1 and json.loads(calls[0][1]["messages"][-1]["content"]) == preview["payload"]
        return updated


def test_model(request, route, project, public_id):
    response = {"fields": {PLAN: {"value": MODEL_PLAN, "source_ref": "S1"}}}
    with mock_model(response) as (endpoint, calls):
        set_model(request, endpoint, "word-fixture")
        request(route + "/word-suggest", {"keys": [CLIENT], "source_ids": [public_id], "preview": True,
                                          "expected_version": head(project)}, expected=409)
        assert not calls
        task = {"keys": [PLAN], "source_ids": [public_id], "instruction": "根据资料补充实施计划",
                "use_model": True, "expected_version": head(project)}
        request(route + "/word-suggest", task, expected=409)
        preview = request(route + "/word-suggest", {**task, "preview": True})["preview"]
        assert not calls
        assert endpoint in preview["endpoint"]
        assert FIRST_PLAN in json.dumps(preview["payload"], ensure_ascii=False)
        disclosed = json.dumps(preview, ensure_ascii=False)
        assert SECRET_MARKER not in disclosed and "private.txt" not in disclosed
        confirmed = {**task, "confirmed": True, "preview_token": preview["token"]}
        request(route + "/word-suggest", {**confirmed, "instruction": "已更换发送内容"}, expected=409)
        assert not calls
        preview = request(route + "/word-suggest", {**task, "preview": True})["preview"]
        confirmed["preview_token"] = preview["token"]
        result = request(route + "/word-suggest", confirmed)
        assert len(calls) == 1
        path, body = calls[0]
        assert path == "/v1/chat/completions" and body["model"] == "word-fixture"
        outbound = json.loads(body["messages"][-1]["content"])
        assert outbound == preview["payload"]
        serialized = json.dumps(outbound, ensure_ascii=False)
        assert FIRST_PLAN in serialized and PLAN in serialized and "allowed.txt" in serialized
        assert SECRET_MARKER not in serialized and FIXED_MARKER not in serialized and "private.txt" not in serialized
        assert "Device & Supply" not in serialized and "2400.50" not in serialized
        assert result["usage"] == {"prompt_tokens": project["usage"]["prompt_tokens"] + 37,
                                   "completion_tokens": project["usage"]["completion_tokens"] + 9}
        assert current(result, PLAN)["status"] == "review"
        assert current(result, PLAN)["value"] == MODEL_PLAN
        assert result["word_fields"][CLIENT] == project["word_fields"][CLIENT]
        assert result["word_fields"][AMOUNT] == project["word_fields"][AMOUNT]
        assert current(result, PLAN)["source"]["ref"] == "S1"
        request(route + "/word-suggest", confirmed, expected=409)
        assert len(calls) == 1
        return result


def test_autofill(request):
    fields = [f"scope_field_{index}" for index in range(1, 9)]
    values = {key: f"Verified value {index}" for index, key in enumerate(fields, 1)}
    plan = "按已核验的资料依次执行。"
    template = request("/api/word/templates/import", {
        "name": "Autofill fixture", "filename": "autofill.docx",
        "data": base64.b64encode(fixture_package(fields)).decode(),
    })["item"]
    project = request("/api/projects", {"title": "Published survey", "word_template_id": template["id"]})
    route = "/api/projects/" + project["id"]
    suggest = route + "/word-suggest"
    selected = request(route + "/sources", {"name": "Verified notes", "text": "\n".join(
        [f"{PLAN}: {plan}", *(f"{key}: {value}" for key, value in values.items())]
    )})["sources"][-1]["id"]
    excluded = request(route + "/sources", {
        "name": "Excluded notes", "text": "\n".join(f"{key}: {SECRET_MARKER}" for key in values),
    })["sources"][-1]["id"]
    project = request(route + "/word-fields", {"expected_version": head(project), "changes": {
        CLIENT: {"value": "User confirmed", "status": "confirmed"},
        DATE: {"value": "2026-11-18", "status": "review"},
    }})
    failing_field = None

    def answer(body, _headers):
        payload = json.loads(body["messages"][-1]["content"])
        if failing_field in payload["fields"]:
            return "invalid output for one batch"
        generated = {}
        for key, field in payload["fields"].items():
            if key not in values and key != PLAN:
                continue
            evidence = next((ref for ref in field["references"] if ref["name"] == "Verified notes"), None)
            if key == fields[-1]:
                generated[key] = {"value": "Unsupported output", "source_ref": "INVENTED"}
            elif evidence:
                generated[key] = {"value": plan if key == PLAN else values[key], "source_ref": evidence["ref"]}
        return {"fields": generated}

    def set_scope(ids):
        return request(route + "/source-selection", {"ids": ids})

    def preview(task):
        return request(suggest, {**task, "preview": True})["preview"]

    def confirm(task, review, expected=200):
        return request(suggest, {**task, "confirmed": True, "preview_token": review["token"]}, expected=expected)

    with mock_model(answer) as (endpoint, calls):
        set_model(request, endpoint, "autofill-fixture")
        one = {"auto": True, "keys": [PLAN], "expected_version": head(project)}
        assert project.get("source_selection") is None
        set_scope([])
        unavailable = request(suggest, {**one, "preview": True})
        assert "preview" not in unavailable and unavailable["autofill"] == {"filled": [], "skipped": [PLAN]}
        assert head(unavailable) == head(project) and not calls

        set_scope(None)
        visible = preview(one)
        assert set(visible["payload"]["fields"]) == {PLAN} and not calls
        project = confirm(one, visible)
        assert project["autofill"] == {"filled": [PLAN], "skipped": []}
        assert current(project, PLAN)["value"] == plan and current(project, PLAN)["status"] == "review"
        assert current(project, PLAN)["source"]["ref"] == "S1"
        assert json.loads(calls[0][1]["messages"][-1]["content"]) == visible["payload"]
        confirm(one, visible, expected=409)
        assert len(calls) == 1

        set_scope([selected])
        all_blank = {"auto": True, "expected_version": head(project)}
        request(suggest, all_blank, expected=409)
        visible = preview(all_blank)
        disclosed = visible["payload"]["fields"]
        assert set(fields).issubset(disclosed)
        assert not {CLIENT, DATE, PLAN}.intersection(disclosed)
        serialized = json.dumps(visible["payload"], ensure_ascii=False)
        assert all(marker not in serialized for marker in (SECRET_MARKER, FIXED_MARKER, "User confirmed", "2026-11-18"))

        set_scope([excluded])
        confirm(all_blank, visible, expected=409)
        assert len(calls) == 1
        set_scope([selected])

        visible = preview(all_blank)
        project = request(route + "/word-fields", {"expected_version": head(project), "changes": {
            DATE: {"value": "2026-11-19", "status": "review"},
        }})
        confirm(all_blank, visible, expected=409)
        assert len(calls) == 1
        all_blank["expected_version"] = head(project)

        failing_field = fields[-1]
        confirm(all_blank, preview(all_blank), expected=400)
        unchanged = request(route)
        assert head(unchanged) == head(project) and unchanged["word_fields"] == project["word_fields"]
        failing_field = None

        start = len(calls)
        visible = preview(all_blank)
        assert len(calls) == start
        filled = confirm(all_blank, visible)
        outbound = [json.loads(body["messages"][-1]["content"]) for _, body in calls[start:]]
        assert len(outbound) >= 2 and all(len(batch["fields"]) <= 6 for batch in outbound)
        combined = {key: field for batch in outbound for key, field in batch["fields"].items()}
        assert combined == visible["payload"]["fields"]
        assert all({k: v for k, v in batch.items() if k != "fields"} ==
                   {k: v for k, v in visible["payload"].items() if k != "fields"} for batch in outbound)
        assert len(filled["versions"]) == len(project["versions"]) + 1
        assert filled["versions"][-1]["parent"] == head(project)
        assert set(filled["autofill"]["filled"]) == set(fields[:-1])
        assert set(filled["autofill"]["skipped"]) == {AMOUNT, fields[-1]}
        for key in fields[:-1]:
            entry = current(filled, key)
            assert entry["value"] == values[key] and entry["status"] == "review" and entry["source"]["ref"] == "S1"
        for key in (CLIENT, DATE, AMOUNT, PLAN, fields[-1]):
            assert current(filled, key) == current(project, key)
        request(route + "/approve", {"expected_version": head(filled)}, expected=409)
        assert request(route)["word_fields"] == filled["word_fields"]
    print("PASS automatic Word evidence selection, review-only filling, batch atomicity and stale preview protection")


def exercise_word(request):
    original_account = request("/api/settings")["account"]["id"]
    request("/api/accounts", {"action": "create", "name": "Word template test"})
    try:
        _exercise_word(request)
    finally:
        request("/api/accounts", {"action": "switch", "id": original_account})


def _exercise_word(request):
    assert request("/api/word/templates")["items"] == []
    example = request("/api/word/example", {})["item"]
    assert request("/api/word/example", {})["item"]["id"] == example["id"]
    assert len(example["fields"]) >= 3
    source_docx = fixture_package()
    template = request("/api/word/templates/import", {
        "name": "保真验证模板", "filename": "layout.docx", "data": base64.b64encode(source_docx).decode(),
    })["item"]
    assert {row["key"] for row in template["fields"]} == {CLIENT, DATE, AMOUNT, PLAN}
    kinds = {CLIENT: "short", DATE: "date", AMOUNT: "amount", PLAN: "paragraph"}
    tags = [{**row, "kind": kinds[row["key"]], "required": True, "label": row["key"],
             "max_length": 160, "description": "参考选中的项目资料。"} for row in template["fields"]]
    template = request("/api/word/templates/save", {"id": template["id"], "name": template["name"],
                                                  "fields": tags})["item"]
    project = request("/api/projects", {"title": "测试：投标书实施计划", "word_template_id": template["id"]})
    route = "/api/projects/" + project["id"]
    assert project["word_template"]["sha256"] == template["sha256"]
    assert {row["status"] for row in project["word_fields"].values()} == {"pending"}
    request(route + "/approve", {"expected_version": head(project)}, expected=409)
    request(route + "/export?format=docx", expected=409)
    with mock_model("Whole-document generation should be blocked") as (endpoint, calls):
        set_model(request, endpoint)
        request(route + "/run", {"instruction": "Attempt a whole-document rewrite"}, expected=409)
        assert not calls
    check_layout(source_docx, request(route + "/word-preview"), "", "", "", "")

    public = request(route + "/sources", {"name": "allowed.txt", "text": f"{AMOUNT}: 2400.50\n{PLAN}: {FIRST_PLAN}"})
    public_id = public["sources"][0]["id"]
    request(route + "/sources", {"name": "private.txt", "text": f"{PLAN}: {SECRET_MARKER}"})
    project = request(route + "/word-fields", {"expected_version": head(project), "changes": {
        CLIENT: {"value": "Device & Supply", "status": "confirmed"},
        DATE: {"value": "2026-12-20", "status": "confirmed"},
    }})
    base = head(project)
    request(route + "/word-fields", {"expected_version": base, "changes": {
        DATE: {"value": "2026-02-31", "status": "confirmed"},
    }}, expected=400)
    initial = {"expected_version": base, "keys": [AMOUNT, PLAN],
               "source_ids": [public_id], "instruction": "提取已有数据"}
    request(route + "/word-suggest", initial, expected=409)
    project = suggest_with_model(request, route, initial, {
        AMOUNT: {"value": "2400.50", "source_ref": "S1"},
        PLAN: {"value": FIRST_PLAN, "source_ref": "S1"},
    })
    assert current(project, AMOUNT)["value"] == "2400.50"
    assert current(project, AMOUNT)["status"] == "review"
    assert current(project, PLAN)["value"] == FIRST_PLAN
    assert SECRET_MARKER not in json.dumps(project["word_fields"], ensure_ascii=False)
    assert current(project, CLIENT)["status"] == "confirmed"
    request(route + "/approve", {"expected_version": head(project)}, expected=409)
    request(route + "/word-fields", {"expected_version": base, "changes": {PLAN: {"value": "stale"}}}, expected=409)

    first = head(project)
    project = test_model(request, route, project, public_id)
    generated = head(project)
    assert project["versions"][-1]["word_fields"][PLAN]["value"] == MODEL_PLAN
    assert next(v for v in project["versions"] if v["id"] == first)["word_fields"][PLAN]["value"] == FIRST_PLAN
    restored = request(route + "/restore", {"version_id": first})
    assert current(restored, PLAN)["value"] == FIRST_PLAN
    assert current(restored, CLIENT)["status"] == "confirmed"
    assert restored["versions"][-1]["restored_from"] == first and generated != head(restored)

    final_plan = MODEL_PLAN + "\n随后安排交付。"
    project = request(route + "/word-fields", {"expected_version": head(restored), "changes": {
        AMOUNT: {"status": "confirmed"}, PLAN: {"value": final_plan, "status": "confirmed"},
    }})
    request(route + "/word-suggest", {"expected_version": head(project), "keys": [PLAN], "preview": True,
                                      "source_ids": [public_id], "instruction": "不应覆盖确认字段"}, expected=409)
    assert current(request(route), PLAN) == current(project, PLAN)
    project = request(route + "/approve", {"expected_version": head(project)})
    version = project["approved_version"]
    request(route + "/export?format=docx&version=" + first, expected=409)
    exported = request(route + "/export?format=docx&version=" + version)
    check_layout(source_docx, exported, "Device & Supply", final_plan, "2026-12-20", "2400.50")
    print("PASS Word templates, field review, isolated model preview, version restore and original layout")

    request("/api/word/templates/delete", {"id": template["id"]})
    assert all(row["id"] != template["id"] for row in request("/api/word/templates")["items"])
    assert word_parts(request(route + "/export?format=docx&version=" + version)) == word_parts(exported)
    backup = request("/api/backup")
    request("/api/accounts", {"action": "create", "name": "Restored Word templates"})
    assert request("/api/word/templates")["items"] == []
    assert request("/api/backup", {"backup": backup})["imported"] == 1
    restored = next(p for p in request("/api/projects") if p["title"] == project["title"])
    assert restored["id"] != project["id"]
    imported_route = "/api/projects/" + restored["id"]
    imported = request(imported_route)
    assert imported["stage"] == "approved" and current(imported, PLAN)["value"] == final_plan
    assert word_parts(request(imported_route + "/export?format=docx")) == word_parts(exported)
    print("PASS Word template deletion, isolated accounts and self-contained backup")
    test_autofill(request)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", type=Path, help="run against a packaged Windows executable")
    parser.add_argument("--version", help="expected package version, defaults to the current source version")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="FormaLex Word workflow ", ignore_cleanup_errors=os.name == "nt") as directory:
        workspace = Path(directory)
        if args.package is None:
            with local_app(workspace) as request:
                exercise_word(request)
            return
        if sys.platform != "win32":
            parser.error("--package currently requires Windows")
        release = args.version or runpy.run_path(str(ROOT / "backend/profile.py"))["VERSION"]
        distribution = runpy.run_path(str(ROOT / ".github/scripts/test_distribution.py"))
        executable = distribution["unpack"](args.package.resolve(), workspace, "x86_64")
        with distribution["launch"](executable, workspace, workspace / "data", release, os.environ.copy()) as (request, _):
            exercise_word(request)


if __name__ == "__main__":
    main()
