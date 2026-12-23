"""Does hanging up on the gateway stop a real model? Asks llama.cpp itself whether it is still working.

python -m bench.hang_up --server PATH/llama-server --models DIR
"""

import argparse
import asyncio
import json
import time
from pathlib import Path

import aiohttp

from .http_users import HEADERS
from .machine import about
from .process import gateway
from .routing import MODELS, llama
from .simulate import RESULTS

ROUNDS = 10
BODY = {"model": "auto", "stream": True, "max_tokens": 700, "temperature": 0.7,
        "messages": [{"role": "user", "content": "Write a very long story about a lighthouse keeper."}]}


async def busy(http, model):
    async with http.get(f"{model.removesuffix('/v1')}/slots") as response:
        return any(slot["is_processing"] for slot in await response.json())


async def seconds_until_idle(http, model):
    start = time.monotonic()
    while await busy(http, model):  # noqa: ASYNC110 (another program: it can only be asked)
        await asyncio.sleep(0.01)
    return round(time.monotonic() - start, 3)


async def ask(http, url, leave_after=None):
    """Read the answer to the end, or leave after some seconds."""
    headers = {**HEADERS, "X-Deadline-Ms": "60000"}
    async with http.post(f"{url}/chat/completions", json=BODY, headers=headers) as response:
        assert response.status == 200
        try:
            async with asyncio.timeout(leave_after):
                await response.read()
        except TimeoutError:
            response.close()


async def measure(url, model):
    async with aiohttp.ClientSession() as http:
        start = time.monotonic()
        await ask(http, url)
        whole = round(time.monotonic() - start, 2)
        idle_after = []
        for _ in range(ROUNDS):
            await ask(http, url, leave_after=1.0)
            idle_after.append(await seconds_until_idle(http, model))
    return {"seconds_for_the_whole_answer": whole, "left_after_seconds": 1.0, "model_idle_after_leaving": idle_after}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--server", required=True)
    parser.add_argument("--models", type=Path, required=True)
    args = parser.parse_args()
    facts = about()
    with llama(args.server, args.models / MODELS["large"][0]) as model, gateway({"large": (model, 2)}) as url:
        result = {"about": facts, **asyncio.run(measure(url, model))}
    (RESULTS / "hang-up.json").write_text(json.dumps(result, indent=1) + "\n")
    print(result)


if __name__ == "__main__":
    main()
