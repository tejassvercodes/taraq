"""The Windows launchers refuse unsafe input before they touch anything. No device is needed."""

import json
import shutil
import socket
import subprocess
from contextlib import closing
from pathlib import Path

import pytest

import preflight
from tools import make_zip

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ("Start-Taraq.ps1", "Pair-Taraq.ps1", "android/install.ps1")
SHELL = shutil.which("powershell") or shutil.which("pwsh")
pytestmark = pytest.mark.skipif(not SHELL, reason="PowerShell is not installed")


def powershell(*args, folder=ROOT):
    command = [SHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", *map(str, args)]
    done = subprocess.run(command, cwd=folder, capture_output=True, text=True, timeout=20)
    return done.returncode, " ".join((done.stdout + done.stderr).split())


def test_every_launcher_can_be_read_by_powershell():
    files = ",".join(f"'{ROOT / name}'" for name in SCRIPTS)
    check = (
        f"foreach($f in {files}){{$e=$null;"
        "[void][Management.Automation.Language.Parser]::ParseFile($f,[ref]$null,[ref]$e);"
        "if($e.Count){$e;exit 1}}"
    )
    assert powershell("-Command", check)[0] == 0


@pytest.mark.parametrize("serial", ["R58M12ABCDE", "emulator-5554;calc", "emulator-"])
def test_only_an_emulator_can_be_installed_on(serial):
    code, said = powershell("-File", ROOT / "android/install.ps1", "-Serial", serial)
    assert code and "Choose an emulator" in said


@pytest.fixture
def port_8040():
    """Something else is using TARAQ's port."""
    with closing(socket.socket()) as taken:
        try:
            taken.bind(("127.0.0.1", 8040))
        except OSError:
            pytest.skip("Port 8040 is already in use on this computer")
        taken.listen()
        yield


@pytest.mark.skipif(not shutil.which("powershell"), reason="Needs Windows")
def test_a_busy_port_stops_the_launcher_and_nothing_else(port_8040):
    code, said = powershell("-File", ROOT / "Start-Taraq.ps1")
    assert code and "Port 8040 is in use" in said and "Nothing was stopped" in said


def test_pairing_accepts_only_known_pages():
    code, said = powershell("-File", ROOT / "Pair-Taraq.ps1", "-Page", "supervisor")
    assert code and "ValidateSet" in said


def test_pairing_without_a_server_says_what_to_do(tmp_path):
    """Runs a copy with a made-up token and a closed port, so no real key is read or sent."""
    with closing(socket.socket()) as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    text = (ROOT / "Pair-Taraq.ps1").read_text(encoding="utf8").replace(":8040", f":{port}")
    (tmp_path / "Pair-Taraq.ps1").write_text(text, encoding="utf8")
    (tmp_path / ".local").mkdir()
    (tmp_path / ".local/tokens.json").write_text(json.dumps({"dispatcher": "made-up"}), encoding="utf8")
    code, said = powershell("-File", tmp_path / "Pair-Taraq.ps1", "-Page", "dispatcher")
    assert code and "Check that the TARAQ server is running" in said
    assert "made-up" not in said


def test_every_tool_uses_the_same_car_build():
    """The readiness check once looked for a build that nothing installs any more."""
    assert preflight.APK.relative_to(ROOT).as_posix() == make_zip.APK
    for script in ("Start-Taraq.ps1", "android/install.ps1"):
        assert "drill\\app-drill.apk" in (ROOT / script).read_text(encoding="utf8")
    assert ":app:assembleDrill" in preflight.BUILD
