"""Build the submission ZIP. Refuses to write it if any private value from .env or .local is inside.

python tools/make_zip.py OUTPUT.zip
"""
import json
import os
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {".local", ".venv", "venv", ".git", ".gradle", ".kotlin", ".idea", "build", "__pycache__", ".pytest_cache", "node_modules"}
SKIP_FILES = {".env", "local.properties"}
SKIP_ENDINGS = (".zip", ".tar", ".log", ".apk", ".pyc")
APK = ROOT / "android/app/build/outputs/apk/debug/app-debug.apk"

files = {}
for folder, dirs, names in os.walk(ROOT):
    dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
    for name in names:
        path = Path(folder) / name
        if name in SKIP_FILES or name.endswith(SKIP_ENDINGS) or ".sqlite" in name:
            continue
        files["TARAQ_PoC/" + path.relative_to(ROOT).as_posix()] = path
files["TARAQ_PoC/android/app/build/outputs/apk/debug/app-debug.apk"] = APK

private = {}
env = ROOT / ".env"
if env.exists():
    for line in env.read_text(encoding="utf-8-sig").splitlines():
        if "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            for item in value.strip().strip("\"'").split(","):
                item = item.strip()
                if len(item) > 7 and item.lower() not in ("simulated", "fast2sms"):
                    private[item] = key.strip()
                    if re.fullmatch(r"\+\d{11,14}", item):
                        private[item[-10:]] = key.strip()
tokens = ROOT / ".local/tokens.json"
if tokens.exists():
    private.update({v: "token " + k for k, v in json.loads(tokens.read_text()).items()})

found = set()
for name, path in files.items():
    data = path.read_bytes()
    if path.suffix == ".apk":
        with zipfile.ZipFile(path) as apk:
            data = b"".join(apk.read(n) for n in apk.namelist())
    found |= {(label, name) for value, label in private.items() if value.encode() in data}
if found:
    raise SystemExit("Private values found, nothing written: " + str(sorted(found)))

with zipfile.ZipFile(sys.argv[1], "x", zipfile.ZIP_DEFLATED) as out:
    for name, path in sorted(files.items()):
        out.write(path, name)
print(len(files), "files,", os.path.getsize(sys.argv[1]) // 1024 // 1024, "MB. Checked against", len(private), "private values.")
