"""Exercise the multi-format sample, template, and export workflow over HTTP."""

import base64
import hashlib
import io
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch
from xml.etree import ElementTree as ET

from smoke import ROOT, local_app, mock_model, set_model
from smoke_word import NS, head, word_parts


sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend/vendor/pypdf.zip"))
from backend import formats
from pypdf import PdfReader, PdfWriter


_ORIGINAL = "云岭样例科技"
_REVISED = "海川复核研究院"
_FIXED = "这句固定条款在完成字段填写后仍须保留"
_MARKDOWN = f"# 历史项目确认书\n\n公司名称：{_ORIGINAL}\n\n{_FIXED}\n"


def _original_document(fmt):
    with patch.object(formats, "_browser", return_value=None):
        return formats.export_document("历史项目确认书", _MARKDOWN, fmt, use_latex=False)[0]


def _upload(filename, data):
    return {"filename": filename, "data": base64.b64encode(data).decode("ascii")}


def _pdf_text(payload):
    assert payload.startswith(b"%PDF-")
    return "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(payload)).pages)


def _docx_text(payload):
    xml = ET.fromstring(word_parts(payload)["word/document.xml"])
    return "\n".join("".join(node.text or "" for node in paragraph.findall(".//w:t", NS))
                     for paragraph in xml.findall(".//w:p", NS))


def _check_extraction(request):
    documents = [
        ("原生样例.docx", _original_document("docx"), "docx", _ORIGINAL),
        ("文字样例.pdf", _original_document("pdf"), "pdf", _ORIGINAL),
        ("markdown.markdown", _MARKDOWN.encode(), "md", _ORIGINAL),
        ("纯文字.txt", f"公司名称：{_ORIGINAL}\n\n{_FIXED}".encode(), "txt", _ORIGINAL),
        ("网页.htm", f"<h1>历史项目确认书</h1><p>公司名称：{_ORIGINAL}</p><p>{_FIXED}</p>".encode(),
         "html", _ORIGINAL),
        ("报价.csv", "合同金额,备注\r\n12345.67,现金\r\n".encode(), "csv", "12345.67"),
        ("造价.tsv", "合同金额\t备注\n23456.78\t报价\n".encode(), "tsv", "23456.78"),
    ]
    template = None
    for filename, payload, fmt, expected in documents:
        upload = _upload(filename, payload)
        inspect = {**upload, "inspect": True}
        analysis = request("/api/word/reverse/analyze", inspect)
        assert analysis["source_format"] == fmt, (filename, analysis)
        assert analysis["layout"] == ("original" if fmt == "docx" else "reconstructed"), (filename, analysis)
        if fmt == "docx":
            assert analysis["sha256"] == hashlib.sha256(payload).hexdigest()
        assert not any(row["suggested"] for row in analysis["candidates"])
        candidates = [row for row in analysis["candidates"] if row["text"] == expected]
        assert candidates, (filename, analysis["candidates"])
        if fmt != "pdf":
            continue

        # Separate requests transform the same PDF into the same anchored template.
        assert request("/api/word/reverse/analyze", inspect) == analysis
        candidate = candidates[0]
        keys = ("id", "key", "kind", "label", "description")
        answer = {"fields": [{key: candidate[key] for key in keys}]}
        with mock_model(answer) as (endpoint, calls):
            set_model(request, endpoint, "sample-fixture")
            suggestion = request("/api/word/reverse/suggest", {**upload, "sha256": analysis["sha256"]})
            assert calls and suggestion["source_format"] == "pdf"
            assert suggestion["sha256"] == analysis["sha256"]

        field = next(row for row in suggestion["candidates"] if row["suggested"])
        assert field["id"] == candidate["id"] and field["text"] == expected
        save = {**upload, "name": "从 PDF 提取的模板", "sha256": analysis["sha256"], "fields": [field]}
        request("/api/word/reverse/save", {**save, "sha256": "0" * 64}, expected=400)
        template = request("/api/word/reverse/save", save)["item"]
        assert [field["key"] for field in template["fields"]] == ["公司名称"]
    assert template is not None

    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    blank = io.BytesIO()
    writer.write(blank)
    bad = request("/api/word/reverse/analyze", {**_upload("无文字层.pdf", blank.getvalue()), "inspect": True},
                  expected=400)
    assert "OCR" in bad["error"] or "文字" in bad["error"], bad
    request("/api/word/reverse/analyze", {**_upload("无法处理.png", b"\x89PNG"), "inspect": True}, expected=400)
    print("PASS sample extraction for DOCX, PDF, Markdown, TXT, HTML, CSV, and TSV")
    return template


def _check_export(request, template):
    project = request("/api/projects", {"title": "多格式终稿", "word_template_id": template["id"]})
    route = "/api/projects/" + project["id"]
    filled = request(route + "/word-fields", {"expected_version": head(project), "changes": {
        "公司名称": {"value": _REVISED, "status": "confirmed"},
    }})
    current = head(filled)
    request(route + "/export?format=pdf", expected=409)
    draft = _pdf_text(request(route + "/word-preview?format=pdf"))
    assert _REVISED in draft and _FIXED in draft and _ORIGINAL not in draft
    assert _REVISED in _docx_text(request(route + "/word-preview"))
    request(route + "/approve", {"expected_version": current})
    request(route + "/export?format=pdf&version=stale", expected=409)

    for fmt in ("docx", "pdf", "html", "md", "txt", "tex"):
        data = request(route + "/export?format=" + fmt + "&version=" + current)
        if fmt == "docx":
            value = _docx_text(data)
        elif fmt == "pdf":
            value = _pdf_text(data)
        else:
            value = data.decode("utf-8")
            if fmt == "html":
                assert "<html" in value.lower() and "<body" in value.lower()
            elif fmt == "tex":
                assert "\\begin{document}" in value
        assert _REVISED in value and _FIXED in value and _ORIGINAL not in value, (fmt, value[:500])
    request(route + "/export?format=png", expected=400)
    print("PASS draft and approved exports for DOCX, PDF, HTML, Markdown, TXT, and LaTeX")


def exercise_sample_formats(request):
    """Use a fresh account without changing the active workspace's settings."""
    account_id = request("/api/settings")["account"]["id"]
    request("/api/accounts", {"action": "create", "name": "Sample formats fixture"})
    try:
        _check_export(request, _check_extraction(request))
    finally:
        request("/api/accounts", {"action": "switch", "id": account_id})


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="FormaLex sample formats ", ignore_cleanup_errors=os.name == "nt") as temp:
        with local_app(Path(temp)) as request:
            exercise_sample_formats(request)
