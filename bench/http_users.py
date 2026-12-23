"""The same open-loop users as in sim/users.py, over HTTP."""

import asyncio
import time

import aiohttp

from sim.users import OUTCOMES, Experience

HEADERS = {"Authorization": "Bearer bench"}


async def ask(http, url, arrival, start, extra=None):
    """One user, who hangs up when their patience ends. The clock runs from the scheduled arrival."""
    due = start + arrival.at
    left = due + arrival.patience - time.monotonic()
    body = {"model": "auto", "messages": [{"role": "user", "content": arrival.question}], **(extra or {})}
    provider = text = None
    try:
        async with asyncio.timeout(left), http.post(
            f"{url}/chat/completions", json=body, headers={**HEADERS, "X-Deadline-Ms": str(max(1, int(left * 1000)))}
        ) as response:
            answer = await response.json()
            if response.status == 200:
                outcome, provider = "answered", response.headers["X-Provider"]
                text = answer["choices"][0]["message"]["content"]
            else:
                outcome = OUTCOMES[answer["error"]["code"]]
    except TimeoutError:
        outcome = "late"
    return Experience(arrival.at, outcome, time.monotonic() - due, provider), text


async def open_loop(url, arrivals, extra=None):
    """Returns each (experience, answer), and how late this computer was in sending, at worst."""
    async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(limit=0)) as http:
        start, worst = time.monotonic() + 0.2, 0.0
        tasks = []
        for arrival in arrivals:
            await asyncio.sleep(max(0, start + arrival.at - time.monotonic()))
            worst = max(worst, time.monotonic() - start - arrival.at)
            tasks.append(asyncio.create_task(ask(http, url, arrival, start, extra)))
        return await asyncio.gather(*tasks), worst
