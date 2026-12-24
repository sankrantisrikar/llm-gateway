"""Shared answers: who may share what, and what happens when someone leaves."""

import asyncio

import pytest

from gateway.cache import Cache, cache_key
from gateway.errors import DeadlineExceeded, GatewayError
from sim import clock

from .helpers import one_model, read, request, two_models


def keys(*requests):
    async def main():
        return [cache_key(make()) for make in requests]

    return clock.run(main())


def test_every_field_that_shapes_the_answer_changes_the_key():
    base = {"temperature": 0}
    changed = [
        lambda: request(**base),
        lambda: request("other", **base),
        lambda: request(tenant="birch", **base),
        lambda: request(**base, max_tokens=5),
        lambda: request(**base, stop=["x"]),
        lambda: request(**base, seed=1),
        lambda: request(**base, top_p=0.5),
        lambda: request(**base, model="large"),
        lambda: request(**base, messages=[{"role": "system", "content": "hello"}]),
    ]
    assert len(set(keys(*changed))) == len(changed)


def test_how_it_is_delivered_does_not_change_the_key():
    one, two, three = keys(lambda: request(temperature=0), lambda: request(temperature=0, stream=True),
                           lambda: request(temperature=0.0, patience=9))
    assert one == two and one is not None
    assert three is not None


def test_sampled_answers_are_never_shared():
    assert keys(lambda: request(), lambda: request(temperature=0.7), lambda: request(seed=1)) == [None] * 3


def test_a_repeat_is_answered_from_the_cache_for_the_same_tenant_only():
    async def main():
        gateway, large = one_model()
        first = await read(gateway, request(temperature=0))
        again = await read(gateway, request(temperature=0))
        other = await read(gateway, request(temperature=0, tenant="birch"))
        assert first[0] == again[0]
        return first[2], again[2], other[2], large.calls

    assert clock.run(main()) == ("new", "cache", "new", 2)


def test_twenty_identical_requests_at_once_cost_one_call_per_tenant():
    async def main():
        gateway, large = one_model(slots=4)
        asked = [read(gateway, request(temperature=0, tenant=t)) for t in ("alder", "birch") for _ in range(20)]
        results = await asyncio.gather(*asked)
        return large.calls, len({text for text, _, _ in results}), [source for *_, source in results].count("joined")

    assert clock.run(main()) == (2, 1, 38)


def test_a_second_choice_answer_is_not_kept():
    async def main():
        gateway, large, _ = two_models()
        large.mode = "errors"
        assert (await read(gateway, request(temperature=0)))[1] == "small"
        large.mode = "ok"
        return (await read(gateway, request(temperature=0)))[1:]

    assert clock.run(main()) == ("large", "new")


def test_a_failure_is_shared_but_not_kept():
    async def main():
        gateway, large = one_model()
        large.mode = "errors"
        asked = [read(gateway, request(temperature=0)) for _ in range(3)]
        failures = await asyncio.gather(*asked, return_exceptions=True)
        assert all(isinstance(f, GatewayError) for f in failures) and large.calls == 1
        large.mode = "ok"
        return (await read(gateway, request(temperature=0)))[2]

    assert clock.run(main()) == "new"


def long_answer(patience=60):
    return request("[200] long", temperature=0, patience=patience)


def test_the_first_reader_can_leave_without_hurting_the_second():
    async def main():
        gateway, large = one_model()
        first = asyncio.create_task(read(gateway, long_answer()))
        await asyncio.sleep(0.5)
        second = asyncio.create_task(read(gateway, long_answer()))
        await asyncio.sleep(0.2)
        first.cancel()
        text, _, source = await second
        return source, len(text.split()), large.calls

    assert clock.run(main()) == ("joined", 200, 1)


def test_the_model_stops_when_the_last_reader_leaves():
    async def main():
        gateway, large = one_model()
        readers = [asyncio.create_task(read(gateway, long_answer())) for _ in range(3)]
        await asyncio.sleep(0.5)
        for reader in readers[:2]:
            reader.cancel()
        await asyncio.sleep(0.2)
        before = large.tokens
        await asyncio.sleep(0.2)
        assert large.tokens > before
        readers[2].cancel()
        await asyncio.sleep(0.01)
        written = large.tokens
        await asyncio.sleep(5)
        assert large.tokens == written < 200
        return (await read(gateway, long_answer()))[2]  # a new request does not join the stopped one

    assert clock.run(main()) == "new"


def test_a_shared_flight_lives_as_long_as_its_most_patient_reader():
    async def main():
        gateway, _ = one_model()
        hurried = asyncio.create_task(read(gateway, long_answer(patience=1)))
        await asyncio.sleep(0.5)
        patient = asyncio.create_task(read(gateway, long_answer(patience=10)))
        with pytest.raises(DeadlineExceeded):
            await hurried
        return len((await patient)[0].split())

    assert clock.run(main()) == 200


def test_the_cache_forgets_by_age_and_by_last_use():
    cache = Cache(size=2, ttl=10)
    cache.put("a", 1, now=0)
    cache.put("b", 2, now=0)
    assert cache.get("a", now=1) == 1
    cache.put("c", 3, now=1)
    assert cache.get("b", now=1) is None and cache.get("a", now=1) == 1
    assert cache.get("a", now=10.1) is None
