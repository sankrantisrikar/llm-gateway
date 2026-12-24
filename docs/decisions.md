# Decisions

Sections 1 to 9 were written before the code. Anything changed later is marked **Changed** where it applies.

## 1. The one idea

Every request has a deadline. Before any work starts, the gateway asks, for each provider: can it still finish this in
time? The first one that can gets the request. If none can, the request is refused at once, while the caller can still do
something else.

Admission, routing and fallback are this same question. An outage only removes a provider from the list. Tenant quotas,
billing and data isolation in storage are covered by Tenant AI and are not repeated here.

## 2. Python and asyncio, one process

Go would carry more traffic. Python was chosen because the work is waiting, not computing, because AI engineers read it,
and because its event loop accepts a different clock (section 7). One process means queues, breakers and the cache live in
memory: two copies of the gateway would each keep their own. `aiohttp` is the only runtime dependency.

## 3. The path of a request

1. Check the key (which gives the tenant) and the body. Unknown fields are refused, not ignored.
2. Look in the cache, then join an identical request already in flight, or start a new *flight*.
3. The flight asks each provider in order: is the breaker closed, and can it finish in time?
4. It waits for a slot at that provider, then streams.
5. If the provider fails **before the first piece of text**, the flight tries the next one. After that, it ends with an
   error: text already sent cannot be taken back, and two models' halves are not an answer.

## 4. Estimating "in time"

`waiting time = (requests waiting + 1) x mean service time / slots`, or 0 if a slot is free.
`service time = running mean + 2 x running mean deviation`, updated like TCP's retransmission timer.

Two ways this could go wrong:

- **It could lock itself out.** If a slow spell makes the estimate longer than every deadline, nothing is admitted and
  nothing corrects the estimate. So after 5 seconds without a measurement, one request goes through as a probe.
  **Changed** after the first development run: the probe's result replaces the estimate. At first it was averaged in, and
  after a slow spell the better provider stayed unused for many probes.
- **It only hears about successes.** A request that ran out of time while being served still proves the service time was
  *at least* that long, so it counts when it is longer than the mean.

The factor 2 was picked before any run. `docs/benchmarks.md` shows others.

## 5. Circuit breaker

Opens when at least half of the last 20 results in 10 seconds failed, with at least 5 results. After 3 seconds it lets one
probe through at a time, and three successes in a row close it.

- A client that leaves is neither a success nor a failure, but it must give its probe place back.
- Results from before the breaker last changed state are ignored: a slow failure from the outage must not count against the
  recovered provider.
- A failure is recorded before the slot is handed on. **Changed** after a test: the next in line had been sent to a
  provider whose breaker opened in the same moment.
- When it opens, requests waiting for that provider move to the next one instead of waiting for slots that hang.
- A caller's own mistake (400, 413 or 422) is not a provider failure and is not retried elsewhere.

**No hedging.** Sending a second copy after a delay cuts tail latency when there is spare capacity. In overload it adds the
load that caused the problem, and for language models each copy is expensive.

## 6. Cache

Exact match only. The key is a hash of the tenant and every accepted field except `stream`, which changes only the
delivery. Since unknown fields are refused, no field that affects the answer can be left out of the key.

- Only `temperature: 0` is cached or shared. With sampling, callers expect separate answers.
- Only answers from the first-choice provider are stored. Otherwise a second-choice answer would outlive the outage.
- Identical requests in flight share one upstream call. It runs to the latest deadline among its readers and stops when
  the last reader leaves.

## 7. A clock that can be replaced

Queueing takes minutes to show in real time and real time is noisy. The gateway reads time only from the event loop, so
tests and simulations run the **same gateway code** on a loop whose clock jumps to the next timer. Sixty seconds of traffic
take a moment and give the same result every time, which lets CI check the committed numbers exactly. A second benchmark
runs over real HTTP in separate processes and real time, to see whether the simulation can be believed.

**Changed** after running on Linux: the results differed from macOS in the fourth digit. Random arrival times use a
logarithm whose last bits depend on the operating system, and that changed the order of events. Arrivals are now whole
microseconds. Single requests, not only averages, are identical on both systems.

## 8. How it is compared

Three policies, same traffic (paired by seed):

| Policy | What it does |
|---|---|
| No protection | Forwards everything. It does stop the upstream when the caller leaves, which is generous |
| Simple limits | Concurrency limit, queue of twice the slots, first-token timeout, second provider on error |
| This policy | The above, with the deadline check and the breaker instead of a fixed queue length |

- **Traffic is open-loop.** Requests arrive on a schedule, whether or not earlier ones have finished, and time counts from
  the scheduled arrival. A closed loop waits for answers before sending more, so it slows down with the server and hides
  the queue.
- **Overload runs have one provider only.** With a spare one, the policy would win by using more hardware.
- Main measure: *goodput*, complete answers within the deadline.
- Seeds 0 to 4 are for development. Reported results use seeds 100 to 119.

## 9. Routing with real models

Two local Qwen3 models: 1.7B (better) and 0.6B (faster), on llama.cpp. *Fixed* always asks for one of them. *Adaptive* is
the rule of section 1 with the better model first. Questions have answers that code can check. Both models share one GPU,
so using both is not twice the capacity.

## Left out

Hedging, semantic caching (similar questions can have different answers), priorities and fairness between tenants, batching
(llama.cpp does it), cost accounting, tool calls, images, several replicas.

## 10. After the results

- **The simple queue is better in steady overload**, by 0.5 to 3 points. More caution (4 deviations) would close the gap. The
  setting stays at 2, because it was chosen in advance and changing it now would fit the test.
- **First-token timeout of 1 second** suits these short answers. A real deployment must set it from its own measurements:
  long prompts take longer to read.
- **The demo runs its models inside the gateway process.** Real HTTP between them is covered by the tests and the second
  benchmark, and would add nothing to see.
