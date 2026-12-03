"""Build the self-contained Windows x64 release from a Windows CPython 3.12 distribution."""
import argparse
import hashlib
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
RUNTIME_FILES = (
    "python.exe", "python3.dll", "python312.dll", "vcruntime140.dll",
    "vcruntime140_1.dll", "LICENSE.txt",
)
DLLS = (
    "_asyncio.pyd", "_bz2.pyd", "_ctypes.pyd", "_decimal.pyd", "_elementtree.pyd",
    "_hashlib.pyd", "_lzma.pyd", "_multiprocessing.pyd", "_overlapped.pyd",
    "_queue.pyd", "_socket.pyd", "_sqlite3.pyd", "_ssl.pyd", "_uuid.pyd", "_wmi.pyd",
    "_zoneinfo.pyd", "pyexpat.pyd", "select.pyd", "unicodedata.pyd",
    "libcrypto-3-x64.dll", "libffi-8.dll", "libssl-3-x64.dll", "sqlite3.dll",
)
SKIP_PY = {"__pycache__", "test", "tests", "site-packages", "ensurepip", "idlelib",
           "tkinter", "turtledemo", "curses", "dbm", "lib2to3", "msilib",
           "venv", "__phello__"}
SDK_FILES = ("Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.WinForms.dll", "WebView2Loader.dll")

def find_python(requested):
    candidates = [requested, os.environ.get("CODEX_PRIMARY_RUNTIME_PYTHON")]
    tool = shutil.which("tectonic")
    if tool:
        candidates.append(Path(tool).resolve().parents[2] / "python")
    candidates.append(sys.base_prefix)
    for value in candidates:
        if value:
            home = Path(value)
            if home.is_file():
                home = home.parent
            if (home / "python312.dll").is_file() and (home / "Lib/encodings").is_dir():
                return home
    raise SystemExit("Provide --python-home with a Windows x64 CPython 3.12 installation.")

def icon(dest):
    renderer = shutil.which("magick")
    if not renderer:
        raise SystemExit("ImageMagick is required to convert web/mark.svg to the Windows application icon.")
    subprocess.run([renderer, "-background", "none", "-density", "384", str(ROOT/"web/mark.svg"),
                    "-resize", "256x256", "-define", "icon:auto-resize=256,128,64,48,32,24,16",
                    str(dest)], check=True)

def compiler():
    csc = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    if not csc.exists():
        raise SystemExit("Windows .NET Framework 4.x x64 C# compiler is required to build.")
    return [str(csc), "/nologo", "/platform:x64", "/optimize+", "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll"]

def copy_sdk(requested, dest):
    sdk = Path(requested or os.environ.get("FORMALEX_WEBVIEW2_SDK") or
               Path(os.environ["ProgramFiles"]) / "Microsoft Office/root/Office16/ADDINS/Microsoft Power Query for Excel Integrated/bin")
    for name in SDK_FILES:
        options = [sdk / name]
        if name == "WebView2Loader.dll":
            options.extend([sdk / "runtimes/win-x64/native" / name, sdk / "build/native/x64" / name])
        else:
            options.append(sdk / "lib/net462" / name)
            options.append(sdk / "lib/net45" / name)
        found = next((option for option in options if option.is_file()), None)
        if not found:
            raise SystemExit(f"Missing {name}. Supply --webview2-sdk with a matching x64 Microsoft.Web.WebView2 SDK.")
        copy_file(found, dest/name)
    for name in ("LICENSE.txt","LICENSE","NOTICE.txt"):
        if (sdk/name).is_file():
            copy_file(sdk/name, dest/name)

def compile_desktop(dest):
    args = compiler() + ["/target:library", "/r:System.Web.Extensions.dll"]
    args += ["/r:" + str(dest / name) for name in SDK_FILES[:2]]
    subprocess.run(args + ["/out:" + str(dest/"FormaLex.Desktop.dll"), str(ROOT/"tools/DesktopWindow.cs")], check=True)

def build_exe(stage, work, dest):
    archive, manifest = work / "payload.zip", work / "manifest.tsv"
    records = []
    with ZipFile(archive, "w", ZIP_DEFLATED, compresslevel=7) as payload:
        for path in sorted(stage.rglob("*")):
            if path.is_file():
                relative = path.relative_to(stage).as_posix()
                records.append(hashlib.sha256(path.read_bytes()).hexdigest() + "\t" + relative)
                payload.write(path, relative)
    manifest.write_bytes(("\n".join(records) + "\n").encode("utf-8"))
    iconfile = work / "FormaLex.ico"
    icon(iconfile)
    version = runpy.run_path(str(stage / "backend/profile.py"))["VERSION"] + ".0"
    attributes = work / "ReleaseVersion.cs"
    attributes.write_text(
        "using System.Reflection;\n"
        f'[assembly: AssemblyVersion("{version}")]\n'
        f'[assembly: AssemblyFileVersion("{version}")]\n', encoding="utf-8")
    dpi = work / "application.manifest"
    dpi.write_text(f"""<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
<assemblyIdentity name="FormaLex.Desktop" version="{version}" type="win32" />
<trustInfo xmlns="urn:schemas-microsoft-com:asm.v3"><security><requestedPrivileges>
<requestedExecutionLevel level="asInvoker" uiAccess="false" /></requestedPrivileges></security></trustInfo>
<application xmlns="urn:schemas-microsoft-com:asm.v3"><windowsSettings>
<dpiAware xmlns="http://schemas.microsoft.com/SMI/2005/WindowsSettings">true/pm</dpiAware>
<dpiAwareness xmlns="http://schemas.microsoft.com/SMI/2016/WindowsSettings">PerMonitorV2,PerMonitor</dpiAwareness>
</windowsSettings></application></assembly>""", encoding="utf-8")
    exe = work / "FormaLex.exe"
    subprocess.run(compiler() + [
        "/target:winexe", "/r:System.IO.Compression.dll", "/r:System.IO.Compression.FileSystem.dll",
        "/win32icon:" + str(iconfile), "/win32manifest:" + str(dpi),
        "/resource:" + str(archive) + ",FormaLex.Payload", "/resource:" + str(manifest) + ",FormaLex.Manifest",
        "/out:" + str(exe), str(ROOT / "tools/Launcher.cs"), str(attributes)
    ], check=True)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=dest.parent, prefix="formalex-", suffix=".tmp", delete=False) as pending:
        staging = Path(pending.name)
    try:
        shutil.copyfile(exe, staging)
        os.replace(staging, dest)
    finally:
        staging.unlink(missing_ok=True)
    return len(records)

