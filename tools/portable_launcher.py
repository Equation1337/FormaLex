"""Start and control one FormaLex browser workspace on Linux or macOS."""
import argparse
import errno
import fcntl
import hashlib
import hmac
import http.client
import json
import os
from pathlib import Path
import secrets
import select
import signal
import stat
import subprocess
import sys
import threading
import time
import webbrowser

APP = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(APP))
from server import Handler, ThreadingHTTPServer, VERSION, Workspace
from backend.profile import default_workspace

CONTROL = "/_formalex/launcher/"
RECORD = ".formalex-instance"


def workspace_path(override):
    if override:
        return Path(override).expanduser().resolve()
    return default_workspace(os.environ.get("FORMALEX_LAUNCH_DIR", APP))


def try_lock(file):
    try:
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def record_file(data, create=False):
    flags = os.O_RDWR if create else os.O_RDONLY
    if create:
        data.mkdir(mode=0o700, parents=True, exist_ok=True)
        flags |= os.O_CREAT
    fd = os.open(data / RECORD, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise PermissionError("启动状态文件需要由当前用户独占读写：" + str(data / RECORD))
        return os.fdopen(fd, "r+" if create else "r", encoding="ascii")
    except BaseException:
        os.close(fd)
        raise


def control(info, action):
    connection = http.client.HTTPConnection("127.0.0.1", info["port"], timeout=1)
    try:
        connection.request("POST", CONTROL + action, headers={"X-FormaLex-Control": info["key"]})
        with connection.getresponse() as response:
            result = json.loads(response.read(4096))
            if response.status == 409:
                raise RuntimeError(result["error"])
            if response.status != 200 or result.get("app") != "FormaLex":
                raise ValueError("Unexpected launcher response")
            return result
    finally:
        connection.close()


def active_instance(data):
    # Keep the lock inode in place between launches. A crashed owner releases its
    # OS lock automatically, making its old port and token immediately irrelevant.
    try:
        marker = record_file(data)
    except FileNotFoundError:
        return None
    with marker:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if try_lock(marker):
                return None
            try:
                marker.seek(0)
                info = json.loads(marker.read(1024))
                if not isinstance(info.get("port"), int) or not isinstance(info.get("key"), str):
                    raise ValueError("Incomplete launch record")
                health = control(info, "status")
                return {**info, "version": health["version"]}
            except (OSError, ValueError, http.client.HTTPException):
                time.sleep(.08)
    raise RuntimeError("本地服务正在启动或关闭，暂时无法连接。")


class LocalServer(ThreadingHTTPServer):
    # Finish pending requests, including draft saves, before releasing the workspace.
    daemon_threads = False

    def writing(self):
        with self.workspace.lock:
            return any(row["job"]["status"] == "running"
                       for engine in self.workspace.engines.values() for row in engine.list_projects())


class LocalHandler(Handler):
    timeout = 15

    def do_POST(self):
        if self.path not in (CONTROL + "status", CONTROL + "stop"):
            return super().do_POST()
        key = self.headers.get("X-FormaLex-Control", "")
        if (self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}"
                or not key.isascii() or not hmac.compare_digest(key, self.server.key)):
            return self.reply({"error": "拒绝访问。"}, status=403)
        stopping = self.path == CONTROL + "stop"
        if stopping and self.server.writing():
            return self.reply({"error": "写作正在进行，请待本轮结束后再关闭工作区。"}, status=409)
        self.reply({"app": "FormaLex", "version": VERSION})
        if stopping:
            threading.Thread(target=self.server.shutdown, daemon=True).start()


