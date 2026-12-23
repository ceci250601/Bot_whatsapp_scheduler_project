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
    match = next(item for item in listed.json() if item["phone"] == "393331234567")
    assert match["client_name"] == "Demo"
    assert match["profile_name"] == "Demo"


def test_services_and_slots_endpoints(client):
    services = client.get("/api/services").json()
    assert len(services) >= 3
    slots = client.get("/api/slots", params={"service_id": services[0]["id"], "day": "2026-12-24"})
    assert slots.status_code == 200
    assert isinstance(slots.json(), list)


def test_create_deactivate_and_reactivate_service(client):
    created = client.post(
        "/api/services",
        json={
            "name": "Massaggio craniale",
            "short_name": "Craniale",
            "duration_minutes": 30,
            "description": "Trattamento breve.",
            "active": True,
        },
    )
    assert created.status_code == 200
    service = created.json()
    deactivated = client.patch(
        f"/api/services/{service['id']}",
        json={**service, "active": False},
    )
    assert deactivated.status_code == 200
    assert deactivated.json()["active"] is False
    listed = client.get("/api/services").json()
    stored = next(item for item in listed if item["id"] == service["id"])
    assert stored["active"] is False
    reactivated = client.patch(
        f"/api/services/{service['id']}",
        json={**stored, "active": True},
    )
    assert reactivated.json()["active"] is True


def test_handover_toggle_endpoint(client):
    client.post("/api/demo/inbound", json={"phone": "393339998887", "interactive_id": "menu_handover"})
    paused = client.post("/api/conversations/393339998887/handover", json={"active": True})
    assert paused.status_code == 200
    assert paused.json()["handover_active"] is True
    resumed = client.post("/api/conversations/393339998887/handover", json={"active": False})
    assert resumed.json()["handover_active"] is False
