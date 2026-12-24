"""A pretend model server: a few slots, its own endless queue, steady speed, and faults on command."""

import asyncio
import random

from gateway.errors import ProviderError
from gateway.request import Chunk

WORDS = ("the", "queue", "is", "short", "so", "your", "answer", "starts", "now", "and", "ends", "in", "time")
MODES = ("ok", "errors", "hang", "slow")
TOKENS_PER_CHUNK = 5


class MockModel:
    """Answer length depends only on the question, so every policy gets the same work.

    `stops_when_left=False` imitates a server that keeps generating after its caller has gone.
    """

    def __init__(self, name, slots, first_token=0.1, per_token=0.008, stops_when_left=True, slow_factor=5):
        self.name = name
        self.slots = asyncio.Semaphore(slots)
        self.first_token = first_token
        self.per_token = per_token
        self.stops_when_left = stops_when_left
        self.slow_factor = slow_factor
        self.mode = "ok"
        self.calls = 0
        self.tokens = 0
        self._left_behind = set()

    @staticmethod
    def answer_length(body):
        """20 to 80 tokens, or `max_tokens` if that is lower. "[n]" in the question asks for exactly n."""
        question = body["messages"][-1]["content"]
        start, _, rest = question.partition("]")
        wanted = int(start[1:]) if rest and start[1:].isdigit() else random.Random(question).randint(20, 80)
        return min(wanted, body["max_tokens"])

    async def stream(self, body):
        self.calls += 1
        if self.stops_when_left:
            async for chunk in self._generate(body):
                yield chunk
            return
        chunks = asyncio.Queue()
        task = asyncio.create_task(self._generate_into(chunks, body))
        self._left_behind.add(task)
        task.add_done_callback(self._left_behind.discard)
        while (item := await chunks.get()) is not None:
            if isinstance(item, Exception):
                raise item
            yield item

    async def _generate_into(self, chunks, body):
        try:
            async for chunk in self._generate(body):
                chunks.put_nowait(chunk)
            chunks.put_nowait(None)
        except ProviderError as problem:
            chunks.put_nowait(problem)

    async def _generate(self, body):
        length = self.answer_length(body)
        await self._work(0)
        async with self.slots:
            await self._work(self.first_token)
            for start in range(0, length, TOKENS_PER_CHUNK):
                count = min(TOKENS_PER_CHUNK, length - start)
                await self._work(count * self.per_token)
                self.tokens += count
                text = " ".join(WORDS[i % len(WORDS)] for i in range(start, start + count)) + " "
                yield Chunk(text, "stop" if start + count == length else None)

    async def _work(self, seconds):
        if self.mode == "errors":
            raise ProviderError("status 500")
        if self.mode == "hang":
            await asyncio.sleep(3600)
        await asyncio.sleep(seconds * (self.slow_factor if self.mode == "slow" else 1))
