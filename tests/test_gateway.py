"""The path of a request, in simulated time."""

import asyncio
import random

import pytest

from gateway.core import Gateway, now
from gateway.errors import (
    DeadlineExceeded,
    GatewayError,
    InvalidRequest,
    Overloaded,
    ProviderError,
    ProvidersFailed,
    Unavailable,
)
from gateway.policy import NO_PROTECTION, POLICIES, SIMPLE_LIMITS
from gateway.request import Chunk
from sim import clock
from sim.model import MODES

from .helpers import one_model, read, request, two_models


class Scripted:
    """A provider that sends the given chunks, or raises the given problem."""

    def __init__(self, name, *script):
        self.name, self.script, self.calls = name, script, 0

    async def stream(self, body):
        self.calls += 1
        for item in self.script:
            if isinstance(item, Exception):
                raise item
            yield item


def scripted(*providers, **options):
    names = [p.name for p in providers]
    return Gateway([(p, 2) for p in providers], {"auto": names}, **options)


GOOD = Scripted("good", Chunk("fine", "stop"))


async def outcome(gateway, asked):
    """(result or error, seconds it took)"""
    start = now()
    try:
        result = await read(gateway, asked)
    except GatewayError as problem:
        result = problem
    return result, now() - start


async def warm_up(gateway, count=8):
    for n in range(count):
        await read(gateway, request(f"warm {n}"))


# --- fallback ---

def test_an_error_before_any_text_is_answered_by_the_next_provider():
    async def main():
        bad, good = Scripted("bad", ProviderError("status 500")), Scripted("good", Chunk("fine", "stop"))
        return await read(scripted(bad, good), request())

    assert clock.run(main()) == ("fine", "good", "new")


def test_an_error_after_text_ends_the_answer_instead_of_mixing_two():
    async def main():
        bad = Scripted("bad", Chunk("The capital is "), ProviderError("connection lost"))
        good = Scripted("good", Chunk("fine", "stop"))
        with pytest.raises(ProvidersFailed, match="middle"):
            await read(scripted(bad, good), request())
        return good.calls

    assert clock.run(main()) == 0


def test_an_answer_without_an_end_is_a_failure():
    async def main():
        with pytest.raises(ProvidersFailed, match="ended without finishing"):
            await read(scripted(Scripted("bad", Chunk("half"))), request())

    clock.run(main())


def test_a_hanging_provider_costs_one_timeout_then_the_next_answers():
    async def main():
        gateway, large, _ = two_models()
        large.mode = "hang"
        (_, provider, _), seconds = await outcome(gateway, request())
        return provider, seconds

    provider, seconds = clock.run(main())
    assert provider == "small" and 1.0 < seconds < 1.5


def test_the_callers_own_mistake_is_not_tried_elsewhere_and_does_not_open_the_breaker():
    async def main():
        picky, good = Scripted("picky", InvalidRequest("too long")), Scripted("good", Chunk("fine", "stop"))
        gateway = scripted(picky, good)
        for _ in range(10):
            with pytest.raises(InvalidRequest):
                await read(gateway, request())
        return good.calls, gateway.lanes["picky"].breaker.state

    assert clock.run(main()) == (0, "closed")


def test_when_everything_fails_the_caller_hears_why():
    async def main():
        gateway = scripted(Scripted("a", ProviderError("status 500")), Scripted("b", ProviderError("status 429")))
        with pytest.raises(ProvidersFailed, match="a: status 500; b: status 429"):
            await read(gateway, request())

    clock.run(main())


def test_a_bug_in_a_provider_ends_the_request_instead_of_hanging_it():
    async def main():
        result, seconds = await outcome(scripted(Scripted("broken", ZeroDivisionError())), request())
        return result.code, seconds

    assert clock.run(main()) == ("internal_error", 0)


# --- breaker in place ---

