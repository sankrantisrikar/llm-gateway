"""The HTTP side: OpenAI's chat completions, with a deadline."""

import contextlib
import json
import math
import time

from aiohttp import web

from .core import now
from .errors import GatewayError, InvalidRequest, UnknownKey
from .request import Request, check_body

GATEWAY = web.AppKey("gateway", object)
KEYS = web.AppKey("keys", dict)
DEFAULT_DEADLINE = web.AppKey("default_deadline", float)
MAX_DEADLINE_MS = 600_000


def make_app(gateway, keys, default_deadline=10.0):
    """`keys` maps an API key to its tenant."""
    app = web.Application(client_max_size=1_000_000)
    app[GATEWAY], app[KEYS], app[DEFAULT_DEADLINE] = gateway, keys, default_deadline
    app.router.add_post("/v1/chat/completions", chat)
    app.router.add_get("/stats", lambda request: web.json_response(gateway.stats()))
    app.router.add_get("/health", lambda request: web.json_response({"status": "ok"}))
    return app


async def start(app, port, host="127.0.0.1"):
    """Listening when this returns. A client that disconnects cancels its handler, which stops the model."""
    runner = web.AppRunner(app, handler_cancellation=True, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, host, port, backlog=1024)
    await site.start()
    return runner, runner.addresses[0][1]


async def chat(http_request):
    try:
        request = await _read(http_request)
        async with (
            http_request.app[GATEWAY].ask(request) as answer,
            contextlib.aclosing(answer.chunks()) as chunks,
        ):
            # Wait for the first text before answering, so a failure until then can still be a proper HTTP status.
            first = await anext(chunks)
            head = {"X-Provider": answer.flight.provider, "X-Answer": answer.source,
                    "X-Attempts": ",".join(answer.flight.attempts)}
            if request.body.get("stream"):
                return await _send_stream(http_request, request, first, chunks, head)
            parts = [first] + [chunk async for chunk in chunks]
        return web.json_response(_whole(request, parts), headers=head)
    except GatewayError as problem:
        return _problem_response(problem)


async def _read(http_request):
    arrived = now()
    tenant = http_request.app[KEYS].get(http_request.headers.get("Authorization", "").removeprefix("Bearer "))
    if tenant is None:
        raise UnknownKey("Send a known API key as a bearer token.")
    try:
        body = json.loads(await http_request.text())
    except (ValueError, RecursionError):
        raise InvalidRequest("The body is not valid JSON.") from None
    return Request(tenant, check_body(body), arrived + _deadline(http_request))


def _deadline(http_request):
    text = http_request.headers.get("X-Deadline-Ms")
    if text is None:
        return http_request.app[DEFAULT_DEADLINE]
    if not (text.isascii() and text.isdigit() and len(text) < 10 and 1 <= int(text) <= MAX_DEADLINE_MS):
        raise InvalidRequest(f"X-Deadline-Ms must be a whole number from 1 to {MAX_DEADLINE_MS}.")
    return int(text) / 1000


async def _send_stream(http_request, request, first, chunks, head):
    response = web.StreamResponse(headers={"Content-Type": "text/event-stream", "Cache-Control": "no-cache", **head})
    await response.prepare(http_request)
    try:
        await _send(response, _part(request, first))
        async for chunk in chunks:
            await _send(response, _part(request, chunk))
        await response.write(b"data: [DONE]\n\n")
    except GatewayError as problem:  # too late for a status code
        await _send(response, _problem(problem))
    except ConnectionError:
        pass  # the caller left; leaving the `ask` block stops the model
    return response


async def _send(response, data):
    await response.write(f"data: {json.dumps(data)}\n\n".encode())


def _envelope(request, kind, choice):
    return {"id": f"chatcmpl-{request.id}", "object": kind, "created": int(time.time()),
            "model": request.body["model"], "choices": [{"index": 0, **choice}]}


def _part(request, chunk):
    delta = {"role": "assistant", "content": chunk.text}
    return _envelope(request, "chat.completion.chunk", {"delta": delta, "finish_reason": chunk.finish_reason})


def _whole(request, parts):
    message = {"role": "assistant", "content": "".join(part.text for part in parts)}
    return _envelope(request, "chat.completion", {"message": message, "finish_reason": parts[-1].finish_reason})


def _problem(problem):
    return {"error": {"message": str(problem), "type": problem.code, "code": problem.code}}


def _problem_response(problem):
    headers = {} if problem.retry_after is None else {"Retry-After": str(max(1, math.ceil(problem.retry_after)))}
    return web.json_response(_problem(problem), status=problem.status, headers=headers)
