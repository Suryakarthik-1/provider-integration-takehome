import importlib
import sys

import httpx
import pytest
from fastapi.testclient import TestClient

sys.dont_write_bytecode = True

from provider import mock_provider
from service import app as service_app


@pytest.fixture
def provider():
    mock_provider.reset_state()
    with TestClient(mock_provider.app, base_url="http://provider") as client:
        yield client


@pytest.fixture
def service(provider, monkeypatch):
    monkeypatch.setattr(service_app, "http", provider_http())
    monkeypatch.setattr(service_app, "PROVIDER_URL", "http://provider")
    service_app.LEDGER.clear()
    service_app.submissions.completed.clear()
    service_app.submissions.pending.clear()
    with TestClient(service_app.app, raise_server_exceptions=False) as client:
        yield client


def provider_http():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=mock_provider.app))


@pytest.fixture
def wrapper(provider, monkeypatch):
    wrapper_app = importlib.reload(importlib.import_module("wrapper.app"))
    monkeypatch.setattr(wrapper_app, "http", provider_http())
    monkeypatch.setattr(wrapper_app, "PROVIDER_URL", "http://provider")
    with TestClient(wrapper_app.app, raise_server_exceptions=False) as client:
        yield client
