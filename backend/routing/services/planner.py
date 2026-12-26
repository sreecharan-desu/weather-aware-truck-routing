"""End-to-end route planning: geocode → route → weather → risk → recommend."""

from __future__ import annotations

import math
import os
from datetime import UTC, datetime, timedelta
from typing import Any

from .geo import sample_along_route
from .geocoding import geocode
from .osrm import get_three_routes
from .risk import (
    classify_checkpoint,
    recommend_routes,
    summarize_route_risk,
    unknown_checkpoint,
)
from .weather import build_corridor_heatmap, fetch_hourly_weather, weather_at_eta


def _demo_mode() -> bool:
    return os.environ.get("USE_DEMO_FIXTURES", "").lower() in ("1", "true", "yes")


def _parse_departure(value: str) -> datetime:
    """Parse ISO datetime; assume UTC if naive."""
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    dt = datetime.fromisoformat(raw)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def plan_trip(
    origin_query: str,
    destination_query: str,
    departure_iso: str,
    load_lb: float,
    sample_interval_miles: int = 25,
) -> dict[str, Any]:
    if sample_interval_miles not in (10, 25, 50):
        raise ValueError("sample_interval_miles must be 10, 25, or 50")
    if not math.isfinite(load_lb) or load_lb < 0:
        raise ValueError("load_lb must be a non-negative finite number")

    departure = _parse_departure(departure_iso)
    origin = geocode(origin_query)
    destination = geocode(destination_query)

    routes = get_three_routes(
        (origin["lat"], origin["lon"]),
        (destination["lat"], destination["lon"]),
    )

    # Collect all checkpoint coords for a single batched weather fetch
    route_samples: dict[str, list[dict]] = {}
    all_coords: list[tuple[float, float]] = []

    for route in routes:
        coords = [(c[0], c[1]) for c in route["coordinates"]]
        samples = sample_along_route(coords, float(sample_interval_miles))
        route_samples[route["id"]] = samples
        all_coords.extend((s["lat"], s["lon"]) for s in samples)

    weather_map = fetch_hourly_weather(all_coords, forecast_hours=48)

    enriched_routes: list[dict[str, Any]] = []
    summaries = []

    for route in routes:
        samples = route_samples[route["id"]]
        duration = float(route["duration_seconds"])
        checkpoints: list[dict[str, Any]] = []

        for sample in samples:
            eta = departure + timedelta(seconds=duration * float(sample["fraction"]))
            key = (round(sample["lat"], 2), round(sample["lon"], 2))
            series = weather_map.get(key) or {}
            wx = weather_at_eta(series, eta)
            classified = (
                unknown_checkpoint()
                if wx is None
                else classify_checkpoint(wx["wind_mph"], wx["rain_in_hr"], wx["snow_in_hr"], load_lb)
            )
            checkpoints.append(
                {
                    "lat": round(sample["lat"], 5),
                    "lon": round(sample["lon"], 5),
                    "distance_miles": sample["distance_miles"],
                    "segment_miles": sample["segment_miles"],
                    "eta": eta.isoformat().replace("+00:00", "Z"),
                    **classified,
                }
            )

        summary = summarize_route_risk(
            route["id"],
            checkpoints,
            duration,
            float(sample_interval_miles),
        )
        summaries.append(summary)

        # Risk color counts for UI summary
        counts = {"Low": 0, "Moderate": 0, "High": 0, "Severe": 0, "No Travel": 0, "Unknown": 0}
        for cp in checkpoints:
            counts[cp["risk"]] = counts.get(cp["risk"], 0) + 1

        enriched_routes.append(
            {
                **route,
                "checkpoints": checkpoints,
                "summary": {
                    "severe_miles": summary.severe_miles,
                    "high_miles": summary.high_miles,
                    "no_travel_miles": summary.no_travel_miles,
                    "average_risk": summary.average_risk,
                    "unknown_miles": summary.unknown_miles,
                    "duration_seconds": summary.duration_seconds,
                    "risk_counts": counts,
                    "checkpoint_count": summary.checkpoint_count,
                },
            }
        )

    order = recommend_routes(summaries)
    # Never recommend a route whose weather is partly unknown.
    complete = {s.route_id for s in summaries if s.unknown_miles == 0}
    recommended_id = order[0] if order and order[0] in complete else None
    rationale = (
        "Ordered by fewest No-Travel miles, then fewest Severe miles, "
        "then fewest High miles, then lowest average risk, then shortest time."
        if recommended_id
        else "No route is recommended: the 48-hour forecast does not cover any of them completely."
    )

    # Corridor heatmap: merge all route polylines (downsampled in builder)
    corridor_coords: list[tuple[float, float]] = []
    for route in routes:
        coords = [(c[0], c[1]) for c in route["coordinates"]]
        step = max(1, len(coords) // 40)
        corridor_coords.extend(coords[::step])

    heatmap = build_corridor_heatmap(corridor_coords, load_lb=load_lb, forecast_hours=48)

    return {
        "origin": origin,
        "destination": destination,
        "departure": departure.isoformat().replace("+00:00", "Z"),
        "load_lb": load_lb,
        "sample_interval_miles": sample_interval_miles,
        "routes": enriched_routes,
        "recommendation": {
            "best_route_id": recommended_id,
            "order": order,
            "rationale": rationale,
        },
        "heatmap": heatmap,
        "meta": {
            "demo_fixtures": _demo_mode(),
            "note": (
                "Demo data: fixed Dallas/Denver routes and synthetic weather (USE_DEMO_FIXTURES)."
                if _demo_mode()
                else "Live Nominatim + OSRM + Open-Meteo."
            ),
        },
    }