def test_an_open_breaker_skips_the_provider_and_recovery_brings_it_back():
    async def main():
        gateway, large, _ = two_models(slots=8)
        large.mode = "hang"
        await asyncio.gather(*(read(gateway, request(f"q{n}")) for n in range(8)))
        assert gateway.lanes["large"].breaker.state == "open"
        calls = large.calls
        (_, provider, _), seconds = await outcome(gateway, request("next"))
        assert provider == "small" and seconds < 0.5 and large.calls == calls
        large.mode = "ok"
        await asyncio.sleep(3)
        return [(await read(gateway, request(f"after {n}")))[1] for n in range(4)], gateway.lanes["large"].breaker.state

    assert clock.run(main()) == (["large"] * 4, "closed")


def test_requests_waiting_for_a_broken_provider_move_when_the_breaker_opens():
    async def main():
        gateway, large, _ = two_models(slots=5)
        large.mode = "hang"
        results = await asyncio.gather(*(outcome(gateway, request(f"q{n}", patience=3)) for n in range(15)))
        assert large.calls == 5 + 4  # four more got a slot before the fifth failure opened the breaker
        return [(result[1], round(seconds, 1)) for result, seconds in results]

    results = clock.run(main())
    assert all(provider == "small" for provider, _ in results)
    assert sum(seconds < 2 for _, seconds in results) == 11  # only those four paid for a second timeout


def test_when_all_breakers_are_open_the_refusal_is_immediate_and_says_when_to_return():
    async def main():
        gateway, large = one_model(slots=5)
        large.mode = "errors"
        for n in range(5):
            await outcome(gateway, request(f"q{n}"))
        result, seconds = await outcome(gateway, request("next"))
        return type(result), result.retry_after, seconds

    assert clock.run(main()) == (Unavailable, 3.0, 0)


# --- deadlines ---

def test_a_request_nobody_can_finish_is_refused_at_once():
    async def main():
        gateway, large = one_model()
        await warm_up(gateway)
        calls = large.calls
        result, seconds = await outcome(gateway, request(patience=0.05))
        return type(result), seconds, large.calls - calls

    assert clock.run(main()) == (Overloaded, 0, 0)


def test_a_tight_deadline_goes_to_the_faster_model_and_a_loose_one_to_the_better():
    async def main():
        gateway, large, _ = two_models()
        await warm_up(gateway)
        large.mode = "errors"
        await warm_up(gateway, 4)
        large.mode = "ok"
        _, tight, _ = await read(gateway, request("tight", patience=0.5))
        _, loose, _ = await read(gateway, request("loose", patience=3))
        return tight, loose

    assert clock.run(main()) == ("small", "large")


def test_the_queue_is_as_long_as_the_deadline_allows():
    async def admitted(patience):
        gateway, _ = one_model(slots=2)
        await warm_up(gateway, 20)
        results = await asyncio.gather(*(outcome(gateway, request(f"q{n}", patience=patience)) for n in range(100)))
        late = sum(isinstance(result, DeadlineExceeded) for result, _ in results)
        assert late <= 2  # those who would not make it were refused at once
        return sum(isinstance(result, tuple) for result, _ in results)

    short, long = clock.run(admitted(2)), clock.run(admitted(8))
    assert 3 <= short <= 8 and 25 <= long <= 33


def test_no_caller_waits_past_the_deadline():
    async def main(policy):
        gateway, large = one_model(policy=policy)
        large.mode = "hang"
        result, seconds = await outcome(gateway, request(patience=0.7))
        return type(result), round(seconds, 6)

    for policy in POLICIES.values():
        assert clock.run(main(policy)) == (DeadlineExceeded, 0.7)


def test_a_slow_spell_does_not_lock_the_provider_out_for_good():
    async def main():
        gateway, large = one_model()
        await warm_up(gateway)
        large.mode = "slow"
        for n in range(20):
            await outcome(gateway, request(f"slow {n}"))
        assert isinstance((await outcome(gateway, request("refused")))[0], Overloaded)
        large.mode = "ok"
        await asyncio.sleep(5)
        await read(gateway, request("probe"))
        results = await asyncio.gather(*(outcome(gateway, request(f"after {n}")) for n in range(2)))
        return [isinstance(result, tuple) for result, _ in results]

    assert clock.run(main()) == [True, True]


