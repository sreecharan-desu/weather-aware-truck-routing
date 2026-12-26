"""Weather risk classification and route recommendation.

Thresholds and load rules follow the assessment specification exactly.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import IntEnum


class RiskLevel(IntEnum):
    LOW = 0
    MODERATE = 1
    HIGH = 2
    SEVERE = 3
    NO_TRAVEL = 4

    @property
    def label(self) -> str:
        return {
            RiskLevel.LOW: "Low",
            RiskLevel.MODERATE: "Moderate",
            RiskLevel.HIGH: "High",
            RiskLevel.SEVERE: "Severe",
            RiskLevel.NO_TRAVEL: "No Travel",
        }[self]


# Wind speed in mph
def classify_wind(mph: float) -> RiskLevel:
    if mph < 25:
        return RiskLevel.LOW
    if mph < 35:
        return RiskLevel.MODERATE
    if mph < 45:
        return RiskLevel.HIGH
    if mph < 55:
        return RiskLevel.SEVERE
    return RiskLevel.NO_TRAVEL


# Rain intensity in inches per hour
def classify_rain(inches_per_hour: float) -> RiskLevel:
    if inches_per_hour < 0.10:
        return RiskLevel.LOW
    if inches_per_hour <= 0.25:
        return RiskLevel.MODERATE
    if inches_per_hour <= 0.50:
        return RiskLevel.HIGH
    if inches_per_hour <= 1.00:
        return RiskLevel.SEVERE
    return RiskLevel.NO_TRAVEL


# Snow intensity in inches per hour
def classify_snow(inches_per_hour: float) -> RiskLevel:
    if inches_per_hour < 0.5:
        return RiskLevel.LOW
    if inches_per_hour <= 1.0:
        return RiskLevel.MODERATE
    if inches_per_hour <= 2.0:
        return RiskLevel.HIGH
    if inches_per_hour <= 3.0:
        return RiskLevel.SEVERE
    return RiskLevel.NO_TRAVEL


def apply_load_rules(wind_mph: float, load_lb: float, base_risk: RiskLevel) -> RiskLevel:
    """Apply load-dependent wind upgrades on top of the base (max) risk.

    Rules:
    - ≥55 mph → No Travel for any load
    - 45–54 mph + >30,000 lb → No Travel
    - 35–44 mph + >40,000 lb → Severe
    """
    risk = base_risk

    if wind_mph >= 55:
        return RiskLevel.NO_TRAVEL

    if 45 <= wind_mph < 55 and load_lb > 30_000:
        risk = max(risk, RiskLevel.NO_TRAVEL)

    if 35 <= wind_mph < 45 and load_lb > 40_000:
        risk = max(risk, RiskLevel.SEVERE)

    return risk


def classify_checkpoint(
    wind_mph: float,
    rain_in_hr: float,
    snow_in_hr: float,
    load_lb: float,
) -> dict:
    """Classify a single checkpoint. Overall risk is the max of wind/rain/snow,
    then load rules may raise it further.
    """
    wind_risk = classify_wind(wind_mph)
    rain_risk = classify_rain(rain_in_hr)
    snow_risk = classify_snow(snow_in_hr)
    base = max(wind_risk, rain_risk, snow_risk)
    overall = apply_load_rules(wind_mph, load_lb, base)

    return {
        "wind_risk": wind_risk.label,
        "rain_risk": rain_risk.label,
        "snow_risk": snow_risk.label,
        "risk": overall.label,
        "risk_score": int(overall),
        "wind_mph": round(wind_mph, 2),
        "rain_in_hr": round(rain_in_hr, 4),
        "snow_in_hr": round(snow_in_hr, 3),
    }


def unknown_checkpoint() -> dict:
    """A checkpoint the forecast does not cover. It has no score rather than a Low one."""
    return {
        "wind_risk": "Unknown",
        "rain_risk": "Unknown",
        "snow_risk": "Unknown",
        "risk": "Unknown",
        "risk_score": None,
        "wind_mph": None,
        "rain_in_hr": None,
        "snow_in_hr": None,
    }


@dataclass(frozen=True)
class RouteRiskSummary:
    route_id: str
    severe_miles: float
    high_miles: float
    no_travel_miles: float
    average_risk: float | None
    duration_seconds: float
    checkpoint_count: int
    unknown_miles: float = 0.0


def summarize_route_risk(
    route_id: str,
    checkpoints: Sequence[dict],
    duration_seconds: float,
    sample_interval_miles: float,
) -> RouteRiskSummary:
    """Aggregate checkpoint risks into mile-weighted summary stats."""
    severe = high = no_travel = unknown = 0.0
    weighted = known_miles = 0.0
    scores: list[int] = []

    for cp in checkpoints:
        miles = float(cp.get("segment_miles", sample_interval_miles))
        score = cp.get("risk_score")
        if score is None:
            # A zero-length final checkpoint still means part of the forecast is missing.
            unknown += max(miles, 0.01)
            continue
        scores.append(int(score))
        weighted += int(score) * miles
        known_miles += miles
        if score >= RiskLevel.NO_TRAVEL:
            no_travel += miles
        elif score >= RiskLevel.SEVERE:
            severe += miles
        elif score >= RiskLevel.HIGH:
            high += miles

    if known_miles > 0:
        average = round(weighted / known_miles, 4)
    else:
        # Zero-length route: there is nothing to weight by.
        average = round(sum(scores) / len(scores), 4) if scores else None

    return RouteRiskSummary(
        route_id=route_id,
        severe_miles=round(severe, 2),
        high_miles=round(high, 2),
        no_travel_miles=round(no_travel, 2),
        average_risk=average,
        duration_seconds=duration_seconds,
        checkpoint_count=len(checkpoints),
        unknown_miles=round(unknown, 2),
    )


def recommend_routes(summaries: Iterable[RouteRiskSummary]) -> list[str]:
    """Order routes by the assessment preference:

    Routes with any unforecast miles sort after fully forecast ones.

    1. Fewest Severe miles (No Travel counted as worse — sorted first)
    2. Fewest High miles
    3. Lowest average risk
    4. Shortest travel time

    Returns ordered route_id list (best first).
    """
    ordered = sorted(
        summaries,
        key=lambda s: (
            s.unknown_miles,
            s.no_travel_miles,
            s.severe_miles,
            s.high_miles,
            s.average_risk if s.average_risk is not None else float("inf"),
            s.duration_seconds,
        ),
    )
    return [s.route_id for s in ordered]
