"""Overload and outages in simulated time. The gateway code is real; the models, users and clock are not.

python -m bench.simulate            all runs, about 2 minutes, writes results/simulation.json
"""

import argparse
import asyncio
import json
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path

from gateway.core import Gateway
from gateway.policy import FULL, NO_PROTECTION, POLICIES, SIMPLE_LIMITS, Policy
from sim import clock, users
from sim.model import MockModel

from .machine import about
from .summary import describe, paired

RESULTS = Path(__file__).parent.parent / "results"
SEEDS = range(100, 120)
SECONDS = 60
SLOTS = 8
CAPACITY = 16.0  # requests per second: 8 slots / 0.5 s for an average answer from the large model
FAULT = (20, 40)  # when an outage starts and ends


@dataclass(frozen=True)
class Scenario:
    load: float  # arrivals as a share of CAPACITY
    fault: str | None = None
    slow_factor: float = 5
    two_providers: bool = False
    patience: tuple = (2.0,)
    stops_when_left: bool = True


def build(scenario, policy):
    large = MockModel("large", SLOTS, stops_when_left=scenario.stops_when_left, slow_factor=scenario.slow_factor)
    small = MockModel("small", SLOTS, first_token=0.05, per_token=0.004)
    models = [large, small] if scenario.two_providers else [large]
    return Gateway([(m, SLOTS) for m in models], {"auto": [m.name for m in models]}, policy), large


async def _traffic(scenario, policy, seed, seconds=SECONDS, fault=FAULT):
    gateway, large = build(scenario, policy)

    async def break_and_repair():
        await asyncio.sleep(fault[0])
        large.mode = scenario.fault
        await asyncio.sleep(fault[1] - fault[0])
        large.mode = "ok"

    breaking = asyncio.create_task(break_and_repair()) if scenario.fault else None
    arrivals = users.schedule(scenario.load * CAPACITY, seconds, seed, scenario.patience)
    seen = await users.open_loop(gateway, arrivals)
    if breaking:
        await breaking
    return seen


def one_run(job):
    return clock.run(_traffic(*job))


def one_loop(job):
    """Closed and open loop against no protection, at the same number of requests per second *intended*."""
    kind, load, seed = job

    async def main():
        gateway, _ = build(Scenario(load), NO_PROTECTION)
        if kind == "open":
            return await users.open_loop(gateway, users.schedule(load * CAPACITY, SECONDS, seed, (30.0,)))
        # Someone sizing a closed-loop test divides: users = rate x time per request when idle.
        return await users.closed_loop(gateway, round(load * CAPACITY * 0.5), SECONDS, seed, patience=30.0)

    return clock.run(main())


LOADS = (0.5, 0.8, 1.0, 1.2, 1.5, 2.0, 3.0)
OUTAGES = {f"outage-{fault}": Scenario(0.75, fault=fault, two_providers=True) for fault in ("errors", "hang", "slow")}
SCENARIOS = {
    **{f"load-{load}": Scenario(load) for load in LOADS},
    "mixed-deadlines": Scenario(1.5, patience=(1.0, 4.0)),
    "half-speed": Scenario(0.8, fault="slow", slow_factor=2),
    **OUTAGES,
}
VARIANTS = {
    "none, model keeps working after the caller leaves": (Scenario(1.5, stops_when_left=False), NO_PROTECTION),
    **{f"simple, {n} waiting per slot": (Scenario(1.5), replace(SIMPLE_LIMITS, waiting_per_slot=n))
       for n in (1, 2, 4)},
    **{f"full, {k:g} deviations": (Scenario(1.5), replace(FULL, deviations=k)) for k in (0, 1, 2, 4)},
    "full, hang, no breaker": (OUTAGES["outage-hang"], replace(FULL, breaker=False)),
    "full, slow, no deadline check": (OUTAGES["outage-slow"], replace(FULL, deadline_aware=False, waiting_per_slot=2)),
}


def run_all(workers, seeds=SEEDS):
    cells: list[tuple[str, str, Scenario, Policy]] = [
        (name, policy.name, scenario, policy) for name, scenario in SCENARIOS.items() for policy in POLICIES.values()]
    cells += [("variants", name, scenario, policy) for name, (scenario, policy) in VARIANTS.items()]
    jobs = [(scenario, policy, seed) for _, _, scenario, policy in cells for seed in seeds]
    loops = [(kind, load, seed) for load in (0.8, 1.5) for kind in ("closed", "open") for seed in seeds]
    with ProcessPoolExecutor(workers) as pool:
        runs = list(pool.map(one_run, jobs, chunksize=4))
        loop_runs = list(pool.map(one_loop, loops, chunksize=4))

    n, out = len(seeds), {"simulated": True, "seeds": list(seeds), "seconds_per_run": SECONDS,
                          "capacity_per_second": CAPACITY, "scenarios": {}, "loops": {}}
    by_cell = {}
    for i, (scenario, policy, _, _) in enumerate(cells):
        by_cell[scenario, policy] = runs[i * n:(i + 1) * n]
        out["scenarios"].setdefault(scenario, {})[policy] = describe(by_cell[scenario, policy], SECONDS)
    for scenario in SCENARIOS:
        out["scenarios"][scenario]["full_minus_simple"] = paired(by_cell[scenario, "full"], by_cell[scenario, "simple"])
    for i in range(0, len(loops), n):
        kind, load, _ = loops[i]
        out["loops"][f"{kind}-{load}"] = describe(loop_runs[i:i + n], SECONDS)
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--dev", action="store_true", help="development seeds, prints only")
    args = parser.parse_args()
    meta = about()
    result = run_all(args.workers, range(5) if args.dev else SEEDS)
    if args.dev:
        for scenario, rows in result["scenarios"].items():
            for policy, row in rows.items():
                print(scenario, policy, row)
        print(json.dumps(result["loops"], indent=1))
        return
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "simulation.json").write_text(json.dumps(result, indent=1) + "\n")
    (RESULTS / "simulation-machine.json").write_text(json.dumps(meta, indent=1) + "\n")
    print("Wrote results/simulation.json")


if __name__ == "__main__":
    main()
