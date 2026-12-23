"""Can the simulation be trusted to be repeatable, fair and honest about time?"""

import asyncio
import json
from pathlib import Path

import pytest

from bench import simulate
from bench.summary import describe, paired, percentile
from gateway.config import load
from gateway.policy import FULL, NO_PROTECTION, SIMPLE_LIMITS
from sim import clock, users
from sim.users import Experience

ROOT = Path(__file__).parent.parent


def test_simulated_time_is_exact_and_a_hang_is_reported():
    async def main():
        await asyncio.sleep(86_400)
        return asyncio.get_running_loop().time()

    assert clock.run(main()) == 86_400

    async def forever():
        await asyncio.Event().wait()

    with pytest.raises(RuntimeError, match="hang forever"):
        clock.run(forever())


def test_a_run_repeats_exactly():
    job = (simulate.SCENARIOS["outage-hang"], FULL, 7)
    assert simulate.one_run(job) == simulate.one_run(job)


def test_every_policy_gets_the_same_arrivals():
    scenario = simulate.SCENARIOS["load-1.5"]
    due = [[e.at for e in simulate.one_run((scenario, policy, 7))] for policy in (NO_PROTECTION, SIMPLE_LIMITS, FULL)]
    assert due[0] == due[1] == due[2]


def test_an_open_loop_keeps_sending_when_nothing_comes_back():
    async def main():
        gateway, large = simulate.build(simulate.Scenario(1), NO_PROTECTION)
        large.mode = "hang"
        arrivals = users.schedule(10, 5, seed=1)
        await users.open_loop(gateway, arrivals)
        return large.calls == len(arrivals) > 30

    assert clock.run(main())


@pytest.mark.parametrize("scenario,policy",
                         [("load-2.0", "full"), ("outage-hang", "simple"), ("mixed-deadlines", "none")])
def test_the_committed_results_come_from_this_code(scenario, policy):
    committed = json.loads((ROOT / "results/simulation.json").read_text())
    runs = [simulate.one_run((simulate.SCENARIOS[scenario], simulate.POLICIES[policy], s)) for s in simulate.SEEDS]
    assert describe(runs, simulate.SECONDS) == committed["scenarios"][scenario][policy]


def test_the_summary_counts_those_who_gave_up_in_the_times():
    run = [Experience(0, "answered", 1.0, "large"), Experience(0, "late", 2.0), Experience(0, "refused", 0.0),
           Experience(0, "failed", 0.5)]
    row = describe([run], seconds=2)
    assert (row["in_time"], row["goodput_per_second"]) == (0.25, 0.5)
    assert (row["p50"], row["p99"], row["told_no_p95"]) == (1, 2, 0.5)
    assert percentile([3, 1, 2], 0.5) == 2 and percentile([], 0.5) is None


def test_the_paired_test_sees_a_difference_only_when_there_is_one():
    def runs(answered):
        return [[Experience(0, "answered" if n < a else "late", 1.0) for n in range(10)] for a in answered]

    same = runs([5, 6] * 10)
    assert paired(same, same)["p"] == 1.0
    assert paired(runs([7, 8] * 10), same) == {"difference": 0.2, "margin": 0.0, "p": pytest.approx(0.00005, abs=1e-5)}


def test_the_example_configurations_load(monkeypatch):
    gateway, keys, deadline = load(ROOT / "config/local.json")
    assert set(gateway.lanes) == {"large", "small"} and keys["demo-alder"] == "alder" and deadline == 10
    with pytest.raises(SystemExit, match="HOSTED_API_KEY"):
        load(ROOT / "config/hosted.example.json")
    monkeypatch.setenv("HOSTED_API_KEY", "invented")
    assert load(ROOT / "config/hosted.example.json")[0].lanes["hosted"].provider.headers
