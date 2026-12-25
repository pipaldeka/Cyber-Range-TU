"""HTTP tests use temporary SQLite files and no real LLM or credentials."""
import json
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from lab import create_app

LOGIN = {"password": "test-fixture-only"}


@pytest.fixture
def lab(tmp_path, monkeypatch):
    monkeypatch.setenv("LAB_PASSWORD", LOGIN["password"])
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str(tmp_path / "lab.db"))
    monkeypatch.delenv("LAB_OLLAMA_MODEL", raising=False)
    with TestClient(create_app()) as client:
        assert client.post("/api/login", json=LOGIN).status_code == 200
        yield client


def state(client):
    return client.get("/api/state").json()


def step(client, action):
    result = client.post("/api/action", json={"revision": state(client)["revision"], "action": action})
    assert result.status_code == 200, result.text
    return result.json()


def reset(client, mode):
    return client.post("/api/reset", json={"mode": mode, "revision": state(client)["revision"]}).json()


def test_auth(lab):
    assert lab.get("/health").status_code == 200
    assert lab.post("/api/logout", json={}).is_success
    for path in ("state", "files/finance", "evidence"):
        assert lab.get("/api/" + path).status_code == 401
    assert lab.post("/api/login", json={"password": "bad"}).status_code == 401
    assert lab.post("/api/login", json=LOGIN, headers={"Origin": "https://other.test"}).status_code == 403
    assert lab.post("/api/login", data=LOGIN).status_code == 415


def test_recovery_and_archive(lab):
    initial = state(lab)
    assert lab.get("/api/files/finance").status_code == 503
    step(lab, "audit")
    step(lab, "restore")
    assert lab.get("/api/files/handbook").status_code == 403
    step(lab, "reinstate")
    assert lab.get("/api/files/handbook").status_code == 200
    assert lab.get("/api/files/finance").status_code == 403
    step(lab, "renew")
    assert "forecast_inr" in lab.get("/api/files/finance").text
    final = step(lab, "verify")
    assert final["complete"] and final["score"] == 100 and not final["actions"]
    fresh = reset(lab, "defend")
    assert fresh["score"] == 0 and fresh["attempt"] != initial["attempt"]
    assert lab.get("/api/files/finance").status_code == 503
    evidence = lab.get("/api/evidence", params={"attempt": initial["attempt"]}).json()
    assert evidence["complete"] and "archived" in evidence["events"][0]["message"]
    assert evidence["attempt"] == initial["attempt"] and LOGIN["password"] not in str(evidence)
    assert lab.get("/api/evidence?attempt=missing").status_code == 404


def test_alternate_path_and_restart(lab):
    step(lab, "restore")
    assert lab.get("/api/files/handbook").status_code == 200
    step(lab, "audit")
    with TestClient(create_app()) as reopened:
        assert reopened.post("/api/login", json=LOGIN).json() == state(lab)
        step(reopened, "renew")
        assert step(reopened, "verify")["complete"]


@pytest.mark.parametrize("baseline,repeat", [(False, False), (True, False), (True, True)])
def test_defender(lab, baseline, repeat):
    reset(lab, "challenge")
    assert lab.get("/api/files/finance").status_code == 200
    if baseline:
        step(lab, "baseline")
    step(lab, "request")
    if repeat:
        assert step(lab, "request")["score"] == 25
    assert lab.get("/api/files/handbook").status_code == (200 if baseline and not repeat else 403)
    assert lab.get("/api/files/finance").status_code == 403
    step(lab, "observe")
    step(lab, "approve")
    assert lab.get("/api/files/finance").status_code == 200
    assert step(lab, "verify")["score"] == 100


def test_replay_and_race(lab):
    revision = state(lab)["revision"]
    def post(action):
        return lab.post("/api/action", json={"revision": revision, "action": action}).status_code
    assert post("verify") == post("arbitrary") == 409
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(post, ["audit", "audit"])) == [200, 409]
    assert lab.post("/api/reset", json={"mode": "challenge", "revision": revision}).status_code == 409
    assert state(lab)["score"] == 25


@pytest.mark.parametrize("choice,held", [("review", True), ("invalid", False), ([], False)])
def test_ollama_policy(lab, choice, held, monkeypatch):
    monkeypatch.setenv("LAB_OLLAMA_MODEL", "fake")
    connection = MagicMock()
    response = connection.getresponse.return_value
    response.status = 200
    response.read.return_value = json.dumps({"response": json.dumps({"choice": choice})}).encode()
    monkeypatch.setattr("ai.llm_analyzer.http.client.HTTPConnection", lambda *a, **k: connection)
    result = step(lab, "restore")
    assert result["engine"] == ("Ollama · fake" if held else "Rules (model fallback)")
    assert (lab.get("/api/files/handbook").status_code == 403) is held
    assert LOGIN["password"] not in str(connection.request.call_args)


def test_live_download_changes_defender_response_only_in_current_attempt(lab):
    reset(lab, "challenge")
    assert lab.get("/api/files/handbook").status_code == 200
    result = step(lab, "request")
    assert result["employees"][0]["status"] == "Active"
    assert lab.get("/api/files/finance").status_code == 403
    reset(lab, "challenge")
    result = step(lab, "request")
    assert result["employees"][0]["status"] == "Suspended"
    assert lab.get("/api/files/handbook").status_code == 403
