"""Build the English voice prompts from data/prompts.json with a voice that ships with Windows.

python tools/make_prompts.py [output folder]
A list of words is a count: each word starts exactly one second after the last.
"""

import array
import json
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
RATE = 22050
SPEAK = r"""
Add-Type -AssemblyName System.Speech
$voice = New-Object System.Speech.Synthesis.SpeechSynthesizer
$voice.SelectVoice('Microsoft David Desktop')
$format = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(22050, 'Sixteen', 'Mono')
foreach ($item in (Get-Content -LiteralPath $args[0] -Raw -Encoding UTF8 | ConvertFrom-Json)) {
    $voice.Rate = $item.rate
    $voice.SetOutputToWaveFile($item.file, $format)
    $voice.Speak($item.text)
}
$voice.Dispose()
"""


def samples(path: Path) -> array.array:
    with wave.open(str(path)) as source:
        return array.array("h", source.readframes(source.getnframes()))


def audible(sound: array.array) -> array.array:
    loud = [i for i, value in enumerate(sound) if abs(value) > 300]
    return sound[loud[0] : loud[-1] + 1]


def count(words: list[array.array]) -> array.array:
    result = array.array("h", bytes(2 * RATE * len(words)))
    for second, word in enumerate(words):
        clip = audible(word)
        if len(clip) >= RATE:
            raise ValueError("A counted word must be shorter than one second")
        result[second * RATE : second * RATE + len(clip)] = clip
    return result


def main(output: Path) -> None:
    prompts = json.loads((BASE / "data/prompts.json").read_text(encoding="utf8"))
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        jobs, script = [], work / "speak.ps1"
        for name, text in prompts.items():
            words = text if isinstance(text, list) else [text]
            jobs += [
                dict(text=word, file=str(work / f"{name}-{i}.wav"), rate=2 if isinstance(text, list) else 0)
                for i, word in enumerate(words)
            ]
        (work / "jobs.json").write_text(json.dumps(jobs), encoding="utf8")
        script.write_text(SPEAK, encoding="utf8")
        shell = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File"]
        subprocess.run([*shell, str(script), str(work / "jobs.json")], check=True, timeout=120)
        for name, text in prompts.items():
            clips = [
                samples(work / f"{name}-{i}.wav") for i in range(len(text) if isinstance(text, list) else 1)
            ]
            with wave.open(str(output / f"{name}.wav"), "wb") as target:
                target.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
                target.writeframes((count(clips) if isinstance(text, list) else clips[0]).tobytes())


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else BASE / "android/app/src/main/res/raw")
