"""Remove one safety limit at a time from a copy of TARAQ. The tests must notice every time.

python -m tools.mutation_check          the server, in under a minute
python -m tools.mutation_check --car    the car app, needs the Android SDK
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
CAR = "android/app/src/main/java/dev/taraq/guardian/"
NEEDED = ("backend", "data", "tests", "tools", "android/app/src/main/res/raw", "docs/drill")
SKIP = shutil.ignore_patterns("__pycache__", "node_modules", "build", ".gradle", ".kotlin", ".local")


class Mutation(NamedTuple):
    name: str
    file: str
    old: str
    new: str
    tests: str


SERVER = (
    Mutation("60 s call window", "backend/dialler.py", "CALL_WINDOW = 60", "CALL_WINDOW = 61", "guards"),
    Mutation(
        "late cancellation stops the call",
        "backend/dialler.py",
        'or "late_cancellation_review" in s["flags"]',
        "",
        "guards",
    ),
    Mutation(
        "120 s late alert is held",
        "backend/engine.py",
        "MAX_UPLOAD_DELAY = 120",
        "MAX_UPLOAD_DELAY = 121",
        "guards",
    ),
    Mutation(
        "reconfirm timer", "backend/engine.py", "RECONFIRM_DELAY = 120", "RECONFIRM_DELAY = 121", "guards"
    ),
    Mutation(
        "cancelling holds the call",
        "backend/engine.py",
        'flag(s, "late_cancellation_review")\n    hold_call(c.db, s, c.now)',
        'flag(s, "late_cancellation_review")',
        "guards",
    ),
    Mutation("pairing guesses", "backend/pairing.py", "GUESSES = 5", "GUESSES = 6", "guards"),
    Mutation("live page role check", "backend/stream.py", "if role not in MAY_WATCH:", "if False:", "guards"),
    Mutation(
        "role check on a change",
        "backend/routes_incidents.py",
        "role: str = allow(allowed))",
        "role: str = allow(*STAFF, allowed))",
        "guards",
    ),
    Mutation(
        "write lock", "backend/store.py", '"BEGIN IMMEDIATE" if write else "BEGIN"', '"BEGIN"', "guards"
    ),
    Mutation(
        "no text while under review",
        "backend/texts.py",
        '(reviewed, "Incident inactive or under review"),',
        "",
        "guards",
    ),
    Mutation("allowance", "backend/allowance.py", "used(db, channel) <", "used(db, channel) <=", "guards"),
    Mutation("body limit", "backend/protect.py", "if len(body) > MAX_BODY:", "if False:", "protect"),
    Mutation(
        "origin check",
        "backend/protect.py",
        'headers.get("origin", f"http://{host}") != f"http://{host}"',
        "False",
        "protect",
    ),
    Mutation(
        "typed confirmation",
        "tools/test_communications.py",
        "!= APPROVE_CALL\n",
        "== None\n",
        "live_guards",
    ),
    Mutation(
        "only known words reach the voice agent",
        "backend/describe.py",
        "_known(place(s), PLACES)",
        "place(s)",
        "live_guards",
    ),
)
CAR_APP = (
    Mutation("crash threshold", CAR + "Impact.kt", "g >= threshold", "g > threshold", "ImpactTest"),
    Mutation(
        "GPS accuracy limit",
        CAR + "Journey.kt",
        "MAX_ACCURACY = 30.0",
        "MAX_ACCURACY = 10.0",
        "LocationEvaluationTest",
    ),
    Mutation(
        "carriageway side",
        CAR + "Journey.kt",
        '"SW" to "towards Cuttack", "NE" to "towards Chandikhol"',
        '"SW" to "towards Chandikhol", "NE" to "towards Cuttack"',
        "JourneyTest",
    ),
)


def change(root: Path, mutation: Mutation) -> None:
    file = root / mutation.file
    text = file.read_text(encoding="utf8").replace(mutation.old, mutation.new)
    file.write_text(text, encoding="utf8", newline="\n")


def run(command: list[str], folder: Path) -> bool:
    """True when the tests pass, False when a test fails. Anything else is a mistake in this tool."""
    private = ("SARVAM_API_KEY", "FAST2SMS_API_KEY")
    env = {name: value for name, value in os.environ.items() if name not in private}
    done = subprocess.run(command, cwd=folder, env=env, capture_output=True, timeout=300)  # noqa: S603
    output = done.stdout + done.stderr
    tested = b" failed" in output or b"There were failing tests" in output
    if done.returncode and not tested:
        raise SystemExit("The tests could not run:\n" + output.decode(errors="replace")[-2000:])
    return done.returncode == 0


def server_tests(root: Path, names: set[str]) -> bool:
    files = [f"tests/test_{name}.py" for name in sorted(names)]
    return run([sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", *files], root)


def copy(target: Path) -> Path:
    for name in NEEDED:
        if (ROOT / name).exists():
            shutil.copytree(ROOT / name, target / name, ignore=SKIP)
    for file in (*ROOT.glob("*.py"), ROOT / "pyproject.toml"):
        shutil.copy(file, target)
    return target


def check_text(mutations: tuple[Mutation, ...]) -> None:
    """Every limit must still be where this list says, before any time is spent."""
    for mutation in mutations:
        if (ROOT / mutation.file).read_text(encoding="utf8").count(mutation.old) != 1:
            raise SystemExit(f"{mutation.name}: update the text to look for in {mutation.file}")


def survives_server(mutation: Mutation) -> bool:
    with tempfile.TemporaryDirectory() as folder:
        root = copy(Path(folder))
        change(root, mutation)
        return server_tests(root, {mutation.tests})


def check_server() -> list[str]:
    check_text(SERVER)
    if not server_tests(ROOT, {mutation.tests for mutation in SERVER}):
        raise SystemExit("The tests fail before any change. Fix them first.")
    with ThreadPoolExecutor(4) as pool:
        return report(SERVER, list(pool.map(survives_server, SERVER)))


def check_car() -> list[str]:
    check_text(CAR_APP)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        root = Path(folder) / "android"
        shutil.copytree(ROOT / "android", root, ignore=SKIP)
        gradle = [str(root / "gradlew.bat")] if os.name == "nt" else ["sh", "gradlew"]

        def passes(tests: str) -> bool:
            only = ["--tests", "dev.taraq.guardian." + tests]
            return run([*gradle, ":app:testDebugUnitTest", "--console=plain", *only], root)

        if not passes("*"):
            raise SystemExit("The car tests fail before any change. Fix them first.")
        survived = []
        for mutation in CAR_APP:
            file = Path(folder) / mutation.file
            original = file.read_bytes()
            change(Path(folder), mutation)
            survived.append(passes(mutation.tests))
            file.write_bytes(original)
        return report(CAR_APP, survived)


def report(mutations: tuple[Mutation, ...], survived: list[bool]) -> list[str]:
    for mutation, missed in zip(mutations, survived, strict=True):
        print(f"{'NOT NOTICED' if missed else 'noticed':12} {mutation.name}")
    return [mutation.name for mutation, missed in zip(mutations, survived, strict=True) if missed]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--car", action="store_true")
    missed = check_car() if parser.parse_args().car else check_server()
    if missed:
        raise SystemExit(f"{len(missed)} removed limits went unnoticed")
    print("Every removed limit was noticed")


if __name__ == "__main__":
    main()
