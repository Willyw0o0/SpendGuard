"""Country locations and distance, for the travel speed feature.

Same points as services/generator/spendguard_generator/reference.py
(tests/test_ml_geo.py keeps them in sync). The model only knows the country
of each purchase, so a country is one point: its main city.
"""

from __future__ import annotations

import math

COUNTRY_LATLON: dict[str, tuple[float, float]] = {
    "US": (40.71, -74.01),
    "CA": (43.65, -79.38),
    "MX": (19.43, -99.13),
    "GB": (51.51, -0.13),
    "FR": (48.86, 2.35),
    "DE": (52.52, 13.40),
    "BR": (-23.55, -46.63),
    "NG": (6.52, 3.38),
    "IN": (19.08, 72.88),
    "JP": (35.68, 139.69),
    "AU": (-33.87, 151.21),
    "RU": (55.76, 37.62),
}


def haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Great circle distance between two (lat, lon) points in kilometers."""
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * 6371 * math.asin(math.sqrt(h))


def country_km(a: str | None, b: str | None) -> float:
    """Distance between two countries. 0 if either is unknown or they are the same."""
    if not a or not b or a == b or a not in COUNTRY_LATLON or b not in COUNTRY_LATLON:
        return 0.0
    return haversine_km(COUNTRY_LATLON[a], COUNTRY_LATLON[b])
