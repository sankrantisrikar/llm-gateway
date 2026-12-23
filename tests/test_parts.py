"""The queue, the breaker and the estimate, each alone."""

import asyncio
import random

import pytest

from gateway.breaker import CLOSED, HALF_OPEN, OPEN, Breaker
from gateway.core import now
from gateway.errors import MovedOn, Overloaded
from gateway.estimate import ServiceTime
from gateway.limiter import Limiter
from sim import clock

# --- queue ---

async def hold(limiter, seconds, log=None, name=None):
    async with limiter.slot():
        if log is not None:
            log.append(name)
        await asyncio.sleep(seconds)


def test_waiting_requests_are_served_in_order():
    async def main():
        limiter, log = Limiter(1, 10), []
        await asyncio.gather(*(hold(limiter, 1, log, n) for n in range(5)))
        return log, now()

    assert clock.run(main()) == ([0, 1, 2, 3, 4], 5)


def test_a_newcomer_cannot_take_a_slot_that_was_handed_to_someone_waiting():
    async def main():
        limiter, log = Limiter(1, 10), []
        await limiter._acquire()
        waiting = asyncio.create_task(hold(limiter, 1, log, "waiting"))
        await asyncio.sleep(0)
        limiter._release()
        newcomer = asyncio.create_task(hold(limiter, 1, log, "newcomer"))
        await asyncio.gather(waiting, newcomer)
        return log

    assert clock.run(main()) == ["waiting", "newcomer"]


def test_a_full_queue_refuses():
    async def main():
        limiter = Limiter(1, 1)
        tasks = [asyncio.create_task(hold(limiter, 1)) for _ in range(3)]
        return await asyncio.gather(*tasks, return_exceptions=True)

    results = clock.run(main())
    assert results[:2] == [None, None] and isinstance(results[2], Overloaded)


def test_a_slot_handed_over_in_the_moment_of_cancellation_is_not_lost():
    async def main():
        limiter = Limiter(1, 10)
        await limiter._acquire()
        waiting = asyncio.create_task(hold(limiter, 1))
        await asyncio.sleep(0)
        limiter._release()  # the slot now belongs to `waiting`, which has not run yet
        waiting.cancel()
        await asyncio.gather(waiting, return_exceptions=True)
        assert limiter.active == 0
        await asyncio.wait_for(hold(limiter, 1), 5)

    clock.run(main())


@pytest.mark.parametrize("seed", range(30))
def test_slots_are_never_exceeded_or_lost_under_random_cancellation(seed):
    rng = random.Random(seed)

    async def main():
        limiter, inside, most = Limiter(3, 100), 0, 0

        async def visit():
            nonlocal inside, most
            async with limiter.slot():
                inside += 1
                most = max(most, inside)
                try:
                    await asyncio.sleep(rng.choice([0, 1, 1, 2]))
                finally:
                    inside -= 1

        tasks = []
        for _ in range(60):
            tasks.append(asyncio.create_task(visit()))
            if rng.random() < 0.4:
                rng.choice(tasks).cancel()
            if rng.random() < 0.05:
                limiter.send_waiting_away()
            await asyncio.sleep(rng.choice([0, 0, 1]))
        await asyncio.gather(*tasks, return_exceptions=True)
        return most, limiter.active, len(limiter.waiting)

    assert clock.run(main()) == (3, 0, 0)


def test_sending_the_waiting_away_leaves_those_being_served():
    async def main():
        limiter = Limiter(1, 10)
        served, waiting = (asyncio.create_task(hold(limiter, 1)) for _ in range(2))
        await asyncio.sleep(0)
        limiter.send_waiting_away()
        return await asyncio.gather(served, waiting, return_exceptions=True)

    served, waiting = clock.run(main())
    assert served is None and isinstance(waiting, MovedOn)


# --- breaker ---

def opened(at=0.0, **options):
    breaker = Breaker(**options)
    for _ in range(5):
        breaker.enter(at).failure(at)
    assert breaker.state == OPEN
    return breaker


def test_opens_at_half_failures_but_not_below():
    breaker = Breaker()
    for ok in (True, True, True, False, False):
        permit = breaker.enter(0)
        permit.success(0) if ok else permit.failure(0)
    assert breaker.state == CLOSED
    breaker.enter(0).failure(0)
    assert breaker.state == OPEN and breaker.enter(0) is None


def test_a_few_failures_are_not_enough():
    breaker = Breaker()
    for _ in range(4):
        breaker.enter(0).failure(0)
    assert breaker.state == CLOSED


def test_old_failures_are_forgotten():
    breaker = Breaker()
    for at in (0, 0, 0, 0, 11):
        breaker.enter(at).failure(at)
    assert breaker.state == CLOSED


def test_half_open_lets_one_probe_through_and_closes_after_three():
    breaker = opened()
    assert breaker.enter(2.9) is None
    for _ in range(3):
        probe = breaker.enter(3)
        assert breaker.state == HALF_OPEN
        assert breaker.enter(3) is None
        probe.success(3)
    assert breaker.state == CLOSED


def test_a_failed_probe_opens_it_again_for_the_whole_cooldown():
    breaker = opened()
    breaker.enter(3).failure(4)
    assert breaker.state == OPEN and breaker.enter(6.9) is None and breaker.enter(7) is not None


def test_a_probe_whose_caller_left_gives_its_place_back():
    breaker = opened()
    breaker.enter(3).release(3)
    assert breaker.state == HALF_OPEN and breaker.probes_passed == 0 and breaker.enter(3) is not None


def test_a_late_failure_from_before_the_outage_ended_is_ignored():
    breaker = Breaker()
    old = breaker.enter(0)
    for _ in range(5):
        breaker.enter(0).failure(0)
    probe = breaker.enter(3)
    old.failure(3)
    assert breaker.state == HALF_OPEN and breaker.enter(3) is None  # the real probe still holds its place
    probe.success(3)
    assert breaker.probes_passed == 1


def test_a_permit_counts_once():
    breaker = Breaker()
    permit = breaker.enter(0)
    permit.success(0)
    permit.failure(0)
    permit.release(0)
    assert [ok for _, ok in breaker.results] == [True]


# --- estimate ---

def test_the_estimate_follows_the_service_time():
    service = ServiceTime()
    for n in range(50):
        service.observe(1.0, n)
    assert service.mean == 1.0 and service.cautious < 1.01
    for n in range(50):
        service.observe(3.0, 50 + n)
    assert 2.9 < service.mean <= 3.0


def test_unfinished_work_only_teaches_when_it_took_longer():
    service = ServiceTime()
    service.observe(1.0, 0)
    service.observe_unfinished(0.2, 1)
    assert service.mean == 1.0
    service.observe_unfinished(5.0, 1)
    assert service.mean == 1.5


def test_one_probe_after_silence_and_its_result_replaces_the_estimate():
    service = ServiceTime(probe_after=5)
    service.observe(10.0, 0)
    assert not service.take_probe(4)
    assert service.take_probe(5)
    assert not service.take_probe(6)
    service.observe(0.5, 6)
    assert service.mean == 0.5