# --- cancellation ---

def test_when_the_caller_leaves_the_model_stops_and_the_slot_is_free():
    async def main():
        gateway, large = one_model(slots=1)
        asked = asyncio.create_task(read(gateway, request("[400] long answer", patience=60)))
        await asyncio.sleep(0.5)
        asked.cancel()
        await asyncio.gather(asked, return_exceptions=True)
        await asyncio.sleep(0)
        written = large.tokens
        assert 0 < written < 100 and gateway.lanes["large"].limiter.active == 0
        await asyncio.sleep(10)
        return large.tokens - written, gateway.lanes["large"].breaker.state

    assert clock.run(main()) == (0, "closed")


def test_leaving_while_waiting_never_reaches_the_model():
    async def main():
        gateway, large = one_model(slots=1)
        first = asyncio.create_task(read(gateway, request("first")))
        second = asyncio.create_task(read(gateway, request("second")))
        await asyncio.sleep(0.1)
        second.cancel()
        await first
        await asyncio.sleep(5)
        return large.calls, len(gateway.lanes["large"].limiter.waiting)

    assert clock.run(main()) == (1, 0)


# --- the baselines are what they claim to be ---

def test_no_protection_forwards_everything_to_the_first_provider_only():
    async def main():
        gateway, large, small = two_models(policy=NO_PROTECTION)
        await asyncio.gather(*(outcome(gateway, request(f"q{n}")) for n in range(50)))
        return large.calls, small.calls

    assert clock.run(main()) == (50, 0)


def test_simple_limits_refuse_beyond_a_fixed_queue_and_do_fall_back():
    async def main():
        gateway, large, small = two_models(policy=SIMPLE_LIMITS)
        results = await asyncio.gather(*(outcome(gateway, request(f"q{n}", patience=9)) for n in range(50)))
        refused = sum(isinstance(result, Overloaded) for result, _ in results)
        large.mode = "errors"
        return refused, (await read(gateway, request("later")))[1]

    assert clock.run(main()) == (50 - 2 - 4, "small")


# --- everything at once ---

@pytest.mark.parametrize("seed", range(60))
def test_random_faults_and_departures_leave_nothing_behind(seed):
    """Whatever happens: nobody waits past the deadline, no model gets more than its slots, no slot is lost."""
    rng = random.Random(seed)

    async def main():
        gateway, large, small = two_models(slots=3)
        most = 0

        async def one(n):
            fields = {"temperature": 0} if rng.random() < 0.5 else {}
            asked = request(f"q{rng.randint(0, 5)}", patience=rng.choice([0.3, 1, 2, 4]), **fields)
            result, _ = await outcome(gateway, asked)
            assert now() <= asked.deadline + 1e-6
            return result

        tasks = []
        for n in range(150):
            tasks.append(asyncio.create_task(one(n)))
            if rng.random() < 0.2:
                rng.choice(tasks).cancel()
            if rng.random() < 0.05:
                rng.choice([large, small]).mode = rng.choice(MODES)
            await asyncio.sleep(rng.expovariate(12))
            most = max(most, *(lane.limiter.active for lane in gateway.lanes.values()))
        results = await asyncio.gather(*tasks, return_exceptions=True)
        assert not [r for r in results if isinstance(r, Exception) and not isinstance(r, GatewayError)]
        assert not [r for r in results if isinstance(r, GatewayError) and r.code == "internal_error"]
        await asyncio.sleep(1)
        assert most <= 3 and gateway.flights == {}
        assert [(lane.limiter.active, len(lane.limiter.waiting)) for lane in gateway.lanes.values()] == [(0, 0)] * 2
        assert len(asyncio.all_tasks()) == 1
        large.mode = small.mode = "ok"
        await asyncio.sleep(10)
        for n in range(4):
            await read(gateway, request(f"finally {n}"))

    clock.run(main())
