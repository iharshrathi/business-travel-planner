"""The whole product through HTTP: sign up, plan, chat, approve, inspect."""
from tests.conftest import future, trip_payload


def create(client, auth, **overrides):
    r = client.post("/api/trips", json=trip_payload(**overrides), headers=auth)
    assert r.status_code == 201, r.text
    return r.json()


def test_register_login_and_profile(client):
    r = client.post("/api/auth/register", json={"email": "Sam@Example.com", "name": "Sam", "password": "password123", "company": "Acme"})
    assert r.status_code == 201 and r.json()["user"]["email"] == "sam@example.com"
    login = client.post("/api/auth/login", json={"email": "sam@example.com", "password": "password123"})
    assert login.status_code == 200
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {login.json()['access_token']}"})
    assert me.json()["name"] == "Sam" and "password" not in me.text


def test_create_trip_returns_a_complete_plan(client, auth):
    trip = create(client, auth)
    plan = trip["plan"]
    assert trip["status"] == "planned" and trip["current_version"] == 1
    assert {"research", "options", "budget", "itinerary", "validation"} <= set(plan)
    assert len(plan["itinerary"]["days"]) == 4
    assert plan["validation"]["expenses"]["total"] > 0
    assert any(i["code"] == "SAMPLE_DATA" for i in plan["validation"]["issues"])  # sample prices are never passed off as live
    assert "Agents run" in trip["message"]


def test_trip_list_and_detail(client, auth):
    trip = create(client, auth)
    listing = client.get("/api/trips", headers=auth).json()
    assert [t["id"] for t in listing] == [trip["id"]] and listing[0]["destinations"] == ["London"]
    assert client.get(f"/api/trips/{trip['id']}", headers=auth).json()["plan"]["budget"]
    assert client.get("/api/trips/9999", headers=auth).status_code == 404


def test_users_cannot_see_each_others_trips(client, auth):
    trip = create(client, auth)
    other = client.post("/api/auth/register", json={"email": "other@example.com", "name": "O", "password": "password123"}).json()
    headers = {"Authorization": f"Bearer {other['access_token']}"}
    for method, path in [("get", f"/api/trips/{trip['id']}"), ("get", f"/api/trips/{trip['id']}/runs"),
                         ("get", f"/api/trips/{trip['id']}/approvals"), ("get", f"/api/trips/{trip['id']}/messages")]:
        assert getattr(client, method)(path, headers=headers).status_code == 404
    assert client.post(f"/api/trips/{trip['id']}/chat", json={"message": "add Paris"}, headers=headers).status_code == 404
    assert client.get("/api/trips", headers=headers).json() == []


def test_chat_replans_and_returns_the_new_trip(client, auth):
    trip = create(client, auth)
    r = client.post(f"/api/trips/{trip['id']}/chat", json={"message": "Reduce the budget by 10%"}, headers=auth).json()
    assert r["replanned"] and r["agents_rerun"] == ["budget", "itinerary", "validation"]
    assert r["trip"]["current_version"] == 2 and r["trip"]["requirements"]["budget_total"] == 8100
    history = client.get(f"/api/trips/{trip['id']}/messages", headers=auth).json()
    assert [m["role"] for m in history] == ["user", "assistant"]
    versions = client.get(f"/api/trips/{trip['id']}/versions", headers=auth).json()
    assert [v["version"] for v in versions] == [2, 1] and versions[0]["created_by"] == "assistant"
    old = client.get(f"/api/trips/{trip['id']}/versions/1", headers=auth).json()
    assert old["plan"]["budget"]["budget_total"] == 9000  # earlier versions stay readable
    assert client.get(f"/api/trips/{trip['id']}/versions/99", headers=auth).status_code == 404
    changes = client.get(f"/api/trips/{trip['id']}/changes", headers=auth).json()
    assert changes[0]["request"] == "Reduce the budget by 10%" and changes[0]["approved_by_user"]


def test_edit_form_replans_only_what_changed(client, auth):
    trip = create(client, auth)
    new = {**trip["requirements"], "budget_total": 7000}
    r = client.put(f"/api/trips/{trip['id']}", json=new, headers=auth)
    assert r.status_code == 200 and r.json()["current_version"] == 2 and r.json()["requirements"]["budget_total"] == 7000
    agents = [x["agent"] for x in client.get(f"/api/trips/{trip['id']}/runs", headers=auth).json()]
    assert agents.count("research") == 1 and agents.count("budget") == 2
    renamed = client.put(f"/api/trips/{trip['id']}", json={**new, "title": "Renamed"}, headers=auth).json()
    assert renamed["current_version"] == 2 and renamed["title"] == "Renamed" and "No replanning" in renamed["message"]
    bad = client.put(f"/api/trips/{trip['id']}", json={**new, "travellers": 0}, headers=auth)
    assert bad.status_code == 422


def test_preferences_are_remembered_for_the_next_trip(client, auth):
    assert client.get("/api/preferences", headers=auth).json()["defaults"]["pace"] == "balanced"
    create(client, auth, preferences={"hotel_min_stars": 4, "cabin": "economy", "pace": "relaxed", "interests": ["food"]})
    saved = client.get("/api/preferences", headers=auth).json()["defaults"]
    assert saved["pace"] == "relaxed" and saved["interests"] == ["food"] and saved["hotel_min_stars"] == 4
    r = client.put("/api/preferences", json={"defaults": {**saved, "pace": "packed"}}, headers=auth)
    assert r.json()["defaults"]["pace"] == "packed"


