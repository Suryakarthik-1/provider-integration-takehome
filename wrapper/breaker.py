"""Per-process outage circuit breaker for the wrapper's single provider."""

from collections.abc import Callable
from time import monotonic


class CircuitBreaker:
    def __init__(self, *, failures: int = 3, cooldown: float = 10.0,
                 clock: Callable[[], float] = monotonic):
        self.failure_limit = failures
        self.cooldown = cooldown
        self.clock = clock
        self.failures = 0
        self.retry_at: float | None = None
        self.probe = False
        self.generation = 0

    def admit(self) -> tuple[int, bool] | None:
        # No await in these methods: transitions are atomic on the app's event loop.
        if self.retry_at is not None:
            if self.probe or self.clock() < self.retry_at:
                return None
            self.probe = True
        return self.generation, self.probe

    def finish(self, permit: tuple[int, bool], available: bool | None) -> None:
        generation, is_probe = permit
        if generation != self.generation:
            return  # An older in-flight lookup must not undo a newer transition.
        if is_probe:
            self.probe = False
            if available is True:
                self.retry_at = None
                self.failures = 0
                self.generation += 1
            else:
                self._open()
        elif available is True:
            self.failures = 0
        elif available is False:
            self.failures += 1
            if self.failures >= self.failure_limit:
                self._open()

    def _open(self) -> None:
        self.retry_at = self.clock() + self.cooldown
        self.generation += 1
