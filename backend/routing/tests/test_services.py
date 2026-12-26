"""Service-level tests with HTTP mocked out; nothing here touches the network."""

from datetime import UTC, datetime

import pytest

from routing.services import geocoding, osrm, weather
from routing.services.geo import path_length_miles, sample_along_route
from routing.services.planner import _parse_departure
from routing.services.risk import (
    RouteRiskSummary,
    recommend_routes,
    summarize_route_risk,
)

from .conftest import FakeResponse, fake_http_client


def test_geocode_parses_nominatim_response(monkeypatch):
    calls = []

    def handler(url, params):
        calls.append(params["q"])
        return FakeResponse([{"display_name": "Amarillo, TX", "lat": "35.2", "lon": "-101.8"}])

    monkeypatch.setattr(geocoding.httpx, "Client", fake_http_client(handler))
    monkeypatch.setattr(geocoding, "_throttle", lambda: None)

    hit = geocoding.geocode("Amarillo")
    assert hit["lat"] == 35.2 and hit["lon"] == -101.8
    geocoding.geocode("Amarillo")
    assert calls == ["Amarillo"]  # second call served from cache


def test_geocode_no_results_raises(monkeypatch):
    monkeypatch.setattr(geocoding.httpx, "Client", fake_http_client(lambda *_: FakeResponse([])))
    monkeypatch.setattr(geocoding, "_throttle", lambda: None)
    with pytest.raises(ValueError):
        geocoding.geocode("zzzz")


def test_geocode_upstream_failure_is_not_replaced_by_a_fixture(monkeypatch):
    monkeypatch.setattr(geocoding.httpx, "Client", fake_http_client(lambda *_: FakeResponse({}, 503)))
    monkeypatch.setattr(geocoding, "_throttle", lambda: None)
    with pytest.raises(RuntimeError):
        geocoding.geocode("Dallas")


def _open_meteo_entry(wind_ms, precip_mm, snow_cm, hours=3):
    return {
        "hourly": {
            "time": [f"2030-01-15T{h:02d}:00" for h in range(hours)],
            "wind_speed_10m": [wind_ms] * hours,
            "precipitation": [precip_mm] * hours,
            "snowfall": [snow_cm] * hours,
        }
    }


def test_weather_converts_units_and_batches(monkeypatch):
    seen = []

    def handler(url, params):
        seen.append(params["latitude"].count(",") + 1)
        n = seen[-1]
        entries = [_open_meteo_entry(10.0, 2.54, 2.54)] * n
        return FakeResponse(entries if n > 1 else entries[0])

    monkeypatch.setattr(weather.httpx, "Client", fake_http_client(handler))
    coords = [(30 + i * 0.1, -97.0) for i in range(45)]
    result = weather.fetch_hourly_weather(coords, forecast_hours=3)

    assert seen == [40, 5]  # chunked at 40 coordinates per request
    series = next(iter(result.values()))
    assert series["wind_mph"][0] == pytest.approx(22.369, rel=1e-3)
    assert series["rain_in_hr"][0] == pytest.approx(0.1)
    assert series["snow_in_hr"][0] == pytest.approx(1.0)


def test_weather_upstream_failure_is_not_replaced_by_synthetic_data(monkeypatch):
    monkeypatch.setattr(weather.httpx, "Client", fake_http_client(lambda *_: FakeResponse({}, 500)))
    with pytest.raises(RuntimeError):
        weather.fetch_hourly_weather([(35.0, -100.0)], forecast_hours=6)


def test_missing_values_are_unknown_not_calm(monkeypatch):
    entry = _open_meteo_entry(10.0, 0.0, 0.0)
    entry["hourly"]["wind_speed_10m"][1] = None
    monkeypatch.setattr(weather.httpx, "Client", fake_http_client(lambda *_: FakeResponse(entry)))
    series = weather.fetch_hourly_weather([(35.0, -100.0)], forecast_hours=3)[(35.0, -100.0)]
    assert weather.weather_at_eta(series, datetime(2030, 1, 15, 1, tzinfo=UTC)) is None
    assert weather.weather_at_eta(series, datetime(2030, 1, 15, 0, tzinfo=UTC)) is not None
    # Far outside the forecast window.
    assert weather.weather_at_eta(series, datetime(2030, 1, 18, tzinfo=UTC)) is None


