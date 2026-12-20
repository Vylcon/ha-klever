"""Persistent total-distance tracking.

The bike only reports trip distance, which resets on every new trip.
This tracker accumulates the deltas between successive trip readings
into a lifetime total that the coordinator persists with HA's Store,
so the total survives restarts and disconnects.

Pure logic without Home Assistant dependencies, so it is unit-testable.
"""

from __future__ import annotations

import math

# A single update adding more than this is treated as a glitch, not a ride.
# Generous on purpose: the bike may have been out of BLE range for a whole
# trip, in which case the trip counter legitimately jumps on reconnect.
MAX_DELTA_KM = 300.0
# Lifetime ceiling: a corrupt store must not restore an absurd total
# (adding a delta to ~1e308 would overflow to inf and then be persisted
# as invalid JSON, bricking the total forever).
MAX_TOTAL_KM = 1_000_000.0


class DistanceTracker:
    """Accumulate trip-distance deltas into a persistent total."""

    def __init__(
        self, total_km: float = 0.0, last_trip_km: float | None = None
    ) -> None:
        self.total_km = _clean(total_km) or 0.0
        self.last_trip_km = _clean(last_trip_km)

    def update(self, trip_km: float) -> float:
        """Feed a new trip-distance reading; returns the total in km."""
        cleaned = _clean(trip_km)
        if cleaned is None:
            # Negative, NaN/inf or non-numeric reading: ignore it instead
            # of poisoning the persisted total (NaN would stick forever).
            return self.total_km
        trip_km = cleaned
        if self.last_trip_km is None:
            # First reading ever: baseline only, don't count a trip that
            # was already under way before the integration was installed.
            self.last_trip_km = trip_km
            return self.total_km
        # Trip counter reset (trip_km < last): a new trip started and
        # has already covered trip_km since the reset.
        delta = trip_km - self.last_trip_km if trip_km >= self.last_trip_km else trip_km
        if delta > MAX_DELTA_KM:
            # Glitch: ignore it and keep the baseline, otherwise the next
            # normal reading would look like a trip reset and double-count.
            return self.total_km
        self.last_trip_km = trip_km
        self.total_km = min(MAX_TOTAL_KM, round(self.total_km + delta, 5))
        return self.total_km

    def to_dict(self) -> dict:
        return {"total_km": self.total_km, "last_trip_km": self.last_trip_km}

    @classmethod
    def from_dict(cls, data: dict | None) -> DistanceTracker:
        """Restore from stored data; corrupt values fall back to 0/None."""
        if not isinstance(data, dict):
            return cls()
        return cls(
            total_km=_clean(data.get("total_km")) or 0.0,
            last_trip_km=_clean(data.get("last_trip_km")),
        )


def clean_offset(value: object) -> float:
    """A user-set odometer offset in km; invalid values fall back to 0."""
    return _clean(value) or 0.0


def display_total(total_km: float, offset_km: float) -> float:
    """Distance-since-installation plus the user's odometer offset."""
    return min(MAX_TOTAL_KM, round(total_km + clean_offset(offset_km), 5))


def _clean(value: object) -> float | None:
    """A finite, non-negative float, or None for anything else."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or number < 0 or number > MAX_TOTAL_KM:
        return None
    return number
