import pytest

from app.agent import graph
from app.channels.simulator import make_payload
from app.config import get_settings
from tests.test_agent import fake_llm

STAR = "919999999999"
HEADERS = {"X-Simulator-Secret": get_settings().simulator_webhook_secret.get_secret_value()}


@pytest.fixture(autouse=True)
def fake_agent_llm(monkeypatch):
    real = graph.run_agent
    monkeypatch.setattr("app.api.chat.run_agent",
                        lambda db, pid, text: real(db, pid, text, understander=fake_llm))


def send(client, text, mid, phone=STAR, headers=HEADERS):
    return client.post("/api/channels/simulator/webhook", json=make_payload(phone, text, mid, 1765370000),
                       headers=headers)


def test_message_in_reply_out_over_websocket(client):
    with client.websocket_connect(f"/ws/chat/{STAR}") as ws:
        r = send(client, "need 10 dolo 650 and 5 azee 500", "m1")
        assert r.json() == {"status": "ok", "accepted": 1, "duplicates": 0, "unknown": 0, "limited": 0}
        reply = ws.receive_json()
    assert "Your quote" in reply["text"] and reply["intent"] == "NEW_ORDER"
    assert [s["node"] for s in reply["trace"]["steps"]][:2] == ["load_context", "understand"]

    history = client.get(f"/api/simulator/conversations/{STAR}/messages").json()
    assert history["state"] == "AWAITING_CONFIRMATION"
    assert [m["direction"] for m in history["messages"]] == ["IN", "OUT"]


def test_duplicate_message_is_ignored(client):
    send(client, "hi", "dup-1")
    assert send(client, "hi", "dup-1").json()["duplicates"] == 1
    assert len(client.get(f"/api/simulator/conversations/{STAR}/messages").json()["messages"]) == 2


def test_unknown_phone_gets_not_registered(client):
    with client.websocket_connect("/ws/chat/919000000001") as ws:
        assert send(client, "hi", "u1", phone="919000000001").json()["unknown"] == 1
        assert "isn't registered" in ws.receive_json()["text"]


def test_bad_secret_is_rejected(client):
    r = send(client, "hi", "x1", headers={"X-Simulator-Secret": "wrong"})
    assert r.status_code == 401 and r.json()["error"]["code"] == "UNAUTHORIZED"


def test_simulator_pharmacy_list(client):
    rows = client.get("/api/simulator/pharmacies").json()
    assert len(rows) == 40 and {"name", "phone", "tier"} <= rows[0].keys()
