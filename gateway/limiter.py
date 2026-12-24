"""A fixed number of slots and a first-come, first-served line for them."""

import asyncio
import contextlib
from collections import deque

from .errors import MovedOn, Overloaded


class Limiter:
    def __init__(self, slots, max_waiting):
        self.slots = slots
        self.max_waiting = max_waiting
        self.active = 0
        self.waiting = deque()

    @property
    def has_free_slot(self):
        return self.active < self.slots

    @contextlib.asynccontextmanager
    async def slot(self):
        await self._acquire()
        try:
            yield
        finally:
            self._release()

    async def _acquire(self):
        if self.has_free_slot:
            self.active += 1
            return
        if len(self.waiting) >= self.max_waiting:
            raise Overloaded("The queue is full.")
        turn = asyncio.get_running_loop().create_future()
        self.waiting.append(turn)
        try:
            await turn
        except asyncio.CancelledError:
            if turn.done() and not turn.cancelled() and turn.exception() is None:
                self._release()  # the slot arrived in the same moment as the cancellation: pass it on
            elif turn in self.waiting:
                self.waiting.remove(turn)
            raise

    def _release(self):
        """Hand the slot straight to the next in line, so a newcomer cannot take it first."""
        while self.waiting:
            turn = self.waiting.popleft()
            if not turn.done():
                turn.set_result(None)
                return
        self.active -= 1

    def send_waiting_away(self):
        while self.waiting:
            turn = self.waiting.popleft()
            if not turn.done():
                turn.set_exception(MovedOn())
