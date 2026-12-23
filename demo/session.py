"""One visitor's demo. Every request gets sent twice: to a gateway without protection and to one with the full policy.

The gateways, queues, breakers and timers are real and run in real time. The models and the users are simulated.
"""

import asyncio
import contextlib

from gateway.core import Gateway, now
from gateway.policy import FULL, NO_PROTECTION
from gateway.request import Request, check_body
from sim import users
from sim.model import MockModel

SLOTS = 8
GAUGE_EVERY = 0.1
NORMAL_RATE, BUSY_RATE = 12, 32
# Seconds of traffic, requests per second, provider A's state, and the providers in use.
TRAFFIC = {
    1: (5, NORMAL_RATE, "ok", "both"),
    2: (7, NORMAL_RATE, "hang", "both"),
    3: (6, NORMAL_RATE, "ok", "both"),
    4: (6, BUSY_RATE, "ok", "only-a"),
}
STEPS = 7
LONG_ANSWER = 400


class Side:
    """One gateway with its own copies of providers A and B."""

    def __init__(self, number, policy, send):
        self.number = number
        self.send = send
        self.a = MockModel("A", SLOTS)
        self.b = MockModel("B", SLOTS, first_token=0.05, per_token=0.004)
        self.gateway = Gateway([(self.a, SLOTS), (self.b, SLOTS)], {"both": ["A", "B"], "only-a": ["A"]}, policy,
                               on_event=self._on_event)

    def _on_event(self, event):
        if event["kind"] == "sent":
            self.send(self.number, "sent", provider=event["provider"])
        elif event["kind"] == "breaker":
            self.send(self.number, "breaker", state=event["state"])

    def gauge(self):
        reading = {}
        for lane in self.gateway.lanes.values():
            # Without a limit, everything beyond the slots waits inside the provider.
            busy = min(lane.limiter.active, SLOTS)
            reading[lane.name] = [busy, lane.limiter.active - busy + len(lane.limiter.waiting)]
        self.send(self.number, "gauge", **reading)


class Session:
    def __init__(self):
        self.next_step = 1
        self.elapsed = 0.0  # seconds of traffic shown so far: the time axis has no reading pauses in it
        self.started = 0.0
        self.events = None
        self.sides = [Side(0, NO_PROTECTION, self._send), Side(1, FULL, self._send)]

    def _send(self, side, kind, **details):
        if self.events is not None:
            at = round(self.elapsed + now() - self.started, 3)
            self.events.put_nowait({"t": at, "side": side, "kind": kind, **details})

    async def play(self, step):
        """Run one step and yield what happens, as it happens."""
        self.next_step = step + 1
        self.events, self.started = asyncio.Queue(), now()
        work = asyncio.create_task(self._work(step))
        work.add_done_callback(lambda _: self.events.put_nowait(None))
        try:
            while (event := await self.events.get()) is not None:
                yield event
            await work
        finally:
            work.cancel()
            await asyncio.gather(work, return_exceptions=True)
        self.elapsed += TRAFFIC[step][0] if step in TRAFFIC else 0

    async def _work(self, step):
        if step in TRAFFIC:
            await self._traffic(step)
        elif step == 5:
            await self._hang_up()
        elif step == 6:
            await self._same_question()

    async def _traffic(self, step):
        seconds, rate, mode, route = TRAFFIC[step]
        for side in self.sides:
            side.a.mode = mode
        self._send(None, "provider_a", state=mode)
        arrivals = users.schedule(rate, seconds, seed=step)
        gauges = asyncio.create_task(self._gauges())
        try:
            await asyncio.gather(*(self._user(side, arrival, route) for arrival in arrivals for side in self.sides))
        finally:
            gauges.cancel()
        for side in self.sides:
            side.gauge()

    async def _user(self, side, arrival, route):
        await asyncio.sleep(self.started + arrival.at - now())
        self._send(side.number, "asked")
        seen = await users.ask(side.gateway, arrival, self.started, route=route)
        self._send(side.number, "ended", due=round(self.elapsed + arrival.at, 3), outcome=seen.outcome,
                   seconds=round(seen.seconds, 3), provider=seen.provider)

    async def _gauges(self):
        while True:
            for side in self.sides:
                side.gauge()
            await asyncio.sleep(GAUGE_EVERY)

    async def _hang_up(self):
        """A caller asks for a long answer and closes the window after a second."""
        side = self.sides[1]
        before = side.a.tokens
        body = {"model": "only-a", "max_tokens": LONG_ANSWER,
                "messages": [{"role": "user", "content": f"[{LONG_ANSWER}] a very long story"}]}
        caller = asyncio.create_task(self._read(side, "alder", body))
        for _ in range(5):
            await asyncio.sleep(0.2)
            self._send(1, "tokens", written=side.a.tokens - before, caller="reading")
        caller.cancel()
        await asyncio.gather(caller, return_exceptions=True)
        for _ in range(8):
            self._send(1, "tokens", written=side.a.tokens - before, caller="gone")
            await asyncio.sleep(0.25)

    async def _same_question(self):
        """Ten people at each of two companies ask the same thing at once."""
        side = self.sides[1]
        before = side.a.calls
        body = {"model": "only-a", "temperature": 0,
                "messages": [{"role": "user", "content": "What are your opening hours?"}]}
        tenants = [tenant for tenant in ("alder", "birch") for _ in range(10)]
        for source in asyncio.as_completed([self._read(side, tenant, body) for tenant in tenants]):
            await source
            self._send(1, "shared", answered=1, calls=side.a.calls - before)
        self._send(1, "shared", answered=0, calls=side.a.calls - before)

    @staticmethod
    async def _read(side, tenant, body):
        request = Request(tenant, check_body(body), now() + 10)
        async with side.gateway.ask(request) as answer, contextlib.aclosing(answer.chunks()) as chunks:
            async for _ in chunks:
                pass
        return answer.source
