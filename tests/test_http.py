"""Over real sockets and in real time: the official OpenAI client, a pretend model server, and rude callers."""

import asyncio
import contextlib
import json

import aiohttp
import openai
import pytest
from aiohttp import web

from gateway.core import Gateway
from gateway.openai import OpenAIProvider
from gateway.server import make_app, start
from sim.model import MockModel
from sim.server import make_app as make_model_app

from .helpers import body

KEYS = {"key-alder": "alder", "key-birch": "birch"}


@contextlib.asynccontextmanager
async def running(*models, slots=2):
    """Each model behind its own HTTP server, and the gateway in front of them."""
    runners, providers = [], []
    try:
        for model in models:
            app = make_model_app(model) if isinstance(model, MockModel) else model
            runner, port = await start(app, 0)
            runners.append(runner)
            providers.append((OpenAIProvider(f"p{len(providers)}", f"http://127.0.0.1:{port}/v1", "m"), slots))
        gateway = Gateway(providers, {"auto": [p.name for p, _ in providers]})
        runner, port = await start(make_app(gateway, KEYS, default_deadline=5), 0)
        runners.insert(0, runner)
        async with aiohttp.ClientSession(f"http://127.0.0.1:{port}") as http:
            yield gateway, http, port
    finally:
        for provider, _ in providers:
            await provider.close()
        for runner in runners:
            await runner.cleanup()


def fast(name="fast", **options):
    return MockModel(name, 2, first_token=0.01, per_token=0.001, **options)


def post(http, key="key-alder", headers=None, **fields):
    headers = {"Authorization": f"Bearer {key}", **(headers or {})}
    return http.post("/v1/chat/completions", json=body(**fields), headers=headers)


def test_the_official_client_works_whole_and_streamed():
    async def main():
        async with running(fast()) as (_, _, port):
            client = openai.AsyncOpenAI(base_url=f"http://127.0.0.1:{port}/v1", api_key="key-alder", max_retries=0)
            ask = body("[30] hello")
            whole = await client.chat.completions.create(**ask)
            parts = [part async for part in await client.chat.completions.create(**ask, stream=True)]
            await client.close()
            return whole, parts

    whole, parts = asyncio.run(main())
    assert len(whole.choices[0].message.content.split()) == 30 and whole.choices[0].finish_reason == "stop"
    assert len(parts) == 6 and parts[-1].choices[0].finish_reason == "stop"
    assert "".join(p.choices[0].delta.content for p in parts) == whole.choices[0].message.content


@pytest.mark.parametrize("stream", [True, False])
def test_a_caller_who_hangs_up_stops_the_model(stream):
    async def main():
        model = MockModel("slow", 1, first_token=0.02, per_token=0.004)
        async with running(model, slots=1) as (gateway, http, _):
            response = asyncio.create_task(post(http, question="[2000] very long", stream=stream, max_tokens=4000))
            await asyncio.sleep(0.4)
            if stream:
                (await response).close()
            else:
                response.cancel()
                await asyncio.gather(response, return_exceptions=True)
            await asyncio.sleep(0.3)
            written = model.tokens
            await asyncio.sleep(0.4)
            return written, model.tokens, gateway.lanes["p0"].limiter.active, model.slots.locked()

    written, later, active, busy = asyncio.run(main())
    assert 0 < written < 1000 and later == written and active == 0 and not busy


def test_fallback_and_its_headers():
    async def main():
        broken = fast()
        broken.mode = "errors"
        async with running(broken, fast()) as (_, http, _), post(http) as response:
            return response.status, response.headers["X-Provider"], response.headers["X-Attempts"]

    assert asyncio.run(main()) == (200, "p1", "p0,p1")


def test_a_dead_port_is_a_failed_provider():
    async def main():
        async with running(fast(), fast()) as (gateway, http, _):
            gateway.lanes["p0"].provider.url = "http://127.0.0.1:9/v1/chat/completions"
            async with post(http) as response:
                return response.status, response.headers["X-Provider"]

    assert asyncio.run(main()) == (200, "p1")


def test_a_failure_in_the_middle_of_a_stream_is_an_error_event_without_done():
    async def main():
        model = MockModel("dies", 1, first_token=0.01, per_token=0.01)
        async with running(model, fast()) as (_, http, _), post(http, question="[200] x", stream=True) as response:
            await response.content.readline()
            model.mode = "errors"
            rest = (await response.read()).decode()
            return response.status, rest

    status, rest = asyncio.run(main())
    assert status == 200 and "providers_failed" in rest and "[DONE]" not in rest


