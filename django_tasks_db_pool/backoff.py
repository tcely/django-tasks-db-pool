from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Self


@dataclass(slots=True)
class PollingBackoff(Iterator[tuple[float, bool]]):
    """
    Iterable Huey-style exponential polling backoff:
    - Computes `min(max_delay, initial_delay * (backoff ** attempts))`.
    - `next(backoff)` yields `(delay_seconds, hit_max_delay)` and increments attempts.
    - `backoff.reset()` resets attempts back to 0 immediately on activity.
    """

    initial_delay: float = 0.1
    backoff: float = 1.15
    max_delay: float = 20.0
    _attempts: int = 0

    def __iter__(self) -> Self:
        return self

    def __next__(self) -> tuple[float, bool]:
        delay = self.current_delay
        hit_max = delay >= self.max_delay
        if not hit_max:
            self._attempts += 1
        return delay, hit_max

    @property
    def attempts(self) -> int:
        return self._attempts

    @property
    def current_delay(self) -> float:
        if self.initial_delay <= 0:
            return 0.0
        if self.backoff <= 1.0 or self._attempts <= 0:
            return min(self.max_delay, self.initial_delay)
        return min(self.max_delay, self.initial_delay * (self.backoff ** self._attempts))  # fmt: skip

    @property
    def is_at_max(self) -> bool:
        return self.current_delay >= self.max_delay

    def reset(self) -> None:
        self._attempts = 0
