"""Exercise the local HTTP application with disposable accounts and no external calls."""

import base64
import errno
import json
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener


ROOT = Path(__file__).resolve().parents[1]
BUILTIN_SELECTION = {"skills": ["citations", "outline", "proofread"], "plugins": ["latex", "readAloud"]}


@contextmanager
def mock_model(answer):
    """A disposable OpenAI-compatible endpoint, including streamed responses."""
    calls = []

    class ModelFixture(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append((self.path, body))
            result = answer(body, self.headers) if callable(answer) else answer
            content = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)
            usage = {"prompt_tokens": 37, "completion_tokens": 9}
            self.send_response(200)
            if not body.get("stream"):
                encoded = json.dumps({"choices": [{"message": {"content": content}}], "usage": usage}).encode()
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(encoded)))
                self.end_headers()
                self.wfile.write(encoded)
                return
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()

            def send(event):
                self.wfile.write(("data: " + json.dumps(event) + "\n\n").encode())
                self.wfile.flush()

            step = max(1, len(content) // 3)
            for offset in range(0, len(content), step):
                send({"choices": [{"delta": {"content": content[offset:offset + step]}}]})
                time.sleep(.045)
            send({"choices": [{"delta": {}, "finish_reason": "stop"}], "usage": usage})
            self.wfile.write(b"data: [DONE]\n\n")

    with ThreadingHTTPServer(("127.0.0.1", 0), ModelFixture) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/v1", calls
        finally:
            server.shutdown()
            worker.join()


def set_model(request, endpoint, name="smoke-fixture"):
    return request("/api/settings", {"model": {"baseUrl": endpoint, "model": name}})


def _writing_answer(body, _headers):
    payload = json.loads(body["messages"][-1]["content"])
    if "requirements" in payload:
        return {"name": "活动复盘", "description": "复盘活动",
                "outline": "## 结果\n\n## 原因\n\n## 下一步\n", "instructions": "面向活动负责人"}
    if not body.get("stream"):
        return "先核对资料，再完成各章节并审阅。"
    if "previous_draft" in payload:
        return payload["previous_draft"] + "\n\n" + payload["request"].removeprefix("追加：")
    template = payload.get("document_template")
    pieces = ["# " + payload.get("title", "测试报告"),
              template["outline"] if template else "## 验证说明"]
    pieces.extend(payload.get("project_notes", ()))
    pieces.extend(f"[{item['ref']}] {item['excerpt']}" for item in payload.get("reference_passages", ()))
    return "\n\n".join(pieces)


def http_client(origin):
    client = build_opener(ProxyHandler({}))

    def request(path, body=None, expected=200):
        payload = json.dumps(body).encode() if body is not None else None
        req = Request(origin + path, data=payload, headers={"Content-Type": "application/json", "Origin": origin})
        try:
            response = client.open(req, timeout=10)
        except HTTPError as err:
            response = err
        with response:
            data = response.read()
            assert response.status == expected, (path, response.status, data[:300])
            if response.headers.get_content_type() == "application/json":
                return json.loads(data)
            return data

    return request


@contextmanager
def local_app(directory):
    process = subprocess.Popen(
        [sys.executable, "-u", str(ROOT / "server.py"), "--port", "0", "--data-dir", str(directory)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
        env={**os.environ, "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"},
    )
    try:
        startup = queue.Queue()
        threading.Thread(target=lambda: startup.put(process.stdout.readline()), daemon=True).start()
        line = startup.get(timeout=20)
        match = re.search(r"http://127\.0\.0\.1:\d+", line)
        if not match:
            raise RuntimeError("Server startup failed: " + line)
        yield http_client(match.group())
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        process.stdout.close()


def await_job(request, path):
    deadline = time.monotonic() + 15
    partials = set()
    query = ""
    document = ""
    while time.monotonic() < deadline:
        state = request(path + "/live" + query)
        assert "sources" not in state and "versions" not in state
        if state["job"]["status"] == "error":
            raise AssertionError(state["job"]["detail"])
        if state["job"]["status"] == "done":
            project = request(path)
            assert state["head"] == project["versions"][-1]["id"]
            return project, partials
        document = state["delta"] if state["reset"] else document + state["delta"]
        assert len(document) == state["offset"]
        partials.add(document)
        query = f"?job={state['job']['id']}&offset={state['offset']}"
        time.sleep(.025)
    raise TimeoutError("Writing job did not finish")


def exercise(request):
    with mock_model(_writing_answer) as (endpoint, _):
        return _exercise(request, endpoint)


def _exercise(request, endpoint):
    assert request("/api/health")["app"] == "FormaLex"
    settings = request("/api/settings")
    first_account = settings["account"]["id"]
    initial = request("/api/projects")
    assert initial and any(p["stage"] == "review" and p["version_count"] >= 2 for p in initial)
    example = request("/api/projects/" + initial[0]["id"])
    assert example["sources"] and example["messages"]
    assert not settings["model"]["hasKey"]
    request("/server.py", expected=404)
    request("/backend/engine.py", expected=404)
    request("/api/projects/does-not-exist", expected=404)

    article = request("/api/projects", {"title": "Disposable manuscript", "kind": "研究报告"})
    pid = article["id"]
    route = "/api/projects/" + pid
    source = "本次走访记录了图书馆门口的一排候车长椅。🌿"
    encoded = base64.b64encode(source.encode("utf-8")).decode()
    imported = request(route + "/sources", {"name": "observation.txt", "data": encoded})
    assert imported["sources"][0]["text"] == source
    request(route + "/messages", {"content": "记录第一次实地观察。"})
    request(route + "/export?format=md", expected=409)
    request(route + "/run", {"instruction": "未配置模型时不要生成。"}, expected=409)
    set_model(request, endpoint)
    started = request(route + "/run", {"instruction": "根据观察资料写一篇研究简报。"})
    assert started["job"]["status"] == "running"
    draft, partials = await_job(request, route)
    assert draft["stage"] == "review" and draft["versions"] and len(partials) > 1
    assert "[S1]" in draft["content"] and source in draft["content"]
    assert "记录第一次实地观察。" in draft["content"]
    assert {a["status"] for a in draft["agents"]} == {"done"}
    original = draft["versions"][0]

    request(route + "/run", {"instruction": "追加：应补充周末时段的观察。", "revision": True})
    revised, _ = await_job(request, route)
    assert revised["content"].endswith("应补充周末时段的观察。")
    assert len(revised["versions"]) == 2 and revised["versions"][-1]["parent"] == original["id"]
    manual_text = revised["content"] + "\n\n人工核对完成。"
    base_revision = revised["versions"][-1]["id"]
    edited = request(route + "/draft", {"content": manual_text, "label": "Editorial review",
                                        "expected_version": base_revision})
    assert edited["stage"] == "review" and len(edited["versions"]) == 3
    request(route + "/draft", {"content": "Stale text", "expected_version": base_revision}, expected=409)
    request(route + "/approve", {"expected_version": base_revision}, expected=409)
    assert request(route)["content"] == manual_text and request(route)["stage"] == "review"
    approved = request(route + "/approve", {"expected_version": edited["versions"][-1]["id"]})
    assert approved["stage"] == "approved" and approved["approved_version"] == approved["versions"][-1]["id"]
    assert request(route + "/export?format=md").decode("utf-8-sig").rstrip() == manual_text.rstrip()
    request(route + "/export?format=unknown", expected=400)
    restored = request(route + "/restore", {"version_id": original["id"]})
    assert restored["content"] == original["content"] and restored["stage"] == "review"
    assert restored["versions"][-1]["restored_from"] == original["id"] and len(restored["versions"]) == 4
    request(route + "/update", {"archived": True})
    assert next(p for p in request("/api/projects") if p["id"] == pid)["archived"]
    request(route + "/update", {"archived": False})
    print("PASS examples, source import, live draft, revision, approval, export and history")

    # A fixture value exercises redaction without contacting any provider.
    fake_key = "test-only-never-issued-Fixture"
    saved = request("/api/settings", {"model": {"baseUrl": "http://127.0.0.1:1/v1", "model": "fixture",
                                               "apiKey": fake_key}})
    assert saved["model"]["hasKey"] and fake_key not in json.dumps(saved)
    backup = request("/api/backup")
    assert fake_key not in json.dumps(backup) and "model" not in backup
    second = request("/api/accounts", {"action": "create", "name": "Smoke second account"})
    assert second["account"]["id"] != first_account and not second["model"]["hasKey"]
    assert request("/api/projects") == []
    request(route, expected=404)
    broken = {"format": backup["format"], "projects": [backup["projects"][0], {"title": ""}]}
    request("/api/backup", {"backup": broken}, expected=400)
    assert request("/api/projects") == []
    result = request("/api/backup", {"backup": backup})
    assert result["imported"] == len(backup["projects"])
    copied = next(p for p in request("/api/projects") if p["title"] == article["title"])
    assert copied["id"] != pid
    copied_article = request("/api/projects/" + copied["id"])
    assert copied_article["versions"] == restored["versions"] and copied_article["messages"] == restored["messages"]
    request("/api/accounts", {"action": "switch", "id": first_account})
    assert request(route)["id"] == pid
    request("/api/accounts", {"action": "logout"})
    assert request("/api/settings")["account"] is None
    request("/api/projects", expected=403)
    request("/api/backup", expected=403)
    print("PASS account isolation, redaction, archive, atomic backup restore, logout and path boundaries")
    return first_account, pid


def exercise_storage(directory):
    sys.path.insert(0, str(ROOT))
    from server import Handler, ThreadingHTTPServer, Workspace

    workspace = Workspace(directory)
    original = workspace.profile.list_accounts()["activeId"]
    source = workspace.profile.account_data_dir() / "projects"
    nested = source / "projects"
    nested.mkdir()
    files = sorted(source.glob("*.json"))
    legacy = nested / files[0].name
    files[0].rename(legacy)
    other = workspace.profile.create_account("Other writer")["account"]["id"]
    workspace.profile.switch_account(original)
    (directory / "welcomed").unlink()

    # Opening previously created data must also work for a read-only account.
    with patch.object(Path, "mkdir", side_effect=AssertionError("unexpected mkdir")):
        reopened = Workspace(directory)
        assert len(reopened.engine().list_projects()) == len(files)
    assert not (directory / "welcomed").exists()
    reopened.engine().update_project(legacy.stem, title="Legacy location")
    assert not files[0].exists() and json.loads(legacy.read_text(encoding="utf-8"))["title"] == "Legacy location"

    # Reproduce Windows access failure without changing any actual user's ACL.
    iterdir = Path.iterdir
    def limited(path):
        if path == source:
            raise PermissionError(errno.EACCES, "access denied", str(path))
        return iterdir(path)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as host:
        host.workspace = Workspace(directory)
        thread = threading.Thread(target=host.serve_forever, daemon=True)
        thread.start()
        try:
            request = http_client(f"http://127.0.0.1:{host.server_port}")
            with patch.object(Path, "iterdir", limited):
                err = request("/api/projects", expected=403)
                assert err["code"] == "workspace_access_denied" and Path(err["path"]) == source
                assert request("/api/backup", expected=403)["code"] == "workspace_access_denied"
                assert request("/api/settings")["activeId"] == original
                assert request("/api/quota")["status"] == "unconfigured"
                request("/api/accounts", {"action":"switch", "id":other})
                assert request("/api/projects") == []
                request("/api/accounts", {"action":"switch", "id":original})
            assert {item["id"] for item in request("/api/projects")} == {file.stem for file in files}
        finally:
            host.shutdown()
            thread.join()
    # A project persisted solely in the early nested layout retains its location.
    for path in files[1:]:
        path.rename(nested / path.name)
    assert Workspace(directory).engine().directory == nested
    print("PASS strict enumeration, permission error recovery, account switching and both on-disk layouts")


def exercise_studio(request):
    with mock_model(_writing_answer) as (endpoint, _):
        set_model(request, endpoint)
        return _exercise_studio(request)


def _exercise_studio(request):
    account = request("/api/settings")["account"]["id"]
    catalog = request("/api/studio")
    assert len(catalog["templates"]) >= 5
    assert all([item["id"] for item in catalog[group] if item["builtin"]] == ids
               for group, ids in BUILTIN_SELECTION.items())
    preset = catalog["templates"][0]
    request("/api/studio/delete", {"kind": "template", "id": preset["id"]}, expected=400)
    generated = request("/api/studio/generate", {
        "requirements": "模板名称：活动复盘。章节：结果、原因、下一步。受众：活动负责人。",
    })
    candidate = generated["template"]
    assert generated["mode"] == "model" and not candidate.get("id")
    assert candidate["name"] == "活动复盘" and "## 下一步" in candidate["outline"]
    assert "受众" not in candidate["outline"] and "活动负责人" in candidate["instructions"]
    stored = request("/api/studio/save", {"kind": "template", "item": candidate})["item"]
    imported = request("/api/studio/import", {
        "kind": "template", "content": "# 访谈模板\n\n## 受访者背景", "filename": "interview.md",
    })["item"]
    skill = request("/api/studio/import", {
        "kind": "skill",
        "content": "---\nname: Fixture skill\nstage: review\n---\n检查复盘里的所有行动项。",
        "filename": "SKILL.md",
    })["item"]
    assert skill["stage"] == "review" and "行动项" in skill["instructions"]
    plugin = request("/api/studio/import", {
        "kind": "plugin", "filename": "append.json",
        "content": json.dumps({
            "name": "Fixture formatting",
            "stage": "draft",
            "operations": [{"op": "append", "text": "【插件执行记录】"}],
        }),
    })["item"]
    request("/api/studio/import", {
        "kind": "plugin", "filename": "invalid.json",
        "content": '{"name":"Unsupported","operations":[{"op":"shell","command":"example"}]}',
    }, expected=400)

    chosen = request("/api/projects", {"title": "活动复盘样稿", "template_id": stored["id"]})
    route = "/api/projects/" + chosen["id"]
    assert chosen["template"]["id"] == stored["id"]
    assert chosen["extension_ids"] == BUILTIN_SELECTION
    selection = {"skills": [*BUILTIN_SELECTION["skills"], skill["id"]],
                 "plugins": [*BUILTIN_SELECTION["plugins"], plugin["id"]]}
    request(route + "/extensions", {"skills": [], "plugins": ["f" * 32]}, expected=400)
    assert request(route + "/extensions", selection)["extension_ids"] == selection

    untouched = request("/api/projects", {"title": "未勾选扩展的独立项目"})
    untouched_route = "/api/projects/" + untouched["id"]
    request(untouched_route + "/run", {"instruction": "起草独立稿件。"})
    untouched_draft, _ = await_job(request, untouched_route)
    assert "【插件执行记录】" not in untouched_draft["content"]

    request("/api/studio/delete", {"kind": "template", "id": stored["id"]})
    request(route + "/run", {"instruction": "根据记录给出活动复盘。"})
    written, _ = await_job(request, route)
    assert "下一步" in written["content"] and written["content"].endswith("【插件执行记录】")
    approved = request(route + "/approve", {"expected_version": written["versions"][-1]["id"]})
    assert request(route + "/export?format=tex")
    request("/api/studio/delete", {"kind": "plugin", "id": "latex"}, expected=400)
    request("/api/studio/toggle", {"kind": "plugin", "id": "latex", "enabled": False})
    request(route + "/export?format=tex", expected=409)
    request("/api/latex/install", {}, expected=409)
    assert next(p for p in request("/api/settings")["plugins"] if p["id"] == "latex")["enabled"] is False
    request("/api/studio/toggle", {"kind": "plugin", "id": "latex", "enabled": True})
    without_latex = {**selection, "plugins": ["readAloud", plugin["id"]]}
    request(route + "/extensions", without_latex)
    request(route + "/export?format=tex", expected=409)
    request(route + "/extensions", selection)
    assert request(route + "/export?format=tex")
    changed = request(route + "/template", {"template_id": preset["id"]})
    assert changed["template"]["id"] == preset["id"]
    assert changed["content"] == approved["content"] and changed["stage"] == "approved"
    request(route + "/run", {"instruction": "按新的模板重新起草。", "revision": False})
    redrafted, _ = await_job(request, route)
    assert "背景与目标" in redrafted["content"] and redrafted["stage"] == "review"
    assert redrafted["versions"][:-1] == approved["versions"]
    assert redrafted["messages"][-1]["version_id"] == redrafted["versions"][-1]["id"]
    assert request(route + "/template", {"template_id": ""})["template"] is None
    toggled = request("/api/studio/toggle", {"kind": "plugin", "id": plugin["id"], "enabled": False})["item"]
    assert toggled["enabled"] is False
    assert request(route)["extension_ids"] == selection
    request(route + "/run", {"instruction": "全局停用后重新起草。", "revision": False})
    inactive, _ = await_job(request, route)
    assert "【插件执行记录】" not in inactive["content"]

    request("/api/accounts", {"action": "create", "name": "Independent studio"})
    shared = request("/api/studio")
    assert all(row["builtin"] for row in shared["templates"])
    assert any(item["id"] == skill["id"] for item in shared["skills"])
    assert next(item for item in shared["plugins"] if item["id"] == plugin["id"])["enabled"] is False
    request(route, expected=404)
    request("/api/projects", {"title": "Foreign template", "template_id": imported["id"]}, expected=404)
    request("/api/studio/toggle", {"kind": "plugin", "id": plugin["id"], "enabled": True})
    request("/api/studio/delete", {"kind": "skill", "id": skill["id"]})
    request("/api/accounts", {"action": "switch", "id": account})
    assert request(route)["extension_ids"] == selection
    assert request(route + "/extensions", selection)["extension_ids"] == selection
    request(route + "/extensions", {
        "skills": ["citations", "outline"],
        "plugins": [*BUILTIN_SELECTION["plugins"], plugin["id"]],
    })
    request(route + "/run", {"instruction": "全局重新启用后再起草。", "revision": False})
    active, _ = await_job(request, route)
    assert active["content"].endswith("【插件执行记录】")
    assert next(agent for agent in active["agents"] if agent["id"] == "reviewer")["status"] == "skipped"
    request("/api/studio/toggle", {"kind": "plugin", "id": plugin["id"], "enabled": False})
    return imported["id"], plugin["id"]


def exercise_extension_migration(directory):
    with mock_model(_writing_answer) as (endpoint, _):
        return _exercise_extension_migration(directory, endpoint)


def _exercise_extension_migration(directory, endpoint):
    from backend.engine import Engine
    from backend.profile import ProfileStore
    from backend.studio import StudioStore

    profile = ProfileStore(directory)
    first_account = profile.list_accounts()["activeId"]
    fixtures = []
    for name, account in (("第一账号", first_account), ("第二账号", None)):
        if account is None:
            account = profile.create_account(name)["account"]["id"]
        data = profile.account_data_dir()
        old_extension = StudioStore(data).save("plugin", {
            "name": name, "stage": "both",
            "operations": [{"op": "append", "text": f"旧插件{name}"}],
        })
        project = Engine(data).create_project(name)
        project.pop("extension_ids")
        project.pop("extension_selection_version")
        old_path = data / "projects" / (project["id"] + ".json")
        old_path.write_text(json.dumps(project, ensure_ascii=False), encoding="utf-8")
        fixtures.append((account, old_extension["id"], "/api/projects/" + project["id"],
                         old_path, old_path.read_bytes()))
    profile.switch_account(first_account)
    first, second = fixtures
    with local_app(directory) as request:
        assert request(first[2])["extension_ids"] == {
            **BUILTIN_SELECTION, "plugins": [*BUILTIN_SELECTION["plugins"], first[1]],
        }
        assert first[3].read_bytes() == first[4]
        assert {item["id"] for item in request("/api/studio")["plugins"] if not item["builtin"]} == {first[1], second[1]}
        set_model(request, endpoint)
        request(first[2] + "/run", {"instruction": "起草迁移测试。"})
        draft, _ = await_job(request, first[2])
        assert draft["content"].endswith("旧插件第一账号") and "旧插件第二账号" not in draft["content"]
        request("/api/studio/delete", {"kind": "plugin", "id": second[1]})
    with local_app(directory) as request:
        request("/api/accounts", {"action": "switch", "id": second[0]})
        second_selection = {**BUILTIN_SELECTION, "plugins": [*BUILTIN_SELECTION["plugins"], second[1]]}
        assert request(second[2])["extension_ids"] == second_selection
        assert second[3].read_bytes() == second[4]
        assert [item["id"] for item in request("/api/studio")["plugins"] if not item["builtin"]] == [first[1]]
        set_model(request, endpoint)
        request(second[2] + "/run", {"instruction": "起草迁移测试。"})
        written, _ = await_job(request, second[2])
        assert "旧插件" not in written["content"]
        backup = request("/api/backup")
        request("/api/backup", {"backup": backup})
        copied = next(p for p in request("/api/projects") if p["id"] != written["id"])
        assert copied["extension_ids"] == second_selection
        fresh = request("/api/projects", {"title": "无需全局扩展的项目"})
        route = "/api/projects/" + fresh["id"]
        request(route + "/extensions", {"skills": [], "plugins": []})
    (directory / "extensions.json").write_text("damaged test catalog", encoding="ascii")
    with local_app(directory) as request:
        request("/api/studio", expected=409)
        assert request(route)["extension_ids"] == {"skills": [], "plugins": []}
        request(route + "/run", {"instruction": "独立起草。"})
        await_job(request, route)
    print("PASS legacy account extension migration, deletion, backup and restart")


def exercise_template_model(request):
    payload = {"requirements": "生成实施验收模板。"}
    answer = {"name": "模型模板", "description": "", "outline": "## 验证计划",
              "instructions": "列出操作及验收标准"}
    responses = iter((answer, "Invalid model output"))
    with mock_model(lambda _body, _headers: next(responses)) as (endpoint, calls):
        set_model(request, endpoint, "template-fixture")
        result = request("/api/studio/generate", payload)
        assert result["mode"] == "model" and result["template"]["name"] == "模型模板"
        failure = request("/api/studio/generate", payload, expected=400)
        assert "template" not in failure
        request("/api/studio/generate", {**payload, "use_model": False}, expected=409)
        assert [json.loads(body["messages"][-1]["content"]) for _, body in calls] == [payload, payload]


def main():
    with tempfile.TemporaryDirectory(prefix="formalex-storage-") as directory:
        exercise_storage(Path(directory))
    with tempfile.TemporaryDirectory(prefix="formalex-extension-migration-") as directory:
        exercise_extension_migration(Path(directory))
    with tempfile.TemporaryDirectory(prefix="formalex-studio-") as directory:
        with local_app(directory) as request:
            template_id, plugin_id = exercise_studio(request)
            exercise_template_model(request)
        with local_app(directory) as request:
            studio = request("/api/studio")
            assert next(t for t in studio["templates"] if t["id"] == template_id)["name"] == "访谈模板"
            assert next(p for p in studio["plugins"] if p["id"] == plugin_id)["enabled"] is False
    print("PASS templates, shared extension installation, project selection and persistence")
    with tempfile.TemporaryDirectory(prefix="formalex-smoke-") as directory:
        with local_app(directory) as request:
            account_id, pid = exercise(request)
        with local_app(directory) as request:
            assert request("/api/settings")["account"] is None
            request("/api/accounts", {"action": "switch", "id": account_id})
            article = request("/api/projects/" + pid)
            assert len(article["versions"]) == 4 and not article["archived"]
    print("PASS restart persistence")


if __name__ == "__main__":
    main()
