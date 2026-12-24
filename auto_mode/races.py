"""Turns what's seen in each picture into races: one track, then the first place that follows it."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

# Pictures that have to agree before a track or place counts.
TRACK_READS_NEEDED = 3
PLACE_READS_NEEDED = 2
# The map stays up for about 10 seconds. A sighting this long after the last one is a new map.
SAME_MAP_SECONDS = 30.0
# No race is over this soon after its map. Before the countdown the camera stays still, so something yellow where the
# results go can look like one: DK Pass has a wall there.
EARLIEST_RESULT_SECONDS = 45.0


@dataclass(frozen=True)
class Race:
    # None when that part couldn't be read.
    track: str | None
    place: int | None


@dataclass
class RaceTracker:
    """Feed it every picture's results in order. `add` returns a race once there's one to show."""

    track: str | None = None
    # Between a map and its result. Once there's a result, the yellow row shows overall standings instead,
    # so places are ignored until the next map.
    racing: bool = False
    _reads: Counter = field(default_factory=Counter)
    _map_seen_at: float | None = None
    _place: int | None = None
    _place_reads: int = 0

    @property
    def map_seen_at(self) -> float | None:
        """When the latest map was last on screen, just before the race."""
        return self._map_seen_at

    def see_map(self, at: float, name: str | None) -> Race | None:
        """A picture of the map. `name` is None if its label couldn't be matched to a track, so this may not be
        the map at all. Returns the previous race if its result was never seen."""
        missed = None
        if self._map_seen_at is None or at - self._map_seen_at > SAME_MAP_SECONDS:
            if name is None:
                return None
            if self.racing:
                missed = Race(self.track, None)
            self._reads.clear()
            self.track = None
            self.racing = True
            self._forget_place()
        if name is not None:
            self._map_seen_at = at
            self._reads[name] += 1
            self.track = self._agreed_track()
        return missed

    def see_place(self, at: float, place: int | None) -> Race | None:
        """The highlighted place in a picture, or None if there isn't one. Returns the race if it's its result."""
        too_soon = self._map_seen_at is not None and at - self._map_seen_at < EARLIEST_RESULT_SECONDS
        if place is None or not self.racing or too_soon:
            self._forget_place()
            return None
        self._place_reads = self._place_reads + 1 if place == self._place else 1
        self._place = place
        # While the list scrolls into view the row passes other places, but only for a moment each.
        if self._place_reads < PLACE_READS_NEEDED:
            return None
        race = Race(self.track, place)
        self.racing = False
        self.track = None
        self._forget_place()
        return race

    def _agreed_track(self) -> str | None:
        ranked = self._reads.most_common(2)
        name, reads = ranked[0]
        runner_up = ranked[1][1] if len(ranked) > 1 else 0
        return name if reads >= TRACK_READS_NEEDED and reads >= 2 * runner_up else None

    def _forget_place(self) -> None:
        self._place, self._place_reads = None, 0
