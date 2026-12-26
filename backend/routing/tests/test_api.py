"""API tests: request validation, error mapping, and a full offline plan using demo fixtures."""

from datetime import UTC, datetime, timedelta

import pytest
from rest_framework.test import APIClient

from routing import views

VALID = {
    "origin": "Dallas, TX",
    "destination": "Denver, CO",
    # Inside the 48-hour forecast window.
    "departure": (datetime.now(UTC) + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
    "load_lb": 35000,
}


@pytest.fixture
def client():
    return APIClient()


def test_health(client):
    resp = client.get("/api/health/")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}
    assert client.get("/health").status_code == 200


@pytest.mark.parametrize("missing", ["origin", "destination", "departure", "load_lb"])
def test_plan_requires_fields(client, missing):
    body = {k: v for k, v in VALID.items() if k != missing}
    resp = client.post("/api/plan/", body, format="json")
    assert resp.status_code == 400
    assert missing in resp.json()["detail"]


def test_plan_rejects_non_object_body(client):
    resp = client.post("/api/plan/", [1, 2, 3], format="json")
    assert resp.status_code == 400


@pytest.mark.parametrize("load", ["heavy", "nan", "inf", -5])
def test_plan_rejects_bad_load(client, load):
    resp = client.post("/api/plan/", {**VALID, "load_lb": load}, format="json")
    assert resp.status_code == 400


def test_plan_rejects_bad_interval(client):
    resp = client.post("/api/plan/", {**VALID, "sample_interval_miles": 7}, format="json")
    assert resp.status_code == 400
    assert "sample_interval_miles" in resp.json()["detail"]


def test_plan_rejects_bad_departure(client, monkeypatch):
    monkeypatch.setenv("USE_DEMO_FIXTURES", "true")
    resp = client.post("/api/plan/", {**VALID, "departure": "next tuesday"}, format="json")
    assert resp.status_code == 400


def test_plan_upstream_failure_does_not_leak_details(client, monkeypatch):
    def boom(**_kwargs):
        raise RuntimeError("secret-host.internal refused connection")

    monkeypatch.setattr(views, "plan_trip", boom)
    resp = client.post("/api/plan/", VALID, format="json")
    assert resp.status_code == 502
    assert "secret-host" not in resp.json()["detail"]


def test_geocode_requires_query(client):
    assert client.get("/api/geocode/").status_code == 400


def test_geocode_unknown_place_is_404(client, monkeypatch):
    monkeypatch.setenv("USE_DEMO_FIXTURES", "true")
    assert client.get("/api/geocode/", {"q": "Atlantis"}).status_code == 404


def test_geocode_demo_fixture(client, monkeypatch):
    monkeypatch.setenv("USE_DEMO_FIXTURES", "true")
    resp = client.get("/api/geocode/", {"q": "Denver"})
    assert resp.status_code == 200
    assert resp.json()["lat"] == pytest.approx(39.7392)


def test_full_plan_offline(client, monkeypatch):
    monkeypatch.setenv("USE_DEMO_FIXTURES", "true")
    resp = client.post("/api/plan/", VALID, format="json")
    assert resp.status_code == 200
    data = resp.json()

    assert len(data["routes"]) == 3
    ids = {r["id"] for r in data["routes"]}
    assert set(data["recommendation"]["order"]) == ids
    assert data["recommendation"]["best_route_id"] == data["recommendation"]["order"][0]
    assert data["meta"]["demo_fixtures"] is True

    for route in data["routes"]:
        cps = route["checkpoints"]
        assert cps[0]["distance_miles"] == 0.0
        assert route["summary"]["checkpoint_count"] == len(cps)
        assert sum(route["summary"]["risk_counts"].values()) == len(cps)

    heat = data["heatmap"]
    assert heat["hours"] == 48
    assert len(heat["scores_by_hour"]) == 48
    assert all(len(row) == len(heat["points"]) for row in heat["scores_by_hour"])


def test_heavier_load_never_lowers_risk(client, monkeypatch):
    monkeypatch.setenv("USE_DEMO_FIXTURES", "true")

    def total_score(load):
        data = client.post("/api/plan/", {**VALID, "load_lb": load}, format="json").json()
        return sum(cp["risk_score"] for r in data["routes"] for cp in r["checkpoints"])

    assert total_score(50000) >= total_score(10000)


def test_departure_beyond_the_forecast_recommends_nothing(client, monkeypatch):
    monkeypatch.setenv("USE_DEMO_FIXTURES", "true")
    later = (datetime.now(UTC) + timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    data = client.post("/api/plan/", {**VALID, "departure": later}, format="json").json()
    assert data["recommendation"]["best_route_id"] is None
    assert all(cp["risk"] == "Unknown" for r in data["routes"] for cp in r["checkpoints"])
