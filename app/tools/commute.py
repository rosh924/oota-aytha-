"""Commute estimate from campus to a place.

Default: haversine x detour factor / typical speed (no network). If ``FF_ORS_API_KEY`` is
set, OpenRouteService gives a routed estimate; any failure falls back to the heuristic.
"""

from __future__ import annotations

from typing import Literal

import httpx
from pydantic import BaseModel

from app.core.geo import haversine_km

DETOUR = 1.3                       # street distance / straight-line, typical for Bengaluru grids
SPEED_KMH = {"walk": 4.5, "two_wheeler": 18.0}
ORS_PROFILE = {"walk": "foot-walking", "two_wheeler": "driving-car"}


class CommuteEstimate(BaseModel):
    mode: Literal["walk", "two_wheeler"]
    distance_km: float
    minutes: int
    source: Literal["heuristic", "openrouteservice"]


def commute_time(lat1: float, lon1: float, lat2: float, lon2: float,
                 mode: Literal["walk", "two_wheeler"] = "walk", ors_api_key: str = "") -> CommuteEstimate:
    if ors_api_key:
        try:
            r = httpx.post(
                f"https://api.openrouteservice.org/v2/directions/{ORS_PROFILE[mode]}",
                headers={"Authorization": ors_api_key},
                json={"coordinates": [[lon1, lat1], [lon2, lat2]]}, timeout=10,
            )
            r.raise_for_status()
            s = r.json()["routes"][0]["summary"]
            return CommuteEstimate(mode=mode, distance_km=round(s["distance"] / 1000, 2),
                                   minutes=max(1, round(s["duration"] / 60)), source="openrouteservice")
        except (httpx.HTTPError, KeyError, IndexError):
            pass
    km = haversine_km(lat1, lon1, lat2, lon2) * DETOUR
    return CommuteEstimate(mode=mode, distance_km=round(km, 2),
                           minutes=max(1, round(km / SPEED_KMH[mode] * 60)), source="heuristic")
