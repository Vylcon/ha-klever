"""Persistent total-distance tracking.

The bike only reports trip distance, which resets on every new trip.
This tracker accumulates the deltas between successive trip readings
into a lifetime total that the coordinator persists with HA's Store,
so the total survives restarts and disconnects.

Pure logic without Home Assistant dependencies, so it is unit-testable.
"""

from __future__ import annotations

# A single update adding more than this is treated as a glitch, not a ride.
# Generous on purpose: the bike may have been out of BLE range for a whole
# trip, in which case the trip counter legitimately jumps on reconnect.
MAX_DELTA_KM = 300.0


class DistanceTracker:
    """Accumulate trip-distance deltas into a persistent total."""

    def __init__(
        self, total_km: float = 0.0, last_trip_km: float | None = None
    ) -> None:
        self.total_km = float(total_km)
        self.last_trip_km = last_trip_km

    def update(self, trip_km: float) -> float:
        """Feed a new trip-distance reading; returns the total in km."""
        trip_km = float(trip_km)
        if trip_km < 0:
            return self.total_km
        if self.last_trip_km is None:
            # First reading ever: baseline only, don't count a trip that
            # was already under way before the integration was installed.
            self.last_trip_km = trip_km
            return self.total_km
        if trip_km >= self.last_trip_km:
            delta = trip_km - self.last_trip_km
        else:
            # Trip counter reset: a new trip started and has already
            # covered trip_km since the reset.
            delta = trip_km
        if delta > MAX_DELTA_KM:
            # Glitch: ignore it and keep the baseline, otherwise the next
            # normal reading would look like a trip reset and double-count.
            return self.total_km
        self.last_trip_km = trip_km
        self.total_km = round(self.total_km + delta, 5)
        return self.total_km

    def to_dict(self) -> dict:
        return {"total_km": self.total_km, "last_trip_km": self.last_trip_km}

    @classmethod
    def from_dict(cls, data: dict | None) -> DistanceTracker:
        if not data:
            return cls()
        last = data.get("last_trip_km")
        return cls(
            total_km=float(data.get("total_km", 0.0)),
            last_trip_km=None if last is None else float(last),
        )
