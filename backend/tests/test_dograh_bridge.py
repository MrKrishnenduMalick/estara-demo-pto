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


def test_dograh_bridge_accepts_case_insensitive_bearer_scheme(monkeypatch):
    monkeypatch.setattr(dograh_bridge, "settings", lambda: SimpleNamespace(dograh_bridge_secret=SecretStr("test-bridge-secret-" + "x" * 32)))
    workspace = "12345678-1234-5678-1234-567812345678"
    token = dograh_bridge.issue_token(workspace, int((datetime.now(UTC) + timedelta(minutes=5)).timestamp()))
    assert str(dograh_bridge._workspace("bEaReR " + token)) == workspace


async def test_dograh_bridge_buyer_to_site_visit(workspace, monkeypatch):
    from .test_realestate import stock

    o = await workspace()
    await stock(o)
    secret = "integration-test-secret-" + "z" * 32
    monkeypatch.setattr(dograh_bridge, "settings", lambda: SimpleNamespace(dograh_bridge_secret=SecretStr(secret)))
    token = dograh_bridge.issue_token(str(o.ws), int(datetime.now(UTC).timestamp()) + 3600)
    headers = {"authorization": "Bearer " + token}

    created = await o.post("/v1/integrations/dograh/buyer-enquiries", {
        "name": "Dograh Buyer", "phone": "+919833000099", "language": "bn",
        "listing": "sale", "city": "Kolkata", "localities": ["New Town"],
        "property_types": ["apartment"], "bedrooms": 3, "budget": 9000000
    }, headers=headers)
    assert created["requirements_saved"] is True

    found = await o.post("/v1/integrations/dograh/properties/search", {
        "lead_id": created["lead_id"]
    }, headers=headers)
    assert found["matches"]
    assert found["matches"][0]["id"] == "A1"

    # Capacity one exposes retries after the first request consumes the slot.
    await o.patch("/v1/workspace", {"settings": {"visit_hours": {"capacity": 1}}})
    times = await o.post("/v1/integrations/dograh/visit-times", {
        "lead_id": created["lead_id"], "property_code": "A1"
    }, headers=headers)
    assert times["times"]
    payload = {
        "lead_id": created["lead_id"], "property_code": "A1",
        "starts_at": times["times"][0]["starts_at"]
    }
    requested = await o.post("/v1/integrations/dograh/site-visit-requests", payload, headers=headers)
    retried = await o.post("/v1/integrations/dograh/site-visit-requests", payload, headers=headers)
    assert requested["requested"] is True
    assert requested["status"] == "waiting_for_team_confirmation"
    assert retried["meeting_id"] == requested["meeting_id"]


async def test_dograh_bridge_cannot_access_another_workspace(workspace, monkeypatch):
    first = await workspace()
    second = await workspace()
    secret = "tenant-boundary-test-secret-" + "q" * 32
    monkeypatch.setattr(dograh_bridge, "settings", lambda: SimpleNamespace(dograh_bridge_secret=SecretStr(secret)))
    first_token = dograh_bridge.issue_token(str(first.ws), int(datetime.now(UTC).timestamp()) + 3600)
    second_token = dograh_bridge.issue_token(str(second.ws), int(datetime.now(UTC).timestamp()) + 3600)
    a = await first.post("/v1/integrations/dograh/buyer-enquiries", {
        "name": "Workspace A Buyer", "phone": "+919833000091", "city": "Kolkata"
    }, headers={"authorization": "Bearer " + first_token})
    b = await second.post("/v1/integrations/dograh/buyer-enquiries", {
        "name": "Workspace B Buyer", "phone": "+919833000092", "city": "Kolkata"
    }, headers={"authorization": "Bearer " + second_token})
    assert a["lead_id"] != b["lead_id"]
    await first.post("/v1/integrations/dograh/properties/search", {
        "lead_id": b["lead_id"]
    }, status=404, headers={"authorization": "Bearer " + first_token})

@pytest.mark.parametrize("token", ["x.y!", "....", "a.b.c", "A" * 513 + ".sig"])
def test_dograh_bridge_rejects_malformed_tokens(monkeypatch, token):
    monkeypatch.setattr(
        dograh_bridge,
        "settings",
        lambda: SimpleNamespace(
            dograh_bridge_secret=SecretStr("malformed-token-test-" + "m" * 32)
        ),
    )
    with pytest.raises(Problem) as error:
        dograh_bridge._workspace("Bearer " + token)
    assert error.value.status == 401

async def test_dograh_bridge_requires_timezone_for_visit_requests(workspace, monkeypatch):
    o = await workspace()
    secret = "visit-timezone-test-secret-" + "t" * 32
    monkeypatch.setattr(
        dograh_bridge,
        "settings",
        lambda: SimpleNamespace(dograh_bridge_secret=SecretStr(secret)),
    )
    token = dograh_bridge.issue_token(
        str(o.ws), int(datetime.now(UTC).timestamp()) + 3600
    )
    headers = {"authorization": "Bearer " + token}
    with pytest.raises(Problem) as error:
        await dograh_bridge.request_site_visit(
            dograh_bridge.VisitRequestIn(
                lead_id="12345678-1234-5678-1234-567812345678",
                property_code="A1",
                starts_at=datetime(2030, 1, 1, 10, 0),
            ),
            authorization=headers["authorization"],
        )
    assert error.value.status == 422
