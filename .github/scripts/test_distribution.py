"""Exercise the actual release artifact on its native OS, using a new workspace."""
import argparse
import contextlib
import hashlib
import io
import os
import platform
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import ProxyHandler, build_opener
from xml.etree import ElementTree
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from smoke import exercise, exercise_studio, exercise_template_model, http_client
from smoke_advanced import exercise_advanced
from smoke_models import exercise_models
from smoke_research import exercise_research
from smoke_review import exercise_review
from smoke_sample_formats import exercise_sample_formats
from smoke_word import exercise_word


def unpack(package, temp, arch):
    if os.name == "nt":
        exe = temp / "FormaLex.exe"
        shutil.copyfile(package, exe)
        return exe
    if sys.platform == "darwin":
        subprocess.run(["/usr/bin/ditto", "-x", "-k", str(package), str(temp)], check=True)
        bundle = temp / "FormaLex.app" / "Contents"
        subprocess.run(["/usr/bin/plutil", "-lint", str(bundle / "Info.plist")], check=True)
        runtime = bundle / "Resources" / "runtime"
        entry = bundle / "MacOS" / "FormaLex"
    else:
        subprocess.run(["tar", "-xzf", str(package), "-C", str(temp)], check=True)
        runtime = temp / "FormaLex" / "runtime"
        entry = temp / "FormaLex" / "formalex"
    # Verify the archive preserved executable bits, symlinks and shared libraries.
    subprocess.run([str(runtime / "bin/python3"), "-I", "-c",
                    "import ctypes, ssl, platform, sys, zlib; from pathlib import Path; "
                    "assert Path(sys.prefix).samefile(sys.argv[1]); "
                    "assert platform.machine() in sys.argv[2:]",
                    str(runtime), *(("aarch64", "arm64") if arch == "arm64" else ("x86_64",))],
                   cwd=temp, check=True)
    return entry


def unused_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_for_health(url, release, process=None):
    request = http_client(url)
    deadline = time.monotonic() + 55
    while time.monotonic() < deadline:
        if process and process.poll() is not None:
            raise RuntimeError(f"Desktop exited during startup ({process.returncode})")
        try:
            assert request("/api/health") == {"app": "FormaLex", "version": release}
            return request
        except OSError:
            time.sleep(.2)
    raise TimeoutError("Packaged local service did not respond")


@contextlib.contextmanager
def launch(exe, temp, data, release, env):
    port = unused_port()
    origin = f"http://127.0.0.1:{port}"
    common = [str(exe), "--data-dir", str(data)]
    args = [*common, "--port", str(port)]
    process = None
    options = dict(cwd=temp, env=env)
    if os.name == "nt":
        args += ["--cache-dir", str(temp / "desktop cache")]
        process = subprocess.Popen(args, **options)
    else:
        args.append("--no-browser")
        # LaunchServices resolves the .app using the same entry as Finder.
        if sys.platform == "darwin":
            command = ["/usr/bin/open", "-n", "-W", str(exe.parents[2]), "--args", *args[1:]]
        else:
            command = args
        subprocess.run(command, check=True, timeout=90, **options)
    try:
        request = wait_for_health(origin, release, process)
        # A second launch must reuse the open workspace.
        subprocess.run(args, check=True, timeout=20, **options)
        if os.name != "nt":
            answer = subprocess.check_output([*common, "--status"], text=True, timeout=10, **options)
            assert answer.strip().rstrip("/") == origin, answer
        yield request, origin
    finally:
        try:
            subprocess.run([*common, "--stop"], check=True, timeout=20, **options)
            if process:
                assert process.wait(timeout=35) == 0
        finally:
            if process and process.poll() is None:
                process.terminate()
                process.wait(timeout=10)
        with socket.socket() as sock:
            sock.settimeout(2)
            assert sock.connect_ex(("127.0.0.1", port)) != 0, "Service still running after stop"


