"""Pretend users: requests on a schedule, and what each of them experienced."""

import asyncio
import contextlib
import random
from dataclasses import dataclass

from gateway.core import now
from gateway.errors import GatewayError
from gateway.request import Request, check_body


@dataclass(frozen=True)
class Arrival:
    at: float
    question: str
    patience: float


@dataclass(frozen=True)
class Experience:
    at: float  # when the request was due, in seconds from the start
    outcome: str  # answered, late, refused or failed
    seconds: float  # from when it was due to the last text, or to giving up
    provider: str | None = None


OUTCOMES = {"overloaded": "refused", "unavailable": "refused", "deadline_exceeded": "late",
            "providers_failed": "failed"}


def schedule(rate, seconds, seed, patience=(2.0,)):
    """Random arrivals at an average rate (a Poisson process), fixed before the run. This is what makes it open-loop."""
    rng = random.Random(seed)
    arrivals, at = [], rng.expovariate(rate)
    while at < seconds:
        # Whole microseconds: the last digits of a logarithm differ between operating systems.
        arrivals.append(Arrival(round(at, 6), f"question {seed}-{len(arrivals)}", rng.choice(patience)))
        at += rng.expovariate(rate)
    return arrivals


async def ask(gateway, arrival, start, tenant="alder", route="auto"):
    """One user. The clock runs from the scheduled arrival, even if this computer was late to send."""
    due = start + arrival.at
    body = check_body({"model": route, "messages": [{"role": "user", "content": arrival.question}]})
    request = Request(tenant, body, due + arrival.patience)
    provider = None
    try:
        async with gateway.ask(request) as answer, contextlib.aclosing(answer.chunks()) as chunks:
            async for _ in chunks:
                provider = answer.flight.provider
        outcome = "answered"
    except GatewayError as problem:
        outcome = OUTCOMES[problem.code]
    return Experience(arrival.at, outcome, now() - due, provider)


async def open_loop(gateway, arrivals):
    """Send every request at its time, whether or not earlier ones have finished."""
    start = now()
    async with asyncio.TaskGroup() as group:
        tasks = []
        for arrival in arrivals:
            await asyncio.sleep(start + arrival.at - now())
            tasks.append(group.create_task(ask(gateway, arrival, start)))
    return [task.result() for task in tasks]


async def closed_loop(gateway, users, seconds, seed, patience=2.0):
    """A fixed number of users who each wait for an answer before asking again."""
    start = now()

    async def one_user(number):
        seen = []
        while now() - start < seconds:
            arrival = Arrival(now() - start, f"question {seed}-{number}-{len(seen)}", patience)
            seen.append(await ask(gateway, arrival, start))
        return seen

    results = await asyncio.gather(*(one_user(number) for number in range(users)))
    return sorted((e for seen in results for e in seen), key=lambda e: e.at)
