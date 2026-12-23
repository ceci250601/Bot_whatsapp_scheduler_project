def test_demo_inbound_and_history(client):
    response = client.post("/api/demo/inbound", json={"phone": "3331234567", "text": "ciao", "profile_name": "Demo"})
    assert response.status_code == 200
    history = response.json()
    assert any(item["direction"] == "inbound" for item in history)
    assert any(item["direction"] == "outbound" for item in history)

    listed = client.get("/api/conversations")
    assert listed.status_code == 200
    phones = [item["phone"] for item in listed.json()]
    assert "393331234567" in phones


def test_services_and_slots_endpoints(client):
    services = client.get("/api/services").json()
    assert len(services) >= 3
    slots = client.get("/api/slots", params={"service_id": services[0]["id"], "day": "2026-12-24"})
    assert slots.status_code == 200
    assert isinstance(slots.json(), list)


def test_handover_toggle_endpoint(client):
    client.post("/api/demo/inbound", json={"phone": "393339998887", "interactive_id": "menu_handover"})
    paused = client.post("/api/conversations/393339998887/handover", json={"active": True})
    assert paused.status_code == 200
    assert paused.json()["handover_active"] is True
    resumed = client.post("/api/conversations/393339998887/handover", json={"active": False})
    assert resumed.json()["handover_active"] is False
