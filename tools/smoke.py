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
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener


ROOT = Path(__file__).resolve().parents[1]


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
    started = request(route + "/run", {"instruction": "根据观察资料写一篇研究简报。"})
    assert started["job"]["status"] == "running" and started["job"]["mode"] == "local"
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


def main():
    with tempfile.TemporaryDirectory(prefix="formalex-storage-") as directory:
        exercise_storage(Path(directory))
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
