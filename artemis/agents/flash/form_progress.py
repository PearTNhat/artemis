"""Deadline for one automatic form pass, based on verified picks and the saved probe map."""

from dataclasses import dataclass, field
from typing import Any

IDLE_SECONDS = 30.0
MAX_SECONDS = 600.0
MAX_RETURNS = 3  # times back at one place with nothing new: the pick is not there (run 36ef56da, L-291)


@dataclass
class FormProgress:
    last_progress: float
    deadline: float
    visited: set[int] = field(default_factory=set)
    best_distance: dict[int, float] = field(default_factory=dict)
    found: set[tuple[int | None, str]] = field(default_factory=set)
    place: int | None = None
    returns: dict[int, int] = field(default_factory=dict)
    counted_since: float = 0.0

    def stop_reason(self, now: float) -> str | None:
        if now >= self.deadline:
            return "timeout"
        if now - self.last_progress >= IDLE_SECONDS or max(self.returns.values(), default=0) >= MAX_RETURNS:
            return "no_progress"
        return None

    def observe(
        self, now: float, index: int, position: float, offsets: list[float], segments: list[int],
        height: int, targets: list[dict[str, Any]], rows: list[dict[str, Any]],
    ) -> None:
        """Only a first sighting or a new best approach counts. OCR changes carry no credit."""
        useful = index not in self.visited and bool(self.visited)
        self.visited.add(index)
        visible = {(row["group_idx"], row["label_fold"]) for row in rows}
        for target in targets:
            if target["done"]:
                continue
            key = (target["group_idx"], target["label_fold"])
            if key in visible and key not in self.found:
                self.found.add(key)
                useful = True
            for destination in target["screens"]:
                if segments[destination] != segments[index]:
                    continue
                distance = abs(offsets[destination] - position)
                previous = self.best_distance.get(destination)
                if previous is None:
                    self.best_distance[destination] = distance
                elif previous - distance >= 0.03 * height:
                    self.best_distance[destination] = distance
                    useful = True
        if useful:
            self.last_progress = now
        if self.counted_since != self.last_progress:
            self.counted_since = self.last_progress
            self.returns.clear()
        if index != self.place:
            self.returns[index] = self.returns.get(index, 0) + 1
            self.place = index