def test_weather_at_eta_picks_nearest_hour():
    series = {
        "times": ["2030-01-15T00:00", "2030-01-15T01:00", "2030-01-15T02:00"],
        "wind_mph": [1.0, 2.0, 3.0],
        "rain_in_hr": [0.0, 0.0, 0.0],
        "snow_in_hr": [0.0, 0.0, 0.0],
    }
    eta = datetime(2030, 1, 15, 1, 40, tzinfo=UTC)
    assert weather.weather_at_eta(series, eta)["wind_mph"] == 3.0
    assert weather.weather_at_eta({}, eta) is None


def test_osrm_failure_does_not_return_demo_routes(monkeypatch):
    monkeypatch.setattr(osrm.httpx, "Client", fake_http_client(lambda *_: FakeResponse({}, 500)))
    with pytest.raises(RuntimeError):
        osrm.get_three_routes((32.78, -96.8), (39.74, -104.99))


def test_osrm_returns_distinct_alternatives(monkeypatch):
    # Encoded polyline reused from the geo tests; three copies shifted in distance are treated as distinct.
    def handler(url, params):
        routes = [
            {"geometry": "_p~iF~ps|U_ulLnnqC_mqNvxq`@", "distance": 100_000 + i * 50_000, "duration": 3600 + i * 1800}
            for i in range(3)
        ]
        return FakeResponse({"code": "Ok", "routes": routes})

    monkeypatch.setattr(osrm.httpx, "Client", fake_http_client(handler))
    routes = osrm.get_three_routes((38.5, -120.2), (43.252, -126.453))
    assert len(routes) == 3
    assert routes[0]["distance_miles"] < routes[2]["distance_miles"]


def test_sample_along_route_degenerate_inputs():
    assert sample_along_route([], 25) == []
    single = sample_along_route([(1.0, 2.0)], 25)
    assert len(single) == 1 and single[0]["distance_miles"] == 0.0
    same = sample_along_route([(1.0, 2.0), (1.0, 2.0)], 25)
    assert len(same) == 1


def test_parse_departure_handles_zulu_offset_and_naive():
    z = _parse_departure("2030-01-15T08:00:00Z")
    off = _parse_departure("2030-01-15T03:00:00-05:00")
    naive = _parse_departure("2030-01-15T08:00:00")
    assert z == off == naive
    assert z.tzinfo is not None


def test_recommend_prefers_fewer_no_travel_miles():
    def summary(rid, nt, sev, avg, dur):
        return RouteRiskSummary(rid, sev, 0.0, nt, avg, dur, 10)

    order = recommend_routes(
        [summary("a", 25, 0, 0.1, 100), summary("b", 0, 50, 2.0, 900), summary("c", 0, 25, 3.0, 50)]
    )
    assert order == ["c", "b", "a"]


@pytest.mark.parametrize("end_lat", [33.0, 33.5, 32.1])
def test_segment_miles_add_up_to_route_length(end_lat):
    coords = [(32.0, -97.0), (end_lat, -97.0)]
    samples = sample_along_route(coords, 10)
    assert sum(s["segment_miles"] for s in samples) == pytest.approx(path_length_miles(coords), abs=0.01)


def test_average_risk_is_weighted_by_distance():
    checkpoints = [{"risk_score": 4, "segment_miles": 1.0}, {"risk_score": 0, "segment_miles": 99.0}]
    assert summarize_route_risk("a", checkpoints, 100, 25).average_risk == pytest.approx(0.04)


def test_unforecast_route_ranks_after_a_forecast_one():
    unknown = summarize_route_risk("u", [{"risk_score": None, "segment_miles": 25}], 100, 25)
    stormy = summarize_route_risk("s", [{"risk_score": 4, "segment_miles": 25}], 900, 25)
    assert unknown.average_risk is None and unknown.unknown_miles == 25
    assert recommend_routes([unknown, stormy]) == ["s", "u"]
