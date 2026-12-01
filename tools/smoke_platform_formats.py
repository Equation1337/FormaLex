"""Offline release checks for the packaged font and per-platform TeX installer."""
import hashlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend/vendor/pypdf.zip"))
from backend import formats
from pypdf import PdfReader


def check_pdf():
    sample = "一只灰鹤在河岸🌿停留；实验 α→β，误差≤π ✅"
    with patch.object(formats, "_find_tex", return_value=(None, None)), \
            patch.object(formats, "_browser", return_value=None), \
            patch.object(formats, "_print_fonts", return_value=[formats.PRINT_FONT, formats.EMOJI_FONT, formats.SYMBOL_FONT]):
        data, _, _ = formats.export_document("研究记录", "# 研究记录\n\n" + sample, "pdf")
    page = PdfReader(io.BytesIO(data)).pages[0]
    assert sample in page.extract_text()
    fonts = page["/Resources"]["/Font"]
    assert len(fonts) == 3
    for ref in fonts.values():
        font = ref.get_object()["/DescendantFonts"][0].get_object()
        assert font["/FontDescriptor"]["/FontFile2"].get_data()[:4] == b"\x00\x01\x00\x00"
        assert any(font["/CIDToGIDMap"].get_data())

    # TeX engines can exit successfully even when their chosen font drops a character.
    # A successful export must preserve the original text in that case as well.
    incomplete = formats._offline_pdf([("p", "研究记录")])
    def imperfect_tex(args, cwd, **kwargs):
        (Path(cwd) / "article.pdf").write_bytes(incomplete)
        return subprocess.CompletedProcess(args, 0, stdout=b"", stderr=b"")

    with patch.object(formats, "_find_tex", return_value=("Tectonic", "tectonic")), \
            patch.object(formats.subprocess, "run", side_effect=imperfect_tex), \
            patch.object(formats, "_browser", return_value=None):
        recovered, _, _ = formats.export_document("研究记录", sample, "pdf")
        assert sample in PdfReader(io.BytesIO(recovered)).pages[0].extract_text()


def check_installer():
    marker = b"test fixture"
    for (system, machine), release in formats._TECTONIC_RELEASES.items():
        alias = {"x86_64": "AMD64", "aarch64": "arm64"}[machine]
        with patch.object(formats.platform, "system", return_value=system), \
                patch.object(formats.platform, "machine", return_value=alias):
            assert formats._tectonic_release() == release
        packed = io.BytesIO()
        if system == "Windows":
            name = "tectonic.exe"
            with ZipFile(packed, "w") as archive:
                archive.writestr(name, marker)
        else:
            name = "tectonic"
            with tarfile.open(fileobj=packed, mode="w:gz") as archive:
                member = tarfile.TarInfo(name)
                member.size = len(marker)
                archive.addfile(member, io.BytesIO(marker))
        blob = packed.getvalue()
        checksum = hashlib.sha256(blob).hexdigest()
        def validate(args, **kwargs):
            assert args[1:] == ["--version"]
            assert Path(args[0]).read_bytes() == marker
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(formats, "_tectonic_home", return_value=Path(folder)), \
                patch.object(formats, "urlopen", side_effect=lambda *a, **k: io.BytesIO(blob)), \
                patch.object(formats.subprocess, "run", side_effect=validate) as run:
            formats._install_worker((release[0], checksum))
            assert (Path(folder) / name).read_bytes() == marker and run.call_count == 1
            if system != "Windows" and os.name != "nt":
                assert os.access(Path(folder) / name, os.X_OK)
            formats._install_worker((release[0], "0" * 64))
            assert (Path(folder) / name).read_bytes() == marker and run.call_count == 1
            assert "SHA-256" in formats._INSTALL["message"]


if __name__ == "__main__":
    check_pdf()
    check_installer()
    print("PASS embedded Chinese PDF and verified/failed TeX installation on all release targets")
