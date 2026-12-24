"""Serves the page and runs the demo behind it. The same process also answers /v1/chat/completions."""

import json
import uuid
from collections import OrderedDict
from pathlib import Path

from aiohttp import web

from gateway.core import Gateway
from gateway.server import make_app as make_gateway_app
from sim.model import MockModel

from .session import STEPS, Session

PAGE = Path(__file__).parent.parent / "docs" / "demo"
MAX_SESSIONS = 20


def make_app():
    large, small = MockModel("large", 8), MockModel("small", 8, first_token=0.05, per_token=0.004)
    gateway = Gateway([(large, 8), (small, 8)], {"auto": ["large", "small"]})
    app = make_gateway_app(gateway, {"demo-alder": "alder", "demo-birch": "birch"})
    sessions = OrderedDict()

    async def new_session(request):
        name = uuid.uuid4().hex
        sessions[name] = Session()
        if len(sessions) > MAX_SESSIONS:
            sessions.popitem(last=False)
        return web.json_response({"session": name})

    async def step(request):
        session = sessions.get(request.match_info["session"])
        number = int(request.match_info["number"])
        if session is None:
            return web.Response(status=404, text="This demo is over. Reload the page.")
        if number != session.next_step or number > STEPS:
            return web.Response(status=409, text=f"The next step is {session.next_step}.")
        response = web.StreamResponse(headers={"Content-Type": "application/x-ndjson", "Cache-Control": "no-store"})
        await response.prepare(request)
        async for event in session.play(number):
            await response.write(json.dumps(event).encode() + b"\n")
        return response

    async def index(request):
        if not request.path.endswith("/"):
            raise web.HTTPFound("/demo/")
        return web.FileResponse(PAGE / "index.html")

    async def mode(request):
        return web.json_response({"live": True})

    app.router.add_get("/demo/mode.json", mode)
    app.router.add_post("/demo/api/session", new_session)
    app.router.add_post("/demo/api/session/{session}/step/{number:[0-9]}", step)
    app.router.add_get("/", index)
    app.router.add_get("/demo", index)
    app.router.add_get("/demo/", index)
    app.router.add_static("/demo/", PAGE)
    return app
