"""Colours that people must be able to tell apart, measured from the files that ship (WCAG 2.2, AA)."""

import re
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "backend/web"
TEXT, SHAPE = 4.5, 3.0


def colours(name):
    return dict(re.findall(r"--([\w-]+):(#[0-9a-f]{6})\b", (WEB / name).read_text(encoding="utf8")))


def ratio(one, two):
    def light(colour):
        parts = [int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        linear = [p / 12.92 if p <= 0.04045 else ((p + 0.055) / 1.055) ** 2.4 for p in parts]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2] + 0.05

    a, b = light(one), light(two)
    return max(a, b) / min(a, b)


CONSOLE = [
    *((text, back, TEXT) for text in ("ink", "sub", "accent", "warn") for back in ("paper", "bg", "field")),
    ("accent", "selected", TEXT),
    ("ink", "selected", TEXT),
    ("on", "accent", TEXT),
    *(("edge", back, SHAPE) for back in ("paper", "bg", "field")),
    *((shape, "map", SHAPE) for shape in ("road", "desk", "chosen", "accent")),
]
SIMULATOR = [
    *((text, back, TEXT) for text in ("ink", "muted", "teal", "error") for back in ("paper", "bg")),
    ("on", "teal", TEXT),
    *(("edge", back, SHAPE) for back in ("paper", "bg")),
    ("switch", "paper", SHAPE),
    *((shape, "map", SHAPE) for shape in ("road", "street", "future", "teal")),
]


@pytest.mark.parametrize("front,back,least", CONSOLE)
def test_the_desk_pages(front, back, least):
    found = colours("ui.css")
    assert ratio(found[front], found[back]) >= least


@pytest.mark.parametrize("front,back,least", SIMULATOR)
def test_the_simulator(front, back, least):
    found = colours("simulator.css")
    assert ratio(found[front], found[back]) >= least


def test_the_map_uses_the_measured_colours():
    """A colour written directly into the script would escape the checks above."""
    drawing = (WEB / "console.js").read_text(encoding="utf8").split("function drawMap", 1)[1]
    assert not re.search(r"#[0-9a-f]{6}", drawing)