def test_refusals_have_the_right_status():
    async def main():
        model = MockModel("m", 2)
        async with running(model) as (_, http, _):
            seen = []
            async with post(http, headers={"X-Deadline-Ms": "50"}) as response:
                seen.append((response.status, (await response.json())["error"]["code"]))
            for n in range(6):
                async with post(http, question=f"[20] {n}") as response:
                    assert response.status == 200
            async with post(http, headers={"X-Deadline-Ms": "50"}) as response:
                code = (await response.json())["error"]["code"]
                seen.append((response.status, code, response.headers["Retry-After"]))
            model.mode = "errors"
            async with post(http) as response:
                seen.append((response.status, (await response.json())["error"]["code"]))
            return seen

    assert asyncio.run(main()) == [
        (504, "deadline_exceeded"), (503, "overloaded", "1"), (502, "providers_failed")]


def test_bad_requests_are_refused_before_any_model_sees_them():
    message = [{"role": "user", "content": "hi"}]
    good = {"model": "auto", "messages": message}
    bad = [
        "{", "[]", "null", "[" * 100_000, json.dumps({"model": "auto"}), json.dumps({**good, "model": "nope"}),
        json.dumps({**good, "model": ["auto"]}), json.dumps({**good, "messages": []}),
        json.dumps({**good, "messages": [{"role": "tool", "content": "x"}]}),
        json.dumps({**good, "messages": [{"role": "user", "content": [{"type": "text"}]}]}),
        json.dumps({**good, "temperature": True}), json.dumps({**good, "temperature": 9}),
        '{"model": "auto", "messages": [{"role": "user", "content": "x"}], "temperature": NaN}',
        json.dumps({**good, "max_tokens": 0}), json.dumps({**good, "max_tokens": 1e9}),
        json.dumps({**good, "tools": []}), json.dumps({**good, "n": 2}), json.dumps({**good, "stop": [""]}),
    ]
    deadlines = ["0", "-5", "abc", "1.5", "", "9999999", "0000000000001", "²"]

    async def main():
        model = fast()
        async with running(model) as (_, http, _):
            head = {"Authorization": "Bearer key-alder"}
            seen = []
            for data in bad:
                async with http.post("/v1/chat/completions", data=data, headers=head) as response:
                    seen.append((data[:60], response.status))
            for deadline in deadlines:
                async with post(http, headers={"X-Deadline-Ms": deadline}) as response:
                    seen.append((deadline, response.status))
            for key in ("", "wrong", "alder"):
                async with post(http, key=key) as response:
                    assert response.status == 401
            return [s for s in seen if s[1] != 400], model.calls

    assert asyncio.run(main()) == ([], 0)


def test_tenants_come_from_the_key_and_do_not_share_answers():
    async def main():
        model = fast()
        async with running(model) as (_, http, _):
            sources = []
            for key in ("key-alder", "key-alder", "key-birch"):
                async with post(http, key=key, temperature=0) as response:
                    sources.append(response.headers["X-Answer"])
            return sources, model.calls

    assert asyncio.run(main()) == (["new", "cache", "new"], 2)


@pytest.mark.parametrize("line", ["data: {", "data: {}", 'data: {"choices": []}', "data: 5",
                                  'data: {"choices": [{"delta": null}]}', "data: [DONE]"])
def test_a_provider_that_talks_nonsense_is_a_failed_provider(line):
    async def nonsense(request):
        return web.Response(text=f"{line}\n\n", content_type="text/event-stream")

    async def main():
        app = web.Application()
        app.router.add_post("/v1/chat/completions", nonsense)
        async with running(app, fast()) as (_, http, _), post(http) as response:
            return response.status, response.headers["X-Provider"]

    assert asyncio.run(main()) == (200, "p1")


def test_a_provider_that_blames_the_request_is_believed():
    async def picky(request):
        return web.Response(status=400, text="internal detail")

    async def main():
        app = web.Application()
        app.router.add_post("/v1/chat/completions", picky)
        async with running(app, fast()) as (_, http, _), post(http) as response:
            return response.status, await response.text()

    status, text = asyncio.run(main())
    assert status == 400 and "internal detail" not in text
