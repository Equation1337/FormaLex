"""FormaLex local application server. Requires Python 3.11 or later."""
import argparse
import base64
import json
import mimetypes
import os
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

from backend.engine import Engine
from backend.examples import add_examples
from backend.formats import export_document, import_document, import_references, install_latex, latex_status
from backend.profile import ProfileStore, VERSION, default_workspace

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"


class Workspace:
    def __init__(self, path):
        self.profile = ProfileStore(path)
        self.engines = {}
        self.lock = threading.RLock()
        self.path = path
        if self.profile.created:
            engine = self.engine()
            if not engine.list_projects():
                list(add_examples(engine))
            (path / "welcomed").touch()

    def engine(self):
        with self.lock:
            location = self.profile.account_data_dir()
            if location not in self.engines:
                self.engines[location] = Engine(location)
            return self.engines[location]


class Handler(BaseHTTPRequestHandler):
    server_version = "FormaLex/" + VERSION

    def log_message(self, *args):
        pass

    def reply(self, body, content_type="application/json; charset=utf-8", status=200, download=None):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        if download:
            self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + quote(download))
        self.end_headers()
        self.wfile.write(body)

    def input_json(self):
        if self.headers.get_content_type() != "application/json":
            raise ValueError("接口需要 JSON 格式。")
        size = int(self.headers.get("Content-Length", 0))
        if not 0 <= size <= 64 * 1024 * 1024:
            raise ValueError("单次请求超过 64 MB。")
        body = json.loads(self.rfile.read(size) or b"{}")
        if not isinstance(body, dict):
            raise ValueError("请求格式无效。")
        return body

    def do_GET(self):
        self.handle_request(False)

    def do_POST(self):
        self.handle_request(True)

    def handle_request(self, write):
        try:
            addr = self.headers.get("Host", "")
            allowed = {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}
            if addr not in allowed or (write and self.headers.get("Origin", "http://" + addr) != "http://" + addr):
                raise PermissionError("本地服务仅接受同源访问。")
            url = urlsplit(self.path)
            parts = [unquote(p) for p in url.path.strip("/").split("/") if p]
            if parts == ["font-cjk.ttf"] and not write:
                self.reply((ROOT / "backend/vendor/ZCOOLXiaoWei-Regular.ttf").read_bytes(), "font/ttf")
                return
            if parts[:1] != ["api"] and not write:
                path = WEB / (parts[0] if len(parts) == 1 else "index.html")
                if len(parts) > 1 or path.resolve().parent != WEB or not path.is_file():
                    self.reply({"error": "文件不存在"}, status=404)
                    return
                mime = {".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".svg":"image/svg+xml"}.get(path.suffix, mimetypes.guess_type(path.name)[0] or "application/octet-stream")
                self.reply(path.read_bytes(), mime)
                return
            body = self.input_json() if write else {}
            self.route(parts[1:], parse_qs(url.query), body, write)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            return
        except PermissionError as exc:
            if exc.filename:
                self.reply({"error": "当前系统账号没有访问此工作区位置的权限。",
                            "code": "workspace_access_denied", "path": os.fsdecode(exc.filename)}, status=403)
            else:
                self.reply({"error": str(exc)}, status=403)
        except KeyError:
            self.reply({"error": "所选内容已不存在。"}, status=404)
        except (ValueError, TypeError, UnicodeError) as exc:
            self.reply({"error": str(exc)}, status=400)
        except RuntimeError as exc:
            self.reply({"error": str(exc)}, status=409)
        except Exception as exc:
            print(f"Request interrupted ({type(exc).__name__})", file=sys.stderr)
            self.reply({"error": "操作未完成，请检查本地数据目录或稍后重试。"}, status=500)

    def route(self, parts, query, body, write):
        workspace = self.server.workspace
        profile = workspace.profile
        path = "/".join(parts)
        if path == "health" and not write:
            return self.reply({"app": "FormaLex", "version": VERSION})
        account_reply = None
        model = None
        latex_enabled = True
        with workspace.lock:
            account_id = profile.list_accounts()["activeId"]
            expected = self.headers.get("X-FormaLex-Account")
            if expected is not None and expected != (account_id or ""):
                return self.reply({"error": "当前账号已切换，请刷新页面后重试。", "code": "account_changed"}, status=409)
            if path == "settings":
                account_reply = profile.update_settings(body) if write else profile.get_settings()
            elif path == "accounts" and write:
                action = body.get("action")
                if action == "create":
                    account_reply = profile.create_account(body["name"])
                elif action == "switch":
                    account_reply = profile.switch_account(body["id"])
                elif action == "logout":
                    account_reply = profile.logout()
                else:
                    raise ValueError("未知账号操作。")
            elif path == "feedback" and write:
                account_reply = profile.feedback(body.get("message", ""))
            else:
                # Bind the project store, model credentials and plug-in policy to the same identity.
                if not account_id:
                    raise PermissionError("请先选择本机账号。")
                if parts[:1] in (["projects"], ["backup"]):
                    engine = workspace.engine()
                if len(parts) == 3 and parts[0] == "projects" and parts[2] == "run" and write:
                    model = profile.model_config()
                if path == "latex/install" or (len(parts) == 3 and parts[2] == "export"):
                    latex_enabled = next(p["enabled"] for p in profile.get_settings()["plugins"] if p["id"] == "latex")
        if account_reply is not None:
            return self.reply(account_reply)
        if path == "quota" and not write:
            return self.reply(profile.quota(refresh=query.get("refresh") in (["1"], ["true"]), account_id=account_id))
        if path == "update" and not write:
            return self.reply(profile.check_updates())
        if path == "latex" and not write:
            return self.reply(latex_status())
        if path == "latex/install" and write:
            if not latex_enabled:
                raise RuntimeError("请先启用 LaTeX 插件。")
            return self.reply(install_latex())
        if path == "backup":
            if write:
                backup = body.get("backup", {})
                if backup.get("format") != "formalex-projects-v1" or not isinstance(backup.get("projects"), list):
                    raise ValueError("请选择 FormaLex 项目备份文件。")
                restored = []
                try:
                    for project in backup["projects"]:
                        restored.append(engine.import_project(project)["id"])
                except Exception:
                    for pid in restored:
                        engine.delete_project(pid)
                    raise
                return self.reply({"imported": len(restored)})
            projects = [engine.get_project(p["id"]) for p in engine.list_projects()]
            if any(p["job"]["status"] == "running" for p in projects):
                raise RuntimeError("有工作流正在执行，请在完成后备份。")
            return self.reply({"format": "formalex-projects-v1", "projects": projects})
        if path == "projects":
            if write:
                return self.reply(engine.create_project(body["title"], body.get("description", ""), body.get("kind", "写作项目")))
            return self.reply(engine.list_projects())
        if len(parts) in (2, 3) and parts[0] == "projects":
            pid = parts[1]
            action = parts[2] if len(parts) == 3 else ""
            if not write:
                if action == "live":
                    return self.reply(engine.get_live(pid, query.get("job", [""])[0], int(query.get("offset", ["0"])[0])))
                project = engine.get_project(pid)
                if not action:
                    return self.reply(project)
                if action == "export":
                    if project["stage"] != "approved" or project["job"]["status"] == "running":
                        raise RuntimeError("请先审核通过当前版本，再导出终稿。")
                    if "version" in query and query["version"] != [project.get("approved_version")]:
                        raise RuntimeError("终稿版本已发生变化，请重新查看后导出。")
                    fmt = query.get("format", ["docx"])[0].lower()
                    if fmt == "tex" and not latex_enabled:
                        raise RuntimeError("请在设置中启用 LaTeX 插件。")
                    data, mime, filename = export_document(project["title"], project["content"], fmt, use_latex=latex_enabled)
                    return self.reply(data, mime, download=filename)
            else:
                if action == "sources":
                    name = body["name"]
                    kind = Path(name).suffix.lower().lstrip(".") or "text"
                    data = base64.b64decode(body["data"], validate=True) if "data" in body else None
                    if kind in {"bib", "bibtex", "ris"}:
                        entries = import_references(name, data if data is not None else body["text"].encode("utf-8"))
                        if entries:
                            return self.reply(engine.add_sources(pid, [(entry_name, text, kind) for entry_name, text in entries]))
                    content = import_document(name, data) if data is not None else body["text"]
                    return self.reply(engine.add_source(pid, name, content, kind))
                if action == "remove-source":
                    return self.reply(engine.delete_source(pid, body["id"]))
                if action == "delete":
                    engine.delete_project(pid, archived_only=True)
                    return self.reply({"deleted": True})
                if action == "run":
                    return self.reply(engine.run(pid, body["instruction"], config=model, revision=bool(body.get("revision"))))
                if action == "messages":
                    return self.reply(engine.add_message(pid, body["content"]))
                if action == "draft":
                    return self.reply(engine.save_draft(pid, body["content"], body.get("label", "手动修订"), expected_version=body.get("expected_version")))
                if action == "approve":
                    return self.reply(engine.approve(pid, expected_version=body.get("expected_version")))
                if action == "restore":
                    return self.reply(engine.restore(pid, body["version_id"]))
                if action == "update":
                    return self.reply(engine.update_project(pid, **{k:v for k,v in body.items() if k in ("title","description","archived","kind")}))
        self.reply({"error":"此操作不存在。"}, status=404)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true")
    parser.add_argument("--control-stdin", action="store_true")
    parser.add_argument("--data-dir", type=Path, default=os.environ.get("FORMALEX_DATA_DIR"))
    opts = parser.parse_args()
    app = ThreadingHTTPServer(("127.0.0.1", opts.port), Handler)
    app.workspace = Workspace(opts.data_dir.expanduser() if opts.data_dir else default_workspace())
    if opts.control_stdin:
        def watch_launcher():
            for line in sys.stdin:
                if line.strip().lower() == "stop":
                    break
            app.shutdown()
        threading.Thread(target=watch_launcher, daemon=True).start()
    if opts.open:
        threading.Timer(.2, lambda: webbrowser.open(f"http://127.0.0.1:{app.server_port}/")).start()
    print(f"FormaLex http://127.0.0.1:{app.server_port}/", flush=True)
    try:
        app.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.server_close()


if __name__ == "__main__":
    main()
