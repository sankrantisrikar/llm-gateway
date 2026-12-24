"""The pretend model behind real HTTP, in the format llama.cpp and OpenAI use. python -m sim.server large"""

import argparse
import asyncio
import json

from aiohttp import web

from gateway.errors import ProviderError

from .model import MODES, MockModel

SPEEDS = {"large": {"first_token": 0.1, "per_token": 0.008}, "small": {"first_token": 0.05, "per_token": 0.004},
          "instant": {"first_token": 0.0, "per_token": 0.0}}


def make_app(model):
    async def chat(request):
        response = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        chunks = model.stream(await request.json())
        try:
            async for chunk in chunks:
                if not response.prepared:
                    await response.prepare(request)
                choice = {"index": 0, "delta": {"content": chunk.text}, "finish_reason": chunk.finish_reason}
                await response.write(f"data: {json.dumps({"choices": [choice]})}\n\n".encode())
            await response.write(b"data: [DONE]\n\n")
        except ProviderError:
            if not response.prepared:
                return web.Response(status=500, text="simulated fault")
            request.transport.close()
        finally:
            await chunks.aclose()
        return response

    async def fault(request):
        mode = (await request.json())["mode"]
        if mode not in MODES:
            return web.Response(status=400, text=f"one of {', '.join(MODES)}")
        model.mode = mode
        return web.json_response({"mode": mode})

    async def work(request):
        return web.json_response({"calls": model.calls, "tokens": model.tokens})

    app = web.Application()
    app.router.add_post("/v1/chat/completions", chat)
    app.router.add_post("/fault", fault)
    app.router.add_get("/work", work)
    return app


async def main():
    from gateway.server import start

    parser = argparse.ArgumentParser(prog="sim.server", description=__doc__)
    parser.add_argument("name", choices=SPEEDS)
    parser.add_argument("--slots", type=int, default=8)
    parser.add_argument("--port", type=int, default=0, help="0 picks a free port")
    args = parser.parse_args()
    runner, port = await start(make_app(MockModel(args.name, args.slots, **SPEEDS[args.name])), args.port)
    print(f"http://127.0.0.1:{port}/v1", flush=True)
    try:
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
