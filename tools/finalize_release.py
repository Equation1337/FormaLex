"""Assemble the source archive and checksums beside the five platform builds."""
import argparse
import hashlib
import os
import runpy
import stat
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parents[1]
VERSION = runpy.run_path(str(ROOT / "backend/profile.py"))["VERSION"]
TARGETS = ("Windows-x86_64.exe", "Linux-x86_64.tar.gz", "Linux-arm64.tar.gz",
           "macOS-x86_64.zip", "macOS-arm64.zip")


def source_files():
    paths = {"README.md", "LICENSE", ".gitattributes", ".gitignore", "server.py", "tools/vendor-files.txt"}
    for name in (ROOT / "tools/vendor-files.txt").read_text(encoding="utf-8").splitlines():
        paths.add("backend/vendor/" + name)
    for pattern in ("backend/*.py", "tools/*.py", "tools/*.cs", "tools/licenses/**/*",
                    "tools/unix/*", ".github/workflows/*.yml", ".github/scripts/*.py", "web/*"):
        for file in ROOT.glob(pattern):
            if file.is_file() and not file.is_symlink() and file.name != "artwork.png":
                paths.add(file.relative_to(ROOT).as_posix())
    return sorted(paths)


def write_sources(target):
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as item:
        pending = Path(item.name)
    try:
        with ZipFile(pending, "w") as archive:
            for relative in source_files():
                entry = ZipInfo(f"FormaLex-{VERSION}/{relative}")
                entry.create_system = 3
                executable = relative.startswith("tools/unix/") and (
                    relative.endswith((".command", ".sh")) or relative.endswith("/install-desktop"))
                mode = 0o755 if executable else 0o644
                entry.external_attr = (stat.S_IFREG | mode) << 16
                archive.writestr(entry, (ROOT / relative).read_bytes(), ZIP_DEFLATED, compresslevel=6)
        os.replace(pending, target)
    finally:
        pending.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=ROOT / "dist" / VERSION)
    directory = parser.parse_args().directory.resolve()
    outputs = [directory / f"FormaLex-{VERSION}-{target}" for target in TARGETS]
    for file in outputs:
        if not file.is_file():
            parser.error(f"Missing platform package: {file}")
    source = directory / f"FormaLex-{VERSION}-source.zip"
    write_sources(source)
    lines = []
    for file in [*outputs, source]:
        with file.open("rb") as stream:
            lines.append(f"{hashlib.file_digest(stream, 'sha256').hexdigest()}  {file.name}")
    with tempfile.NamedTemporaryFile(dir=directory, delete=False) as staged:
        staged.write(("\n".join(lines) + "\n").encode("ascii"))
    os.replace(staged.name, directory / "SHA256SUMS.txt")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
