"""An event loop whose clock jumps to the next timer instead of waiting for it."""

import asyncio
import selectors


class _JumpingSelector(selectors.DefaultSelector):
    """The loop calls `select(timeout)` when it has nothing to do until the next timer. Time passes only here."""

    now = 0.0

    def select(self, timeout=None):
        if timeout is None:
            raise RuntimeError("Every task is waiting and no timer is set: this would hang forever.")
        self.now += max(0.0, timeout)
        return super().select(0)


class SimulatedLoop(asyncio.SelectorEventLoop):
    def __init__(self):
        self._clock = _JumpingSelector()
        super().__init__(self._clock)
        self._clock_resolution = 1e-9  # asyncio runs timers this close together at once; the default is the machine's

    def time(self):
        return self._clock.now


def run(main):
    """Like asyncio.run, in simulated time. Same program, same result, every time."""
    with asyncio.Runner(loop_factory=SimulatedLoop) as runner:
        return runner.run(main)
