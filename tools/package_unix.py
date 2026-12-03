"""Package FormaLex with a relocatable native CPython for Linux or macOS."""
import argparse
from dataclasses import dataclass
import gzip
import hashlib
import io
import os
from pathlib import Path, PurePosixPath
import plistlib
import posixpath
import re
import runpy
import stat
import struct
import tarfile
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parents[1]
UNIX = ROOT / "tools/unix"
VENDOR = (ROOT / "tools/vendor-files.txt").read_text(encoding="utf-8").splitlines()
NOTICE_DIR = ROOT / "tools/licenses/python-build-standalone-20261124"
WEB_TYPES = {".js", ".css", ".html", ".svg", ".png", ".woff2", ".webp", ".ico"}


@dataclass
class Entry:
    mode: int
    data: bytes = b""


def regular(data, executable=False):
    return Entry(stat.S_IFREG | (0o755 if executable else 0o644), data)


def safe_name(name):
    path = PurePosixPath(name)
    if not path.parts or path.is_absolute() or ".." in path.parts or "\\" in name or ":" in name:
        raise ValueError(f"Invalid runtime path: {name!r}")
    return path.as_posix()


def symlink(name, target):
    if not target or target.startswith("/") or "\\" in target or ":" in target:
        raise ValueError(f"Runtime link is not relocatable: {name} -> {target}")
    relative = posixpath.normpath(posixpath.join(posixpath.dirname(name), target))
    if relative == ".." or relative.startswith("../"):
        raise ValueError(f"Runtime link leaves bundle: {name} -> {target}")
    return Entry(stat.S_IFLNK | 0o777, target.encode("utf-8"))


def runtime_from_tar(path, checksum):
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != checksum.lower():
        raise ValueError(f"Runtime SHA-256 mismatch: {path.name}")
    entries = {}
    with tarfile.open(path, "r|gz") as archive:
        for member in archive:
            source = PurePosixPath(safe_name(member.name))
            if source.parts[0] != "python":
                raise ValueError("Expected a python-build-standalone install_only archive")
            if len(source.parts) == 1 and member.isdir():
                continue
            name = source.relative_to("python").as_posix()
            if name in entries:
                raise ValueError(f"Duplicate runtime path: {name}")
            if member.issym():
                entry = symlink(name, member.linkname)
            elif member.isdir():
                entry = Entry(stat.S_IFDIR | 0o755)
            elif member.isfile():
                entry = regular(archive.extractfile(member).read(), member.mode & 0o111)
            else:
                raise ValueError(f"Unsupported runtime archive member: {name}")
            entries[name] = entry
    return entries


def runtime_from_dir(path):
    entries = {}
    for item in sorted(path.rglob("*")):
        name = safe_name(item.relative_to(path).as_posix())
        mode = item.lstat().st_mode
        if stat.S_ISLNK(mode):
            entries[name] = symlink(name, os.readlink(item))
        elif stat.S_ISDIR(mode):
            entries[name] = Entry(stat.S_IFDIR | 0o755)
        elif stat.S_ISREG(mode):
            entries[name] = regular(item.read_bytes(), mode & 0o111)
        else:
            raise ValueError(f"Unsupported runtime directory member: {name}")
    return entries


def verify_runtime(entries, platform, arch):
    name = "bin/python3"
    seen = set()
    while name not in seen:
        seen.add(name)
        entry = entries.get(name)
        if entry is None:
            raise ValueError(f"Missing runtime executable: {name}")
        if not stat.S_ISLNK(entry.mode):
            break
        name = posixpath.normpath(posixpath.join(posixpath.dirname(name), entry.data.decode("utf-8")))
    else:
        raise ValueError("Runtime executable link loop")
    if not stat.S_ISREG(entry.mode) or not (entry.mode & 0o111):
        raise ValueError("Runtime executable missing execute permission")
    data = entry.data
    if platform == "linux":
        expected = 62 if arch == "x86_64" else 183
        if data[:6] != b"\x7fELF\x02\x01" or int.from_bytes(data[18:20], "little") != expected:
            raise ValueError("Python ELF executable does not match the requested architecture")
    else:
        expected = 0x1000007 if arch == "x86_64" else 0x100000C
        if data[:4] != b"\xcf\xfa\xed\xfe" or int.from_bytes(data[4:8], "little") != expected:
            raise ValueError("Python Mach-O executable does not match the requested architecture")
    versions = (re.fullmatch(r"lib/python3\.(\d+)/os\.py", name) for name in entries)
    if not any(match and int(match[1]) >= 11 for match in versions):
        raise ValueError("Expected a Python 3.11+ standard library")
    return data


def mac_minimum_version(binary):
    count = struct.unpack_from("<I", binary, 16)[0]
    offset = 32
    for _ in range(count):
        command, size = struct.unpack_from("<II", binary, offset)
        if command in (0x24, 0x32):  # LC_VERSION_MIN_MACOSX or LC_BUILD_VERSION
            version = struct.unpack_from("<I", binary, offset + (8 if command == 0x24 else 12))[0]
            return f"{version >> 16}.{(version >> 8) & 0xff}.{version & 0xff}"
        if size < 8 or offset + size > len(binary):
            break
        offset += size
    raise ValueError("Missing deployment target in Python Mach-O executable")


