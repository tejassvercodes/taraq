import pytest
from fastapi.testclient import TestClient
from helpers import KEYS, PATH, auth

from backend import config
from backend.main import create_app

from helpers import BASE  # isort: skip


@pytest.fixture(autouse=True)
def private_folder(tmp_path_factory, monkeypatch):
    """Tests never read or write this computer's real keys."""
    monkeypatch.setattr(config, "ROOT", tmp_path_factory.mktemp("local"))


@pytest.fixture
def now():
    return [BASE]


@pytest.fixture
def client(tmp_path, now):
    """The whole server without its background loops. Signed in as the car."""
    app = create_app(tmp_path / "service.sqlite", KEYS, lambda: now[0], workers=False)
    with TestClient(app) as client:
        client.headers.update(auth())
        yield client


@pytest.fixture
def post(client):
    return lambda role, route, **body: client.post(f"{PATH}/{route}", json=body, headers=auth(role))


@pytest.fixture
def read(client):
    return lambda role="coordinator": client.get(PATH, headers=auth(role)).json()
