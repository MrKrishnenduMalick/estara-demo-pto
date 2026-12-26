from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from pydantic import SecretStr

from estara.platform.errors import Problem
from estara.realestate import dograh_bridge


def test_dograh_bridge_token_is_workspace_scoped_and_expires(monkeypatch):
    monkeypatch.setattr(dograh_bridge, "settings", lambda: SimpleNamespace(dograh_bridge_secret=SecretStr("test-bridge-secret-" + "x" * 32)))
    workspace = "12345678-1234-5678-1234-567812345678"
    token = dograh_bridge.issue_token(workspace, int((datetime.now(UTC) + timedelta(minutes=5)).timestamp()))
    assert str(dograh_bridge._workspace("Bearer " + token)) == workspace


def test_dograh_bridge_rejects_tampered_token(monkeypatch):
    monkeypatch.setattr(dograh_bridge, "settings", lambda: SimpleNamespace(dograh_bridge_secret=SecretStr("test-bridge-secret-" + "x" * 32)))
    token = dograh_bridge.issue_token("12345678-1234-5678-1234-567812345678", int(datetime.now(UTC).timestamp()) + 300)
    with pytest.raises(Problem) as error:
        dograh_bridge._workspace("Bearer " + token + "tampered")
    assert error.value.status == 401


def test_dograh_bridge_rejects_expired_token(monkeypatch):
    monkeypatch.setattr(dograh_bridge, "settings", lambda: SimpleNamespace(dograh_bridge_secret=SecretStr("test-bridge-secret-" + "x" * 32)))
    token = dograh_bridge.issue_token("12345678-1234-5678-1234-567812345678", int(datetime.now(UTC).timestamp()) - 1)
    with pytest.raises(Problem) as error:
        dograh_bridge._workspace("Bearer " + token)
    assert error.value.status == 401


def test_dograh_bridge_requires_bearer_token():
    with pytest.raises(Problem) as error:
        dograh_bridge._workspace(None)
    assert error.value.status == 401
