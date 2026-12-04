import json

import pytest
from fastapi.testclient import TestClient

from app.api.main import create_app
from app.api.service import FoodService
from app.data.importers import menu_ocr
from app.data.importers.menu_ocr import group_rows, menu_text_from_lines, parse_menu_lines
from tests.agent_helpers import EXAMPLE, EXAMPLE_NEEDS, EXAMPLE_PLAN, good_synth, make_agent


@pytest.fixture
def client(tmp_path):
    agent = make_agent(tmp_path, {"NeedsSpec": EXAMPLE_NEEDS, "Plan": EXAMPLE_PLAN, "PlaceNotes": good_synth},
                       threaded=True)
    with TestClient(create_app(FoodService(agent))) as c:
        yield c


def test_health_and_campuses(client):
    h = client.get("/api/health").json()
    assert h["places"] == 40 and h["synthetic_places"] == 40 and h["documents"] > 0
    assert h["status"] in ("ok", "degraded")
    camp = client.get("/api/campuses").json()
    assert any(c["id"] == "christ_central" for c in camp)


def test_ask_returns_cited_answer_without_violations(client):
    r = client.post("/api/ask", json={"message": EXAMPLE, "user_id": "api_user"})
    assert r.status_code == 200
    body = r.json()
    ans = body["answer"]
    assert ans["needs"]["diet"] == "jain"
    places = [p for res in ans["results"] for p in res["places"]]
    assert places and all("jain_available" in p["diet_tags"] for p in places)
    assert all(p["lat"] is not None for p in places)  # the map needs coordinates
    assert body["trace"] and body["trace"][-1]["node"] == "done"
    assert "[R" in ans["markdown"]


def test_ask_stream_sends_events_then_answer(client):
    with client.stream("POST", "/api/ask/stream", json={"message": EXAMPLE}) as r:
        lines = [json.loads(x) for x in r.iter_lines() if x]
    kinds = [x["type"] for x in lines]
    assert kinds[-1] == "answer" and kinds.count("event") >= 5
    assert lines[0]["event"]["node"] == "parse_needs"


def test_request_validation(client):
    assert client.post("/api/ask", json={"message": "x"}).status_code == 422
    assert client.post("/api/ask", json={"message": "dinner", "user_id": "../etc"}).status_code == 422
    assert client.get("/api/profile/bad%20id").status_code == 422


def test_place_search_enforces_hard_constraints(client):
    r = client.post("/api/places/search", json={"diet": "jain", "budget_per_meal": 100, "open_at": "21:30"})
    res = r.json()
    assert res["places"] and all("jain_available" in p["diet_tags"] for p in res["places"])
    assert all(p["effective_price"] <= 100 for p in res["places"])
    assert client.post("/api/places/search", json={"diet": "keto"}).status_code == 422


def test_place_detail_and_404(client):
    pid = client.post("/api/places/search", json={}).json()["places"][0]["id"]
    d = client.get(f"/api/places/{pid}").json()
    assert d["place"]["id"] == pid and d["hours"] and d["documents"][0]["cite_id"]
    assert client.get("/api/places/999999").status_code == 404


def test_profile_roundtrip(client):
    client.post("/api/ask", json={"message": EXAMPLE, "user_id": "asha"})
    assert client.get("/api/profile/asha").json()["diet"] == "jain"
    assert client.delete("/api/profile/asha").status_code == 204
    assert client.get("/api/profile/asha").json()["diet"] is None


def test_menu_submission_is_stored_indexed_and_needs_explicit_diet(client):
    pid = client.post("/api/places/search", json={}).json()["places"][0]["id"]
    bad = client.post(f"/api/places/{pid}/menu", json={"text": "Menu: zorbaroti 40", "items": [{"name": "x", "price": 40}]})
    assert bad.status_code == 422  # no diet -> rejected
    r = client.post(f"/api/places/{pid}/menu", json={
        "text": "Menu (OCR): zorbaroti special Rs 40",
        "items": [{"name": "Zorbaroti special", "price": 40, "diet": "veg"}]})
    assert r.status_code == 201
    saved = r.json()
    assert saved["cite_id"].startswith("M") and saved["items_added"] == 1 and saved["chunks_indexed"] >= 1
    hits = client.app.state.service.agent.retriever.search("zorbaroti", place_ids=[pid], k=3)
    assert hits and hits[0].payload["cite_id"] == saved["cite_id"]
    detail = client.get(f"/api/places/{pid}").json()
    assert any(m["name"] == "Zorbaroti special" for m in detail["menu"])
    assert client.post("/api/places/999999/menu", json={"text": "Menu: idli 30"}).status_code == 404


def test_ocr_endpoint_without_easyocr(client, monkeypatch):
    monkeypatch.setattr("app.api.main.ocr_available", lambda: False)
    r = client.post("/api/ocr/menu", files={"file": ("m.png", b"\x89PNG", "image/png")})
    assert r.status_code == 503 and "requirements-ocr.txt" in r.json()["detail"]


def test_ocr_endpoint_validates_upload(client, monkeypatch):
    monkeypatch.setattr("app.api.main.ocr_available", lambda: True)
    assert client.post("/api/ocr/menu", files={"file": ("m.txt", b"hello", "text/plain")}).status_code == 415
    big = b"0" * (menu_ocr.MAX_IMAGE_BYTES + 1)
    assert client.post("/api/ocr/menu", files={"file": ("m.png", big, "image/png")}).status_code == 413


def test_parse_menu_lines():
    items = parse_menu_lines(["SRI LAKSHMI MESS", "Jain Thali ...... Rs 90/-", "Masala Dosa - 60",
                              "Chicken Biryani ₹150", "Ph: 9876543210", "Tea 15", "Meals 2", "Open 7am-10pm"])
    got = {(i.name, i.price, i.diet_hint) for i in items}
    assert got == {("Jain Thali", 90, "jain"), ("Masala Dosa", 60, "veg"),
                   ("Chicken Biryani", 150, "non_veg"), ("Tea", 15, None)}


def test_group_rows_joins_boxes_on_one_line():
    boxes = [([[0, 0], [50, 0], [50, 10], [0, 10]], "Idli", 0.9),
             ([[200, 1], [230, 1], [230, 11], [200, 11]], "30", 0.95),
             ([[0, 30], [60, 30], [60, 40], [0, 40]], "Vada", 0.9),
             ([[200, 31], [230, 31], [230, 41], [200, 41]], "25", 0.2)]  # low confidence dropped
    assert group_rows(boxes) == ["Idli 30", "Vada"]
    assert menu_text_from_lines(["Idli 30", "Vada"]).endswith("Idli 30; Vada.")


def test_web_app_is_served_and_always_revalidated(client):
    r = client.get("/")
    assert r.status_code == 200 and "Oota Aytha?" in r.text
    assert r.headers["cache-control"] == "no-cache"
    js = client.get("/js/api.js")
    assert js.status_code == 200 and "askStream" in js.text and js.headers["cache-control"] == "no-cache"
    assert "cache-control" not in client.get("/api/campuses").headers


def test_answer_has_structured_comparison_line(client):
    ans = client.post("/api/ask", json={"message": EXAMPLE}).json()["answer"]
    food = ans["results"][0]
    assert len(food["places"]) >= 2 and food["comparison"].startswith("nearest is ")
    assert food["comparison"] in ans["markdown"]