def copy_file(src, dest):
    dest.parent.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(src,dest)

def prepare_runtime(home,target):
    probe = subprocess.check_output([str(home/"python.exe"),"-I","-c",
        "import struct,sys; print(sys.winver, struct.calcsize('P'))"],text=True).strip()
    if probe != "3.12 8":
        raise SystemExit("Expected Windows x64 CPython 3.12.")
    for filename in RUNTIME_FILES:
        copy_file(home/filename,target/filename)
    for filename in DLLS:
        copy_file(home/"DLLs"/filename,target/"DLLs"/filename)
    for notice in (ROOT/"tools/licenses").glob("*.txt"):
        copy_file(notice,target/"licenses"/notice.name)
    # Some Windows builds load a trust-policy PEM relative to ssl.__file__.
    # OpenSSL accepts a filesystem path for it, so keep both pieces unpacked.
    copy_file(home/"Lib/ssl.py",target/"Lib/ssl.py")
    for cert in (home/"Lib").glob("*.pem"):
        copy_file(cert,target/"Lib"/cert.name)
    with ZipFile(target/"python312.zip","w",ZIP_DEFLATED,compresslevel=6) as lib:
        for base, dirs, files in os.walk(home/"Lib"):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_PY)
            for name in sorted(files):
                if name.endswith(".py"):
                    path = Path(base)/name
                    relative=path.relative_to(home/"Lib").as_posix()
                    if relative != "ssl.py":
                        lib.write(path,relative)
    (target/"python312._pth").write_text("Lib\npython312.zip\n.\nDLLs\n..\n",encoding="ascii")

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python-home", type=Path)
    parser.add_argument("--webview2-sdk", type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / "dist/FormaLex.exe")
    args = parser.parse_args()
    dest = args.output.resolve()
    if dest.suffix.lower() != ".exe":
        raise SystemExit("Use an .exe output path for the desktop release.")
    with tempfile.TemporaryDirectory(prefix="FormaLex-desktop-build-") as tmp:
        work = Path(tmp)
        stage = work / "app"
        desktop = stage / "desktop"
        for relative in ("server.py", "README.md", "LICENSE"):
            copy_file(ROOT / relative, stage / relative)
        for name in (ROOT / "tools/vendor-files.txt").read_text(encoding="utf-8").splitlines():
            copy_file(ROOT / "backend/vendor" / name, stage / "backend/vendor" / name)
        for path in sorted((ROOT / "backend").glob("*.py")):
            copy_file(path, stage / "backend" / path.name)
        for path in sorted((ROOT / "web").rglob("*")):
            if path.is_file() and path.name != "artwork.png" and path.suffix.lower() in {".js", ".css", ".html", ".svg", ".png", ".woff2", ".webp", ".ico"}:
                copy_file(path, stage / path.relative_to(ROOT))
        copy_sdk(args.webview2_sdk, desktop)
        compile_desktop(desktop)
        copy_file(ROOT / "tools/licenses/webview2-source.txt", desktop / "WebView2-notice.txt")
        prepare_runtime(find_python(args.python_home), stage / "runtime")
        subprocess.run([str(stage / "runtime/python.exe"), "-X", "utf8", "-B", "-c",
            "import ctypes, sqlite3, ssl, urllib.request, xml.etree.ElementTree, server, sys; "
            "assert ssl.create_default_context().get_ca_certs(); "
            "from backend import engine, profile, formats; "
            "from pathlib import Path; sys.path.insert(0,str(Path.cwd()/'backend/vendor/pypdf.zip')); "
            "import pypdf; assert sys.flags.isolated and Path(sys.executable).parent==Path.cwd()/'runtime'; "
            "print(sys.version.split()[0], pypdf.__version__)"], cwd=stage, check=True)
        total = build_exe(stage, work, dest)
        print(f"{dest}  {dest.stat().st_size:,} bytes  {total} resources")
        print(hashlib.sha256(dest.read_bytes()).hexdigest())

if __name__ == "__main__":
    main()
