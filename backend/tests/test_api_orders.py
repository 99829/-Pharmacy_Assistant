import csv
import io

import pytest

STAR = "919999999999"


@pytest.fixture
def ids(client):
    """Look up ids through the API itself, like the dashboard would."""
    star = client.get("/api/admin/pharmacies", params={"q": STAR}).json()["items"][0]
    meds = {m["sku"]: m for m in client.get("/api/admin/medicines", params={"limit": 200}).json()["items"]}
    return {"star": star["id"], "pcm": meds["PCM650-15"]["id"], "azi": meds["AZI500-3"]["id"]}


def stock(client, medicine_id):
    return client.get(f"/api/admin/medicines/{medicine_id}").json()["stock"]


def place(client, ids, *items):
    body = {"pharmacy_id": ids["star"], "items": [{"medicine_id": ids[k], "quantity": q} for k, q in items]}
    r = client.post("/api/admin/orders", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_place_dispatch_deliver(client, ids):
    before = stock(client, ids["pcm"])
    order = place(client, ids, ("pcm", 10), ("azi", 2))
    assert order["status"] == "PLACED" and order["order_number"].startswith("ORD-2026-")
    assert order["pharmacy"]["name"] == "Star Pharmacy" and len(order["items"]) == 2
    assert stock(client, ids["pcm"]) == before - 10

    assert client.post(f"/api/admin/orders/{order['id']}/dispatch").json()["status"] == "DISPATCHED"
    delivered = client.post(f"/api/admin/orders/{order['id']}/deliver").json()
    assert delivered["status"] == "DELIVERED" and delivered["delivered_at"]

    detail = client.get(f"/api/admin/orders/{order['id']}").json()
    assert [e["action"] for e in detail["timeline"]] == [
        "ORDER_PLACED", "ORDER_STATUS_CHANGED", "ORDER_STATUS_CHANGED"]


def test_cancel_restores_stock(client, ids):
    before = stock(client, ids["pcm"])
    order = place(client, ids, ("pcm", 7))
    r = client.post(f"/api/admin/orders/{order['id']}/cancel", json={"reason": "duplicate order"})
    assert r.json()["status"] == "CANCELLED" and r.json()["cancel_reason"] == "duplicate order"
    assert stock(client, ids["pcm"]) == before


def test_illegal_transition_is_409(client, ids):
    order = place(client, ids, ("pcm", 1))
    r = client.post(f"/api/admin/orders/{order['id']}/deliver")  # skips dispatch
    assert r.status_code == 409 and r.json()["error"]["code"] == "INVALID_TRANSITION"


def test_not_enough_stock_is_409_and_saves_nothing(client, ids):
    have = stock(client, ids["azi"])
    r = client.post("/api/admin/orders", json={"pharmacy_id": ids["star"], "items": [
        {"medicine_id": ids["pcm"], "quantity": 1}, {"medicine_id": ids["azi"], "quantity": have + 1}]})
    assert r.status_code == 409 and r.json()["error"]["code"] == "INSUFFICIENT_STOCK"
    assert client.get("/api/admin/orders").json()["total"] == 0


def test_on_hold_then_approve(client, ids):
    client.patch(f"/api/admin/pharmacies/{ids['star']}", json={"credit_limit": "10"})
    order = place(client, ids, ("pcm", 1))
    assert order["status"] == "ON_HOLD" and order["hold_reason"].startswith("CREDIT_LIMIT")
    assert client.post(f"/api/admin/orders/{order['id']}/approve").json()["status"] == "PLACED"


def test_list_filters_and_pagination(client, ids):
    first = place(client, ids, ("pcm", 1))
    place(client, ids, ("pcm", 2))
    client.post(f"/api/admin/orders/{first['id']}/cancel", json={"reason": "test cancel"})

    page = client.get("/api/admin/orders", params={"limit": 1}).json()
    assert (page["total"], len(page["items"])) == (2, 1)
    cancelled = client.get("/api/admin/orders", params={"status": "CANCELLED"}).json()
    assert [o["id"] for o in cancelled["items"]] == [first["id"]]
    assert client.get("/api/admin/orders", params={"q": "star"}).json()["total"] == 2
    assert client.get("/api/admin/orders", params={"q": "nobody"}).json()["total"] == 0
    assert client.get("/api/admin/orders", params={"from": "2000-01-01", "to": "2000-01-02"}).json()["total"] == 0


def test_notes_and_csv_export(client, ids):
    order = place(client, ids, ("pcm", 3))
    assert client.patch(f"/api/admin/orders/{order['id']}/notes",
                        json={"notes": "call before delivery"}).json()["admin_notes"] == "call before delivery"

    r = client.get("/api/admin/orders/export.csv")
    assert r.headers["content-type"].startswith("text/csv")
    rows = list(csv.DictReader(io.StringIO(r.text)))
    assert len(rows) == 1 and rows[0]["order_number"] == order["order_number"]
    assert rows[0]["total"] == order["total_amount"]


def test_errors(client):
    assert client.get("/api/admin/orders/999999").status_code == 404
    assert client.post("/api/admin/orders/1/cancel", json={}).status_code == 422
    assert client.get("/api/admin/orders", params={"limit": 0}).status_code == 422
