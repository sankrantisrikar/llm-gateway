"""One upstream answer in progress, with one or more readers."""

import asyncio

from .errors import DeadlineExceeded


class Flight:
    """Keeps every chunk, so a reader who joins late still gets the whole answer and a slow one delays nobody."""

    def __init__(self, request, key):
        self.request = request
        self.key = key
        self.deadline = request.deadline
        self.readers = 0
        self.chunks = []
        self.attempts = []
        self.done = False
        self.error = None
        self.task = None
        self._timer = None
        self._news = asyncio.Event()

    @property
    def provider(self):
        return self.attempts[-1] if self.attempts else None

    async def run(self, work):
        """Do the work until it ends or the last deadline among the readers passes."""
        async with asyncio.timeout_at(self.deadline) as self._timer:
            await work

    def join(self, deadline):
        """Share this flight. False if it is already running out of time."""
        if self._timer is not None and self._timer.expired():
            return False
        if deadline > self.deadline:
            self.deadline = deadline
            if self._timer is not None:
                self._timer.reschedule(deadline)
        return True

    def publish(self, chunk):
        self.chunks.append(chunk)
        self._wake_readers()

    def finish(self, error=None):
        self.done, self.error = True, error
        self._wake_readers()

    def _wake_readers(self):
        self._news.set()
        self._news = asyncio.Event()

    async def read(self, deadline):
        """Every chunk from the start, then new ones as they arrive."""
        position = 0
        while True:
            while position < len(self.chunks):
                yield self.chunks[position]
                position += 1
            if self.done:
                if self.error:
                    raise self.error
                return
            try:
                async with asyncio.timeout_at(deadline):
                    await self._news.wait()
            except TimeoutError:
                raise DeadlineExceeded("The deadline passed before the answer was complete.") from None
