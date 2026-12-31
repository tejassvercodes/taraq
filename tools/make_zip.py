"""Builds the submission ZIP. Refuses to write it if any private value from .env or .local is inside.

python tools/make_zip.py OUTPUT.zip
"""

import json
import os
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APK = "android/app/build/outputs/apk/drill/app-drill.apk"
SKIP_FOLDERS = {
    ".git", ".gradle", ".idea", ".kotlin", ".local", ".mypy_cache", ".pytest_cache", ".ruff_cache", ".venv",
    "__pycache__", "build", "node_modules", "venv",
}  # fmt: skip
SKIP_FILES = {".env", "local.properties"}
SKIP_ENDINGS = (".zip", ".tar", ".log", ".apk", ".pyc")
PUBLIC_VALUES = ("simulated", "fast2sms")


def wanted(root: Path) -> dict[str, Path]:
    files = {}
    for folder, folders, names in os.walk(root):
        folders[:] = [name for name in folders if name not in SKIP_FOLDERS]
        for name in names:
            path = Path(folder) / name
            if name not in SKIP_FILES and not name.endswith(SKIP_ENDINGS) and ".sqlite" not in name:
                files["TARAQ_PoC/" + path.relative_to(root).as_posix()] = path
    files["TARAQ_PoC/" + APK] = root / APK
    return files


def private_values(root: Path) -> dict[str, str]:
    """Every value that must never leave this computer, with the name to show if it is found."""
    private = {}
    env, tokens = root / ".env", root / ".local/tokens.json"
    lines = env.read_text(encoding="utf-8-sig").splitlines() if env.exists() else []
    for line in lines:
        key, _, value = line.partition("=")
        for item in map(str.strip, value.strip().strip("\"'").split(",")):
            if line.startswith("#") or len(item) <= 7 or item.lower() in PUBLIC_VALUES:
                continue
            private[item] = key.strip()
            if re.fullmatch(r"\+\d{11,14}", item):
                private[item[-10:]] = key.strip()
    if tokens.exists():
        saved = json.loads(tokens.read_text(encoding="utf8"))
        private.update({token: "token " + role for role, token in saved.items()})
    key = root / ".local/contact.key"
    if key.exists():
        private[key.read_text(encoding="ascii").strip()] = "contact key"
    return private


def contents(path: Path) -> bytes:
    if path.suffix != ".apk":
        return path.read_bytes()
    with zipfile.ZipFile(path) as apk:
        return b"".join(apk.read(name) for name in apk.namelist())


def leaks(files: dict[str, Path], private: dict[str, str]) -> list[tuple[str, str]]:
    found = set()
    for name, path in files.items():
        data = contents(path)
        found |= {(label, name) for value, label in private.items() if value.encode() in data}
    return sorted(found)


def main(output: Path) -> None:
    files, private = wanted(ROOT), private_values(ROOT)
    found = leaks(files, private)
    if found:
        raise SystemExit(f"Private values found, nothing written: {found}")
    with zipfile.ZipFile(output, "x", zipfile.ZIP_DEFLATED) as out:
        for name, path in sorted(files.items()):
            out.write(path, name)
    size = output.stat().st_size // 1024 // 1024
    print(f"{len(files)} files, {size} MB. Checked against {len(private)} private values.")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