def check_exports(request, origin, article):
    sys.path.insert(0, str(ROOT / "backend/vendor/pypdf.zip"))
    from pypdf import PdfReader

    route = "/api/projects/" + article["id"]
    version = article["versions"][-1]["id"]
    assert "图书馆" in article["content"] and "🌿" in article["content"]
    request(route + "/approve", {"expected_version": version})
    # The PDF path must work offline on a fresh installation without TeX.
    request("/api/settings", {"plugins": {"latex": False}})
    opener = build_opener(ProxyHandler({}))
    for fmt in ("pdf", "docx", "md", "html", "txt", "tex"):
        if fmt == "tex":
            request("/api/settings", {"plugins": {"latex": True}})
        try:
            with opener.open(origin + route + f"/export?format={fmt}&version={version}", timeout=100) as response:
                assert "attachment;" in response.headers["Content-Disposition"]
                data = response.read()
        except HTTPError as exc:
            raise RuntimeError(f"{fmt} export returned {exc.code}: {exc.read().decode()}") from exc
        if fmt == "pdf":
            pages = PdfReader(io.BytesIO(data)).pages
            text = "".join(page.extract_text() for page in pages)
        elif fmt == "docx":
            with ZipFile(io.BytesIO(data)) as archive:
                word = ElementTree.fromstring(archive.read("word/document.xml"))
                text = "".join(word.itertext())
        else:
            text = data.decode("utf-8-sig")
        normalized = "".join(text.split())
        assert "图书馆" in normalized and "🌿" in normalized, f"Unreadable manuscript in {fmt} export"
    print("PASS six packaged export formats with readable manuscript text")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--arch", choices=("x86_64", "arm64"), required=True)
    args = parser.parse_args()
    actual = {"amd64": "x86_64", "aarch64": "arm64"}.get(platform.machine().lower(), platform.machine().lower())
    assert actual == args.arch, (actual, args.arch)
    package, = [p.resolve() for p in args.directory.iterdir()
                if p.name.endswith((".tar.gz", ".zip", ".exe"))]
    # WebView2 can retain a crash-report file briefly after its owning form closes.
    with tempfile.TemporaryDirectory(prefix="FormaLex native QA ", ignore_cleanup_errors=os.name == "nt") as disposable:
        temp = Path(disposable)
        data = temp / "作者 workspace"
        exe = unpack(package, temp, args.arch)
        env = os.environ.copy()
        if os.name != "nt":
            # A package accidentally invoking system Python fails this smoke.
            shim = temp / "path"
            shim.mkdir()
            for name in ("python", "python3"):
                path = shim / name
                path.write_text("#!/bin/sh\nexit 89\n", encoding="ascii")
                path.chmod(0o755)
            env["PATH"] = str(shim) + os.pathsep + env["PATH"]
            if sys.platform.startswith("linux"):
                env["XDG_DATA_HOME"] = str(temp / "xdg data")
                subprocess.run([str(exe.parent / "install-desktop")], cwd=temp, env=env, check=True)
                menu = Path(env["XDG_DATA_HOME"]) / "applications" / "formalex.desktop"
                assert str(exe) in menu.read_text(encoding="utf-8")
        with launch(exe, temp, data, args.version, env) as (request, _):
            for src in sorted((ROOT / "web").iterdir()):
                if src.is_file() and src.name != "artwork.png" and src.suffix.lower() in {
                    ".js", ".css", ".html", ".svg", ".png", ".woff2", ".webp", ".ico",
                }:
                    assert request("/" + src.name) == src.read_bytes(), f"Stale packaged asset {src.name}"
            account, project = exercise(request)
        with launch(exe, temp, data, args.version, env) as (request, origin):
            request("/api/accounts", {"action": "switch", "id": account})
            article = request("/api/projects/" + project)
            assert len(article["versions"]) == 4 and article["sources"] and article["messages"]
            check_exports(request, origin, article)
            request("/api/accounts", {"action": "create", "name": "Packaged studio fixture"})
            exercise_studio(request)
            exercise_template_model(request)
            print("PASS packaged template and extension workflows")
            exercise_word(request)
            exercise_review(request)
            exercise_advanced(request, data)
            exercise_sample_formats(request)
            exercise_models(request)
            exercise_research(request)
    with package.open("rb") as contents:
        checksum = hashlib.file_digest(contents, "sha256").hexdigest()
    package.with_name(package.name + ".sha256").write_text(
        f"{checksum}  {package.name}\n", encoding="ascii")
    print(f"PASS reopened installed distribution: {package.name} {checksum}")


if __name__ == "__main__":
    main()