def test_execution_logs_and_evaluation_endpoints(client, auth):
    trip = create(client, auth)
    runs = client.get(f"/api/trips/{trip['id']}/runs", headers=auth).json()
    assert [r["agent"] for r in runs] == ["research", "comparison", "budget", "itinerary", "validation"]
    assert all(r["status"] == "ok" and r["output_valid"] for r in runs)
    assert runs[0]["tool_calls"][0]["tool"] == "geocode"
    metrics = client.get(f"/api/trips/{trip['id']}/evaluation", headers=auth).json()
    assert metrics["task_completion_rate"] == 1.0 and metrics["tool_call_success_rate"] == 1.0
    assert metrics["response_validity_rate"] == 1.0 and metrics["planning_accuracy"] == 1.0
    assert len(metrics["by_agent"]) == 5 and client.get("/api/evaluation", headers=auth).json()["agent_runs"] == 5


def test_system_status_says_what_is_sample_data(client):
    status = client.get("/api/system/status").json()
    assert status["sources"]["flights"] == "sample" and status["sources"]["hotels"] == "sample"
    assert status["llm"] == "offline-rules" and "not live" in status["sources"]["knowledge_base"]
    assert client.get("/api/health").json() == {"status": "ok"}


# ---- approvals: nothing external happens without the user's explicit yes --------------
def request_booking(client, auth, trip_id):
    r = client.post(f"/api/trips/{trip_id}/chat", json={"message": "please book this trip"}, headers=auth).json()
    assert r["approval_id"] and "Nothing is booked" in r["reply"]
    return r["approval_id"]


def test_booking_request_waits_for_approval_and_never_books_on_its_own(client, auth):
    trip = create(client, auth)
    approval_id = request_booking(client, auth, trip["id"])
    approvals = client.get(f"/api/trips/{trip['id']}/approvals", headers=auth).json()
    assert approvals[0]["status"] == "pending" and approvals[0]["outcome"] == {}
    assert approvals[0]["payload"]["sample_data"] is True and approvals[0]["payload"]["cost_centre"] == "CC-1042"
    assert request_booking(client, auth, trip["id"]) == approval_id  # asking twice does not create duplicates
    assert len(client.get(f"/api/trips/{trip['id']}/approvals", headers=auth).json()) == 1


def test_approving_sample_data_requires_acknowledgement_and_still_books_nothing(client, auth):
    trip = create(client, auth)
    approval_id = request_booking(client, auth, trip["id"])
    refused = client.post(f"/api/approvals/{approval_id}/decision", json={"approve": True}, headers=auth)
    assert refused.status_code == 422 and "SAMPLE" in refused.json()["detail"]
    ok = client.post(f"/api/approvals/{approval_id}/decision",
                     json={"approve": True, "acknowledge_sample_data": True, "note": "ok"}, headers=auth).json()
    assert ok["status"] == "approved" and ok["decided_at"]
    assert ok["outcome"]["booking_reference"] is None and ok["outcome"]["payment_taken"] is False
    again = client.post(f"/api/approvals/{approval_id}/decision", json={"approve": False}, headers=auth)
    assert again.status_code == 409


def test_rejecting_a_request_calls_no_external_tool(client, auth):
    trip = create(client, auth)
    approval_id = request_booking(client, auth, trip["id"])
    r = client.post(f"/api/approvals/{approval_id}/decision", json={"approve": False, "note": "too expensive"}, headers=auth).json()
    assert r["status"] == "rejected" and r["outcome"] == {} and r["decision_note"] == "too expensive"


def test_approval_goes_stale_when_the_plan_changes(client, auth):
    trip = create(client, auth)
    approval_id = request_booking(client, auth, trip["id"])
    client.post(f"/api/trips/{trip['id']}/chat", json={"message": "reduce the budget by 10%"}, headers=auth)
    r = client.post(f"/api/approvals/{approval_id}/decision", json={"approve": True, "acknowledge_sample_data": True}, headers=auth)
    assert r.status_code == 409 and "plan changed" in r.json()["detail"]
    fresh = client.post(f"/api/trips/{trip['id']}/approvals", headers=auth)
    assert fresh.status_code == 201 and fresh.json()["payload"]["version"] == 2


def test_only_the_owner_can_decide(client, auth):
    trip = create(client, auth)
    approval_id = request_booking(client, auth, trip["id"])
    other = client.post("/api/auth/register", json={"email": "x@example.com", "name": "X", "password": "password123"}).json()
    r = client.post(f"/api/approvals/{approval_id}/decision", json={"approve": True, "acknowledge_sample_data": True},
                    headers={"Authorization": f"Bearer {other['access_token']}"})
    assert r.status_code == 404


def test_cannot_request_booking_for_a_trip_without_a_plan(client, auth):
    trip = create(client, auth, destinations=["Atlantis"], meetings=[])
    assert trip["status"] == "failed"
    assert client.post(f"/api/trips/{trip['id']}/approvals", headers=auth).status_code == 409


def test_manager_signoff_is_flagged_on_expensive_trips(client, auth):
    trip = create(client, auth, budget_total=30000, travellers=4)
    approval_id = request_booking(client, auth, trip["id"])
    approval = client.get(f"/api/trips/{trip['id']}/approvals", headers=auth).json()[0]
    assert approval["id"] == approval_id and approval["payload"]["needs_manager_signoff"] is True


def test_delete_trip_removes_it_and_its_history(client, auth):
    trip = create(client, auth)
    client.post(f"/api/trips/{trip['id']}/chat", json={"message": "book it"}, headers=auth)
    assert client.delete(f"/api/trips/{trip['id']}", headers=auth).status_code == 204
    assert client.get(f"/api/trips/{trip['id']}", headers=auth).status_code == 404
    assert client.get("/api/trips", headers=auth).json() == []
