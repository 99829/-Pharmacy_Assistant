import pytest

NEW = {
    "sku": "TESTA100-10", "name": "Testamol 100mg", "generic_name": "Testamol",
    "strength": "10mg", "form": "TABLET", "pack_size": "10 tablets/strip",
    "category": "ALLERGY", "unit_price": "12.50", "mrp": "18.00", "aliases": ["Testa", "tmol 100"],
}


def find(client, sku):
    items = client.get("/api/admin/medicines", params={"q": sku}).json()["items"]
    return next(m for m in items if m["sku"] == sku)


def test_list_has_status_and_filters(client):
    page = client.get("/api/admin/medicines", params={"limit": 200}).json()
    assert page["total"] == 62
    assert all(m["status"] in {"OK", "LOW", "OUT", "EXPIRING", "EXPIRED"} for m in page["items"])
    out = client.get("/api/admin/medicines", params={"status": "OUT"}).json()
    assert out["total"] >= 1 and all(m["stock"] == 0 for m in out["items"])
    abx = client.get("/api/admin/medicines", params={"category": "ANTIBIOTIC"}).json()["items"]
    assert abx and {m["category"] for m in abx} == {"ANTIBIOTIC"}


def test_alerts(client):
    alerts = client.get("/api/admin/stock/alerts").json()
    assert {"OUT", "LOW"} <= {a["status"] for a in alerts}


def test_detail(client):
    pcm = find(client, "PCM650-15")
    d = client.get(f"/api/admin/medicines/{pcm['id']}").json()
    assert "dolo 650" in d["aliases"]
    assert d["ingredients"] == [{"name": "paracetamol", "strength": "650mg"}]
    assert d["movements"][-1]["change"] == d["stock"]  # opening stock entry from the seed


def test_restock_and_adjust(client):
    pcm = find(client, "PCM650-15")
    r = client.post(f"/api/admin/medicines/{pcm['id']}/restock",
                    json={"packs": 100, "expiry_date": "2028-01-31", "note": "inv 9"})
    assert r.json()["stock"] == pcm["stock"] + 100 and r.json()["expiry_date"] == "2028-01-31"
    r = client.post(f"/api/admin/medicines/{pcm['id']}/adjust", json={"change": -4, "note": "damaged"})
    assert r.json()["stock"] == pcm["stock"] + 96
    moves = client.get(f"/api/admin/medicines/{pcm['id']}").json()["movements"]
    assert [m["change"] for m in moves[:2]] == [-4, 100]


def test_adjust_below_zero_is_409(client):
    pcm = find(client, "PCM650-15")
    r = client.post(f"/api/admin/medicines/{pcm['id']}/adjust",
                    json={"change": -(pcm["stock"] + 1), "note": "too much"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "INSUFFICIENT_STOCK"


def test_create_medicine(client):
    r = client.post("/api/admin/medicines", json=NEW)
    assert r.status_code == 201, r.text
    created = r.json()
    assert created["stock"] == 0 and created["status"] == "OUT"
    d = client.get(f"/api/admin/medicines/{created['id']}").json()
    assert set(d["aliases"]) == {"testa", "tmol 100", "testamol 100mg"}
    assert client.post("/api/admin/medicines", json=NEW).status_code == 409  # duplicate sku


@pytest.mark.parametrize(
    "change",
    [{"unit_price": "20.00"}, {"mrp": "1.00"}, {"gst_rate": "40"}, {"sku": "bad sku"}],
)
def test_create_rejects_bad_medicine(client, change):
    assert client.post("/api/admin/medicines", json={**NEW, **change}).status_code == 422


def test_patch_medicine(client):
    pcm = find(client, "PCM650-15")
    r = client.patch(f"/api/admin/medicines/{pcm['id']}",
                     json={"unit_price": "30.00", "reorder_level": 50, "add_aliases": ["dolo"]})
    assert r.status_code == 200, r.text
    assert (r.json()["unit_price"], r.json()["reorder_level"]) == ("30.00", 50)
    assert "dolo" in client.get(f"/api/admin/medicines/{pcm['id']}").json()["aliases"]
    # price above MRP, editing stock directly, alias owned by another medicine
    assert client.patch(f"/api/admin/medicines/{pcm['id']}", json={"unit_price": "9999"}).status_code == 422
    assert client.patch(f"/api/admin/medicines/{pcm['id']}", json={"stock": 5}).status_code == 422
    assert client.patch(f"/api/admin/medicines/{pcm['id']}", json={"add_aliases": ["calpol 500"]}).status_code == 409
