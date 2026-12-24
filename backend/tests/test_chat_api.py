import pytest
from starlette.websockets import WebSocketDisconnect

from app.agent import graph
from app.auth import get_current_user
from app.channels.simulator import make_payload
from app.config import get_settings
from app.main import app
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


def pharmacy_token(client, phone=STAR):
    return client.post("/api/pharmacy/login", json={"phone": phone}).json()["access_token"]


def staff_token(client):
    r = client.post("/api/auth/login", json={"email": "admin@demo.com", "password": "Admin@12345"})
    return r.json()["access_token"]


def test_pharmacy_app_chat_hides_agent_internals(client):
    token = pharmacy_token(client)
    auth = {"Authorization": f"Bearer {token}"}
    with client.websocket_connect(f"/ws/pharmacy?token={token}") as ws:
        r = client.post("/api/pharmacy/send", json={"text": "need 10 dolo 650 and 5 azee 500"}, headers=auth)
        assert r.json()["accepted"] == 1
        reply = ws.receive_json()
    assert "Your quote" in reply["text"]
    assert not {"trace", "intent", "latency_ms"} & reply.keys()  # pharmacies never see internals

    messages = client.get("/api/pharmacy/messages", headers=auth).json()["messages"]
    assert [m["direction"] for m in messages] == ["IN", "OUT"]
    assert all("trace" not in m for m in messages)


def test_staff_watch_sees_message_and_trace_live(client):
    with client.websocket_connect(f"/ws/admin/chat/{STAR}?token={staff_token(client)}") as ws:
        send(client, "need 10 dolo 650 and 5 azee 500", "m1")
        incoming, reply = ws.receive_json(), ws.receive_json()
    assert incoming["direction"] == "IN" and incoming["text"].startswith("need 10 dolo")
    assert reply["intent"] == "NEW_ORDER"
    assert [s["node"] for s in reply["trace"]["steps"]][:2] == ["load_context", "understand"]

    history = client.get(f"/api/admin/conversations/{STAR}/messages").json()
    assert history["state"] == "AWAITING_CONFIRMATION"


def test_tokens_cannot_cross_sides(client):
    app.dependency_overrides.pop(get_current_user)  # use real staff auth for this test
    pharmacy = {"Authorization": f"Bearer {pharmacy_token(client)}"}
    staff = {"Authorization": f"Bearer {staff_token(client)}"}
    assert client.get("/api/admin/orders", headers=pharmacy).status_code == 401
    assert client.get(f"/api/admin/conversations/{STAR}/messages", headers=pharmacy).status_code == 401
    assert client.get("/api/pharmacy/messages", headers=staff).status_code == 401
    assert client.get("/api/admin/orders", headers=staff).status_code == 200


def test_sockets_need_the_right_token(client):
    for url in ("/ws/pharmacy?token=bad", f"/ws/admin/chat/{STAR}?token={pharmacy_token(client)}"):
        with pytest.raises(WebSocketDisconnect), client.websocket_connect(url) as ws:
            ws.receive_json()


def test_unregistered_phone_cannot_log_in(client):
    r = client.post("/api/pharmacy/login", json={"phone": "919000000001"})
    assert r.status_code == 401
    assert send(client, "hi", "u1", phone="919000000001").json()["unknown"] == 1


def test_duplicate_message_is_ignored(client):
    send(client, "hi", "dup-1")
    assert send(client, "hi", "dup-1").json()["duplicates"] == 1
    assert len(client.get(f"/api/admin/conversations/{STAR}/messages").json()["messages"]) == 2


def test_bad_secret_is_rejected(client):
    r = send(client, "hi", "x1", headers={"X-Simulator-Secret": "wrong"})
    assert r.status_code == 401 and r.json()["error"]["code"] == "UNAUTHORIZED"


def test_staff_pharmacy_list_and_demo_accounts(client):
    rows = client.get("/api/admin/conversations/pharmacies").json()
    assert len(rows) == 40 and {"name", "phone", "tier"} <= rows[0].keys()
    assert len(client.get("/api/pharmacy/demo-accounts").json()) == 5