def serve(data, port, ready):
    with record_file(data, create=True) as marker:
        while not try_lock(marker):
            old = active_instance(data)
            if old is not None:
                ready(existing_url(old))
                return
        marker.seek(0)
        marker.truncate()
        preferred = 21000 + int.from_bytes(hashlib.sha256(os.fsencode(data)).digest()[:2], "big") % 22000
        try:
            server = LocalServer(("127.0.0.1", preferred if port is None else port), LocalHandler)
        except OSError as exc:
            if port is not None or exc.errno != errno.EADDRINUSE:
                raise
            server = LocalServer(("127.0.0.1", 0), LocalHandler)
        with server:
            server.workspace = Workspace(data)
            server.key = secrets.token_hex(32)
            json.dump({"port": server.server_port, "key": server.key}, marker)
            marker.flush()
            worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .15})
            worker.start()
            try:
                signal.signal(signal.SIGTERM, lambda *_: server.shutdown())
                ready(f"http://127.0.0.1:{server.server_port}/")
                while worker.is_alive():
                    worker.join(.25)
            except KeyboardInterrupt:
                pass
            finally:
                server.shutdown()
                worker.join()
        # A concurrent request could have started a job just as stop arrived.
        while server.writing():
            time.sleep(.25)


def existing_url(info):
    if info["version"] != VERSION:
        raise RuntimeError(f"工作区正在运行 FormaLex {info['version']}。请保存后用 --stop 关闭，再启动 {VERSION}。")
    return f"http://127.0.0.1:{info['port']}/"


def start_background(data, port):
    args = [sys.executable, "-I", "-B", "-X", "utf8", str(Path(__file__).resolve()),
            "--background-worker", "--data-dir", str(data)]
    if port is not None:
        args.extend(["--port", str(port)])
    child = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, start_new_session=True, text=True, encoding="utf-8")
    with child.stdout as output:
        if not select.select([output], [], [], 35)[0]:
            raise RuntimeError("工作区启动超时。请用 --status 检查或用 --foreground 查看详情。")
        line = output.readline().strip()
        if not line.startswith("http://127.0.0.1:"):
            raise RuntimeError(line or "后台服务未能启动。")
    return line


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--stop", action="store_true", help="关闭这个工作区的本地服务")
    actions.add_argument("--status", action="store_true", help="显示正在运行的工作区地址")
    actions.add_argument("--foreground", action="store_true", help="在本终端运行，按 Ctrl+C 退出")
    actions.add_argument("--background-worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--no-browser", action="store_true", help="仅输出地址")
    parser.add_argument("--data-dir", default=os.environ.get("FORMALEX_DATA_DIR"), help="工作区数据目录")
    parser.add_argument("--port", type=int, help="本地端口，0 表示自动分配")
    args = parser.parse_args()
    if args.port is not None and not 0 <= args.port <= 65535:
        parser.error("--port 范围为 0–65535")
    data = workspace_path(args.data_dir)
    if args.background_worker:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")

    def announce(url):
        print(url, flush=True)
        if args.background_worker:
            # The launching process only waits for the first complete line.
            with open(os.devnull, "w") as quiet:
                os.dup2(quiet.fileno(), 1)
                os.dup2(quiet.fileno(), 2)
        elif not args.no_browser and (sys.platform == "darwin" or any(
                os.environ.get(k) for k in ("DISPLAY", "WAYLAND_DISPLAY", "BROWSER"))):
            webbrowser.open(url)

    if args.stop or args.status:
        current = active_instance(data)
        if args.status:
            if current:
                print(f"http://127.0.0.1:{current['port']}/")
            return 0 if current else 1
        if current:
            control(current, "stop")
            # Only wait for the lock of the instance just stopped. A new launch
            # by the user may legitimately acquire this workspace immediately.
            with record_file(data) as marker:
                deadline = time.monotonic() + 30
                while not try_lock(marker):
                    marker.seek(0)
                    if current["key"] not in marker.read(1024):
                        break
                    if time.monotonic() >= deadline:
                        raise RuntimeError("停止请求已收到，正在等待未完成的任务。")
                    time.sleep(.08)
        return 0
    if args.foreground or args.background_worker:
        serve(data, args.port, announce)
    else:
        current = active_instance(data)
        announce(existing_url(current) if current else start_background(data, args.port))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
    except (OSError, RuntimeError, ValueError, http.client.HTTPException) as exc:
        print(str(exc), file=sys.stderr, flush=True)
        sys.exit(1)
