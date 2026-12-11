STAR = "919999999999"
NEW = {"name": "Sunrise Chemists", "phone": "+91 98989 89898", "zone": "WEST", "tier": "SILVER"}


def star(client):
    return client.get("/api/admin/pharmacies", params={"q": STAR}).json()["items"][0]


def test_list_filters_and_pagination(client):
    page = client.get("/api/admin/pharmacies", params={"limit": 10, "offset": 10}).json()
    assert (page["total"], len(page["items"]), page["offset"]) == (40, 10, 10)
    gold = client.get("/api/admin/pharmacies", params={"tier": "GOLD"}).json()
    assert gold["total"] == 8 and {p["tier"] for p in gold["items"]} == {"GOLD"}


def test_detail_with_stats(client):
    s = star(client)
    pcm = client.get("/api/admin/medicines", params={"q": "PCM650-15"}).json()["items"][0]
    client.post("/api/admin/orders", json={"pharmacy_id": s["id"], "items": [{"medicine_id": pcm["id"], "quantity": 10}]})
    d = client.get(f"/api/admin/pharmacies/{s['id']}").json()
    assert d["order_count"] == 1 and d["lifetime_value"] == "304.50"
    assert d["top_medicines"][0]["name"] == "Paracetamol 650mg"
    assert d["category_mix"][0]["share_pct"] == "100.0"
    history = client.get(f"/api/admin/pharmacies/{s['id']}/orders").json()
    assert history["total"] == 1


def test_create_pharmacy(client):
    r = client.post("/api/admin/pharmacies", json=NEW)
    assert r.status_code == 201, r.text
    assert r.json()["phone"] == "919898989898" and r.json()["order_count"] == 0
    assert client.post("/api/admin/pharmacies", json=NEW).status_code == 409  # same phone
    assert client.post("/api/admin/pharmacies", json={**NEW, "phone": "12345678901"}).status_code == 422


def test_patch_and_payment(client):
    s = star(client)
    r = client.patch(f"/api/admin/pharmacies/{s['id']}", json={"tier": "GOLD", "credit_limit": "80000"})
    assert (r.json()["tier"], r.json()["credit_limit"]) == ("GOLD", "80000.00")

    pcm = client.get("/api/admin/medicines", params={"q": "PCM650-15"}).json()["items"][0]
    client.post("/api/admin/orders", json={"pharmacy_id": s["id"], "items": [{"medicine_id": pcm["id"], "quantity": 10}]})
    owed = client.get(f"/api/admin/pharmacies/{s['id']}").json()["outstanding_balance"]
    r = client.post(f"/api/admin/pharmacies/{s['id']}/payments", json={"amount": owed, "note": "cash"})
    assert r.json()["outstanding_balance"] == "0.00"
    r = client.post(f"/api/admin/pharmacies/{s['id']}/payments", json={"amount": "1.00"})
    assert r.status_code == 422  # nothing owed any more


def test_missing_pharmacy(client):
    assert client.get("/api/admin/pharmacies/999999").status_code == 404
    assert client.get("/api/admin/pharmacies/999999/orders").status_code == 404
