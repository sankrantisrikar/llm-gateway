"""The same traffic over real HTTP and in real time, next to its simulation. The models are still pretend ones.

Models, gateway and users are separate processes. python -m bench.over_http takes about 9 minutes.
"""

import asyncio
import json
import statistics
import time
import urllib.request

import aiohttp

from gateway.policy import POLICIES
from sim import clock, users

from .http_users import HEADERS, open_loop
from .machine import about
from .process import gateway, program
from .simulate import CAPACITY, RESULTS, SLOTS, Scenario, _traffic
from .summary import describe

SEEDS = (200, 201)
SECONDS = 26
FAULT = (8, 17)
SCENARIOS = {"load-0.8": Scenario(0.8), "load-2.0": Scenario(2.0),
             "outage-hang": Scenario(0.75, fault="hang", two_providers=True)}


def set_fault(url, mode):
    data = json.dumps({"mode": mode}).encode()
    request = urllib.request.Request(url.removesuffix("/v1") + "/fault", data, {"Content-Type": "application/json"})
    urllib.request.urlopen(request, timeout=5).close()


async def real_run(scenario, url, large, seed):
    async def break_and_repair():
        await asyncio.sleep(FAULT[0])
        await asyncio.to_thread(set_fault, large, scenario.fault)
        await asyncio.sleep(FAULT[1] - FAULT[0])
        await asyncio.to_thread(set_fault, large, "ok")

    breaking = asyncio.create_task(break_and_repair()) if scenario.fault else None
    arrivals = users.schedule(scenario.load * CAPACITY, SECONDS, seed, scenario.patience)
    seen, worst = await open_loop(url, arrivals)
    if breaking:
        await breaking
    return [experience for experience, _ in seen], worst


def compare(scenario, policy, lateness):
    real, simulated = [], []
    for seed in SEEDS:
        with program("sim.server", "large") as large, program("sim.server", "small") as small:
            models = {"large": (large, SLOTS), "small": (small, SLOTS)}
            if not scenario.two_providers:
                del models["small"]
            with gateway(models, policy.name) as url:
                seen, worst = asyncio.run(real_run(scenario, url, large, seed))
        real.append(seen)
        lateness.append(worst)
        simulated.append(clock.run(_traffic(scenario, policy, seed, SECONDS, FAULT)))
    return {"real": describe(real, SECONDS), "simulated": describe(simulated, SECONDS)}


async def overhead(direct, through, rounds=400):
    """One request at a time to a model that takes no time, alternating between the two paths."""
    body = {"model": "auto", "messages": [{"role": "user", "content": "[1] hi"}], "max_tokens": 1}
    times = {direct: [], through: []}
    async with aiohttp.ClientSession() as http:
        for _ in range(rounds):
            for url, seen in times.items():
                start = time.perf_counter()
                async with http.post(f"{url}/chat/completions", json=body, headers=HEADERS) as response:
                    await response.read()
                    assert response.status == 200
                seen.append(1000 * (time.perf_counter() - start))
    return {"rounds": rounds, "direct_ms_p50": round(statistics.median(times[direct]), 3),
            "through_gateway_ms_p50": round(statistics.median(times[through]), 3),
            "through_gateway_ms_p95": round(statistics.quantiles(times[through], n=20)[-1], 3)}


def main():
    result = {"about": about(), "simulated_models": True, "seeds": SEEDS, "seconds_per_run": SECONDS,
              "fault_from_to": FAULT, "scenarios": {}}
    lateness = []
    for name, scenario in SCENARIOS.items():
        for policy in POLICIES.values():
            row = compare(scenario, policy, lateness)
            result["scenarios"].setdefault(name, {})[policy.name] = row
            print(name, policy.name, {kind: cell["in_time"] for kind, cell in row.items()}, flush=True)
    result["worst_sending_delay_ms"] = round(1000 * max(lateness), 1)
    with program("sim.server", "instant") as model, gateway({"m": (model, SLOTS)}) as url:
        result["overhead"] = asyncio.run(overhead(model, url))
    print(result["overhead"])
    (RESULTS / "http.json").write_text(json.dumps(result, indent=1) + "\n")


if __name__ == "__main__":
    main()