def application():
    paths = [ROOT / "README.md", ROOT / "LICENSE", ROOT / "server.py", ROOT / "tools/portable_launcher.py"]
    paths += sorted((ROOT / "backend").glob("*.py"))
    paths += [ROOT / "backend/vendor" / n for n in VENDOR]
    paths += [p for p in sorted((ROOT / "web").rglob("*"))
              if p.is_file() and p.suffix.lower() in WEB_TYPES and p.name != "artwork.png"]
    return {p.relative_to(ROOT).as_posix(): regular(p.read_bytes()) for p in paths}


def payload(platform, version, runtime, binary):
    prefix = "FormaLex" if platform == "linux" else "FormaLex.app/Contents/Resources"
    entries = {prefix + "/app/" + name: item for name, item in application().items()}
    entries.update({prefix + "/runtime/" + name: item for name, item in runtime.items()})
    for notice in sorted(NOTICE_DIR.glob("LICENSE*")):
        entries[prefix + "/licenses/python-build-standalone/" + notice.name] = regular(notice.read_bytes())
    shell = regular((UNIX / "formalex.sh").read_bytes().replace(b"\r\n", b"\n"), True)
    if platform == "linux":
        entries["FormaLex/formalex"] = shell
        entries["FormaLex/install-desktop"] = regular((UNIX / "install-desktop").read_bytes().replace(b"\r\n", b"\n"), True)
        entries["FormaLex/app/tools/install_desktop.py"] = regular((UNIX / "install_desktop.py").read_bytes())
    else:
        entries["FormaLex.app/Contents/MacOS/FormaLex"] = shell
        entries[prefix + "/FormaLex.icns"] = regular((UNIX / "FormaLex.icns").read_bytes())
        plist = {
            "CFBundleName": "FormaLex", "CFBundleDisplayName": "FormaLex",
            "CFBundleExecutable": "FormaLex", "CFBundleIdentifier": "app.formalex.desktop",
            "CFBundleVersion": version, "CFBundleShortVersionString": version,
            "CFBundlePackageType": "APPL", "CFBundleInfoDictionaryVersion": "6.0",
            "CFBundleIconFile": "FormaLex.icns", "LSMinimumSystemVersion": mac_minimum_version(binary),
            "LSApplicationCategoryType": "public.app-category.productivity",
            "CFBundleDevelopmentRegion": "zh_CN", "LSUIElement": True,
        }
        entries["FormaLex.app/Contents/Info.plist"] = regular(plistlib.dumps(plist))
        entries["停止 FormaLex.command"] = regular((UNIX / "stop-macos.command").read_bytes().replace(b"\r\n", b"\n"), True)
    for name in list(entries):
        for parent in PurePosixPath(name).parents:
            if parent.parts:
                entries.setdefault(parent.as_posix(), Entry(stat.S_IFDIR | 0o755))
    return entries


def write_archive(path, platform, entries):
    if platform == "macos":
        with ZipFile(path, "w") as archive:
            for name, entry in sorted(entries.items()):
                directory = stat.S_ISDIR(entry.mode)
                info = ZipInfo(name + ("/" if directory else ""), (2000, 1, 1, 0, 0, 0))
                info.create_system = 3
                info.external_attr = (entry.mode << 16) | (0x10 if directory else 0)
                archive.writestr(info, entry.data, compress_type=ZIP_DEFLATED, compresslevel=6)
    else:
        with path.open("wb") as raw, gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0, compresslevel=6) as gz:
            with tarfile.open(fileobj=gz, mode="w|", format=tarfile.PAX_FORMAT) as archive:
                for name, entry in sorted(entries.items()):
                    info = tarfile.TarInfo(name)
                    info.mode = stat.S_IMODE(entry.mode)
                    if stat.S_ISLNK(entry.mode):
                        info.type = tarfile.SYMTYPE
                        info.linkname = entry.data.decode("utf-8")
                    elif stat.S_ISDIR(entry.mode):
                        info.type = tarfile.DIRTYPE
                    else:
                        info.size = len(entry.data)
                    archive.addfile(info, io.BytesIO(entry.data) if info.isreg() else None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--platform", choices=("linux", "macos"), required=True)
    parser.add_argument("--arch", choices=("x86_64", "arm64"), required=True)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--runtime-dir", type=Path, help="Relocatable CPython tree containing bin/python3")
    source.add_argument("--runtime-archive", type=Path, help="python-build-standalone install_only .tar.gz")
    parser.add_argument("--runtime-sha256", help="Expected SHA-256 for the trusted source archive")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    if bool(args.runtime_archive) != bool(args.runtime_sha256):
        parser.error("Pass --runtime-archive and --runtime-sha256 together")
    runtime = (runtime_from_tar(args.runtime_archive, args.runtime_sha256) if args.runtime_archive
               else runtime_from_dir(args.runtime_dir))
    binary = verify_runtime(runtime, args.platform, args.arch)
    version = runpy.run_path(str(ROOT / "backend/profile.py"))["VERSION"]
    entries = payload(args.platform, version, runtime, binary)
    label = "Linux" if args.platform == "linux" else "macOS"
    suffix = ".tar.gz" if args.platform == "linux" else ".zip"
    dest = args.output_dir / f"FormaLex-{version}-{label}-{args.arch}{suffix}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=dest.parent, prefix=".formalex-", delete=False) as out:
        temporary = Path(out.name)
    try:
        write_archive(temporary, args.platform, entries)
        os.replace(temporary, dest)
    finally:
        temporary.unlink(missing_ok=True)
    with dest.open("rb") as result:
        digest = hashlib.file_digest(result, "sha256").hexdigest()
    print(f"{dest}  {dest.stat().st_size:,} bytes\n{digest}")


if __name__ == "__main__":
    main()
