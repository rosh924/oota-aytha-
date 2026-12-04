"""Campus reference points. Only CHRIST Central is seeded for now (see design doc §12)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Campus:
    id: str
    name: str
    lat: float
    lon: float


CAMPUSES: tuple[Campus, ...] = (
    Campus("christ_central", "CHRIST University Central Campus, Hosur Road", 12.9343, 77.6061),
)
