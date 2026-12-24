"""The path of a request: cache, shared flight, choice of provider, attempt, fallback."""

import asyncio
import contextlib
import logging
from collections import Counter

from .breaker import Breaker
from .cache import Cache, cache_key
from .errors import (
    DeadlineExceeded,
    GatewayError,
    InvalidRequest,
    MovedOn,
    Overloaded,
    ProviderError,
    ProvidersFailed,
    Unavailable,
)
from .estimate import ServiceTime
from .flight import Flight
from .limiter import Limiter
from .policy import FULL

log = logging.getLogger("gateway")


def now():
    return asyncio.get_running_loop().time()


class Lane:
    """One provider and everything the gateway knows about it."""

    def __init__(self, provider, slots, policy, on_breaker):
        self.name = provider.name
        self.provider = provider
        self.limiter = Limiter(policy.slots(slots), slots * policy.waiting_per_slot)
        self.service = ServiceTime(policy.deviations)
        self.breaker = Breaker(lambda state: on_breaker(self, state))

    def expected_wait(self):
        if self.limiter.has_free_slot or self.service.mean is None:
            return 0.0
        return (len(self.limiter.waiting) + 1) * self.service.mean / self.limiter.slots

    def can_finish(self, seconds_left):
        if self.service.mean is None:
            return True
        if self.expected_wait() + self.service.cautious <= seconds_left:
            return True
        return self.limiter.has_free_slot and self.service.take_probe(now())


class Answer:
    """What the caller reads. `source` is new, joined or cache."""

    def __init__(self, flight, source, deadline):
        self.flight = flight
        self.source = source
        self.deadline = deadline

    def chunks(self):
        return self.flight.read(self.deadline)


class Gateway:
    def __init__(self, providers, routes, policy=FULL, on_event=None, cache=None):
        """`providers` is a list of (provider, slots). `routes` maps a model name to provider names, best first."""
        self.policy = policy
        self.on_event = on_event
        self.lanes = {p.name: Lane(p, slots, policy, self._breaker_changed) for p, slots in providers}
        self.routes = {route: [self.lanes[name] for name in names] for route, names in routes.items()}
        self.cache = cache or Cache()
        self.flights = {}
        self.counts = Counter()

    @contextlib.asynccontextmanager
    async def ask(self, request):
        """Leaving this block is how a caller says it no longer needs the answer."""
        if request.body["model"] not in self.routes:
            raise InvalidRequest(f"Unknown model. Known: {', '.join(self.routes)}.")
        self._emit("arrived", request)
        flight, source = self._find_or_start(request)
        self._emit(source, request, flight=flight.request.id)
        flight.readers += 1
        try:
            yield Answer(flight, source, request.deadline)
        finally:
            flight.readers -= 1
            if flight.readers == 0 and not flight.done:
                self._forget(flight)
                flight.task.cancel()
                self._emit("stopped", flight.request)

    def _find_or_start(self, request):
        key = cache_key(request)
        if key:
            if stored := self.cache.get(key, now()):
                return stored, "cache"
            running = self.flights.get(key)
            if running and running.join(request.deadline):
                return running, "joined"
        flight = Flight(request, key)
        if key:
            self.flights[key] = flight
        flight.task = asyncio.create_task(self._fly(flight))
        return flight, "new"

    def _forget(self, flight):
        if self.flights.get(flight.key) is flight:
            del self.flights[flight.key]

    async def _fly(self, flight):
        error = None
        try:
            await flight.run(self._serve(flight))
        except TimeoutError:
            error = DeadlineExceeded("The deadline passed before the answer was complete.")
        except GatewayError as problem:
            error = problem
        except Exception:
            log.exception("request %s", flight.request.id)
            error = GatewayError("Internal error.")
        self._forget(flight)
        flight.finish(error)
        self._emit("finished", flight.request, outcome=error.code if error else "answered", provider=flight.provider)
        if not error and flight.key and flight.provider == self.routes[flight.request.body["model"]][0].name:
            self.cache.put(flight.key, flight, now())

    async def _serve(self, flight):
        """Try providers in order until one starts to answer."""
        failures = {}
        while True:
            lane, permit = self._choose(flight, failures)
            try:
                await self._attempt(lane, permit, flight)
                return
            except MovedOn:
                failures[lane.name] = "stopped answering"
            except ProviderError as problem:
                failures[lane.name] = str(problem)
                self._emit("provider_failed", flight.request, provider=lane.name, reason=str(problem))
                if flight.chunks:
                    raise ProvidersFailed(f"{lane.name} failed in the middle of the answer: {problem}") from None

    def _choose(self, flight, failures):
        """The first provider that is up and can finish in time, with a permit from its breaker."""
        lanes = self.routes[flight.request.body["model"]]
        too_slow, down = [], []
        for lane in lanes if self.policy.fallback else lanes[:1]:
            if lane.name in failures:
                continue
            permit = lane.breaker.enter(now())
            if permit is None:
                down.append(lane.breaker.cooldown_left(now()))
            elif self.policy.deadline_aware and not lane.can_finish(flight.deadline - now()):
                permit.release(now())
                too_slow.append(lane.expected_wait())
            else:
                return lane, permit
        if too_slow:
            raise Overloaded("No provider can finish this before the deadline.", retry_after=min(too_slow))
        if down:
            raise Unavailable("The providers are not answering.", retry_after=min(down))
        raise ProvidersFailed("; ".join(f"{name}: {reason}" for name, reason in failures.items()))

    async def _attempt(self, lane, permit, flight):
        try:
            self._emit("waiting", flight.request, provider=lane.name)
            async with lane.limiter.slot():
                await self._call(lane, permit, flight)
        finally:
            permit.release(now())

    async def _call(self, lane, permit, flight):
        """Record how it went while still holding the slot: a failure may send the next in line elsewhere."""
        started = now()
        flight.attempts.append(lane.name)
        self._emit("sent", flight.request, provider=lane.name)
        try:
            await self._stream(lane.provider, flight)
        except ProviderError:
            if self.policy.breaker:
                permit.failure(now())
            raise
        except asyncio.CancelledError:
            lane.service.observe_unfinished(now() - started, now())
            raise
        permit.success(now())
        lane.service.observe(now() - started, now())

    async def _stream(self, provider, flight):
        limit, late = self.policy.first_token_timeout, "sent nothing in time"
        async with contextlib.aclosing(provider.stream(flight.request.body)) as chunks:
            while True:
                try:
                    async with asyncio.timeout(limit):
                        chunk = await anext(chunks)
                except TimeoutError:
                    raise ProviderError(late) from None
                except StopAsyncIteration:
                    raise ProviderError("ended without finishing") from None
                if not flight.chunks:
                    self._emit("first_text", flight.request, provider=provider.name)
                flight.publish(chunk)
                if chunk.finish_reason:
                    return
                limit, late = self.policy.stall_timeout, "stopped in the middle"

    def _breaker_changed(self, lane, state):
        self._emit("breaker", provider=lane.name, state=state)
        if state == "open":
            lane.limiter.send_waiting_away()

    def _emit(self, kind, request=None, **details):
        self.counts[details.get("outcome", kind)] += 1
        if self.on_event:
            self.on_event({"at": now(), "kind": kind, "id": request.id if request else None, **details})

    def stats(self):
        return {
            "policy": self.policy.name,
            "counts": dict(self.counts),
            "providers": {
                lane.name: {
                    "breaker": lane.breaker.state,
                    "active": lane.limiter.active,
                    "waiting": len(lane.limiter.waiting),
                    "mean_service_seconds": lane.service.mean,
                }
                for lane in self.lanes.values()
            },
        }
