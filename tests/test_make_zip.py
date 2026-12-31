"""A private value must never end up in the ZIP that is handed in."""

import json

import pytest

from tools.make_zip import leaks, private_values

SECRETS = dict(
    provider="provider-key-1234", token="role-token-123456", contact="ab" * 32, phone="+919000000000"
)


@pytest.mark.parametrize("name", SECRETS)
def test_every_private_value_is_found(tmp_path, name):
    (tmp_path / ".local").mkdir()
    lines = f"SARVAM_API_KEY={SECRETS['provider']}\nDISPATCHER_NUMBER={SECRETS['phone']}\n"
    (tmp_path / ".env").write_text(lines, encoding="utf8")
    (tmp_path / ".local/tokens.json").write_text(json.dumps({"vehicle": SECRETS["token"]}), encoding="utf8")
    (tmp_path / ".local/contact.key").write_text(SECRETS["contact"], encoding="ascii")
    page = tmp_path / "page.html"
    page.write_text("<p>" + SECRETS[name][-10:] if name == "phone" else SECRETS[name], encoding="utf8")
    assert leaks({"page.html": page}, private_values(tmp_path))


def test_an_ordinary_file_is_accepted(tmp_path):
    page = tmp_path / "page.html"
    page.write_text("TRAINING DRILL", encoding="utf8")
    assert leaks({"page.html": page}, private_values(tmp_path)) == []
