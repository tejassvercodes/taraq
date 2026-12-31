"""Talks to the car app on an Android Automotive emulator through adb."""

import os
import re
import subprocess
from pathlib import Path
from xml.etree import ElementTree

PACKAGE = "dev.taraq.guardian"
SDK = Path(os.environ.get("ANDROID_HOME") or Path.home() / "AppData/Local/Android/Sdk")
ADB = SDK / "platform-tools" / ("adb.exe" if os.name == "nt" else "adb")


class Car:
    def __init__(self, serial: str) -> None:
        if not re.fullmatch(r"emulator-[0-9]+|127\.0\.0\.1:[0-9]+", serial):
            raise ValueError("Select a local Android emulator.")
        self.serial = serial

    def shell(self, *args: str) -> str:
        command = [str(ADB), "-s", self.serial, "shell", *args]
        done = subprocess.run(
            command, capture_output=True, text=True, encoding="utf8", timeout=15, check=True
        )
        return done.stdout.strip()

    def is_emulator(self) -> bool:
        """True only for an Automotive emulator, so a real car or phone is never used."""
        try:
            if not self.serial.startswith("emulator-") and self.shell("getprop", "ro.kernel.qemu") != "1":
                return False
            return "android.hardware.type.automotive" in self.shell("pm", "list", "features")
        except (OSError, subprocess.SubprocessError):
            return False

    def private(self, path: str) -> str:
        """Read one of the app's own files. Works only for a debug build."""
        user = self.shell("am", "get-current-user")
        if not user.isdecimal():
            raise ValueError("Could not identify the active Android user.")
        return self.shell("run-as", PACKAGE, "--user", user, "cat", path)

    def settings(self) -> ElementTree.Element:
        return ElementTree.fromstring(self.private("shared_prefs/settings.xml"))  # noqa: S314 # nosec B314 our own app's file

    def installed_digest(self) -> str:
        path = self.shell("pm", "path", PACKAGE).splitlines()[0].split(":", 1)[1]
        return self.shell("sha256sum", path).split()[0]

    def open_app(self) -> None:
        self.shell("am", "start", "-n", f"{PACKAGE}/.MainActivity")


def text(settings: ElementTree.Element, name: str) -> str:
    return (settings.findtext(f"./string[@name='{name}']") or "").strip()


def is_on(settings: ElementTree.Element, name: str, default: bool = False) -> bool:
    found = settings.find(f"./boolean[@name='{name}']")
    return default if found is None else found.get("value") == "true"
