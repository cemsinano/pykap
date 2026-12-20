from __future__ import annotations

from unittest.mock import MagicMock

import pytest


def pytest_addoption(parser):
    parser.addoption(
        "--live", action="store_true", default=False,
        help="also run tests that call the real KAP website",
    )


def pytest_configure(config):
    config.addinivalue_line("markers", "live: calls the real KAP website (run with --live)")


def pytest_collection_modifyitems(config, items):
    if config.getoption("--live"):
        return
    skip = pytest.mark.skip(reason="needs --live")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip)


@pytest.fixture
def make_response():
    """Factory for fake ``requests.Response`` objects."""
    def _make(json_data=None, text: str = "", headers: dict | None = None, content: bytes = b""):
        resp = MagicMock()
        resp.json.return_value = json_data
        resp.text = text
        resp.headers = headers or {}
        resp.content = content
        resp.raise_for_status = MagicMock()
        return resp
    return _make


@pytest.fixture
def kap(monkeypatch):
    """Replace pykap's shared HTTP session with a mock and return it.

    Set ``kap.request.return_value`` (or ``side_effect``) to control what KAP
    "answers"; inspect ``kap.request.call_args_list`` to see what was sent.
    """
    session = MagicMock()
    monkeypatch.setattr("pykap._http.session", lambda: session)
    return session
