"""A circuit breaker: stop calling a provider that keeps failing, then test it carefully."""

import math
from collections import deque

CLOSED, OPEN, HALF_OPEN = "closed", "open", "half-open"


class Permit:
    """One allowed call. It ends as a success, a failure, or neither (the caller left)."""

    def __init__(self, breaker):
        self.breaker = breaker
        self.era = breaker.era
        self.settled = False

    def _settle(self, ok, now):
        if self.settled:
            return
        self.settled = True
        # A result from before the last state change says nothing about the provider now.
        if self.era == self.breaker.era:
            self.breaker._record(ok, now)

    def success(self, now):
        self._settle(True, now)

    def failure(self, now):
        self._settle(False, now)

    def release(self, now):
        self._settle(None, now)


class Breaker:
    def __init__(self, on_change=lambda state: None, window=20, window_seconds=10.0, min_results=5,
                 failure_share=0.5, cooldown=3.0, probes=3):
        self.on_change = on_change
        self.window_seconds = window_seconds
        self.min_results = min_results
        self.failure_share = failure_share
        self.cooldown = cooldown
        self.probes = probes
        self.results = deque(maxlen=window)
        self.state = CLOSED
        self.era = 0
        self.opened_at = -math.inf
        self.probe_running = False
        self.probes_passed = 0

    def enter(self, now):
        """A permit, or None if this call must not be made."""
        if self.state == OPEN and self.cooldown_left(now) == 0:
            self._change(HALF_OPEN)
        if self.state == OPEN or (self.state == HALF_OPEN and self.probe_running):
            return None
        self.probe_running = self.state == HALF_OPEN
        return Permit(self)

    def cooldown_left(self, now):
        return max(0.0, self.opened_at + self.cooldown - now) if self.state == OPEN else 0.0

    def _record(self, ok, now):
        if self.state == HALF_OPEN:
            self._record_probe(ok, now)
        elif ok is not None:
            self.results.append((now, ok))
            if self._mostly_failing(now):
                self._open(now)

    def _record_probe(self, ok, now):
        self.probe_running = False
        if ok is False:
            self._open(now)
        elif ok:
            self.probes_passed += 1
            if self.probes_passed == self.probes:
                self._change(CLOSED)

    def _mostly_failing(self, now):
        recent = [ok for at, ok in self.results if now - at <= self.window_seconds]
        return len(recent) >= self.min_results and recent.count(False) >= self.failure_share * len(recent)

    def _open(self, now):
        self.opened_at = now
        self._change(OPEN)

    def _change(self, state):
        self.state = state
        self.era += 1
        self.results.clear()
        self.probe_running = False
        self.probes_passed = 0
        self.on_change(state)
