"""Register the extracted FormaLex folder in the current user's Linux app menu."""
import os
from pathlib import Path
import tempfile


def exec_argument(value):
    # Apply Exec argument quoting before desktop-entry string escaping.
    raw = "".join("\\" + ch if ch in '\\"$`' else ch for ch in value)
    return '"' + raw.replace("\\", "\\\\").replace("%", "%%") + '"'


def main():
    bundle = Path(__file__).resolve().parents[2]
    if any(ord(ch) < 32 for ch in str(bundle)):
        raise SystemExit("目录名含控制字符，请先将 FormaLex 移到其他目录。")
    configured = Path(os.environ.get("XDG_DATA_HOME", ""))
    directory = (configured if configured.is_absolute() else Path.home() / ".local/share") / "applications"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "formalex.desktop"
    launcher = exec_argument(str(bundle / "formalex"))
    icon = str(bundle / "app/web/mark.svg").replace("\\", "\\\\")
    contents = (
        "[Desktop Entry]\nVersion=1.0\nType=Application\nName=FormaLex\n"
        "Comment=Local writing workspace\nComment[zh_CN]=本地写作工作台\n"
        f"Exec={launcher}\nIcon={icon}\nTerminal=false\n"
        "Categories=Office;WordProcessor;\nActions=Stop;\n\n"
        "[Desktop Action Stop]\nName=Stop local service\nName[zh_CN]=关闭本地服务\n"
        f"Exec={launcher} --stop\n"
    )
    with tempfile.NamedTemporaryFile(dir=directory, prefix=".formalex-", delete=False) as out:
        temp = Path(out.name)
    try:
        temp.write_text(contents, encoding="utf-8")
        temp.chmod(0o644)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)
    print(f"已添加应用菜单入口：{path}")


if __name__ == "__main__":
    main()
