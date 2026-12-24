# Interview guide

## In one minute

A gateway between users and language models. Every request has a deadline, and before any work the gateway asks which
provider can still finish in time. If none can, it refuses at once. Admission, routing and fallback are that one question.
I compared it with no protection and with simple limits, using open-loop traffic. In steady overload with equal deadlines
a well-chosen fixed queue does slightly better. When deadlines differ, or a provider hangs or slows down, the deadline
check and the breaker win clearly.

## Code to know

| Read this | Be able to explain |
|---|---|
| `Gateway._choose` in `gateway/core.py` | The one idea, and why a permit is given back when the provider is too slow |
| `Gateway._serve` | Why fallback stops at the first piece of text |
| `Gateway.ask` | How leaving a `with` block ends up stopping a model three layers away |
| `Lane.expected_wait`, `ServiceTime` in `gateway/estimate.py` | The formula, what it assumes, and how it could lock itself out |
| `Limiter._acquire` in `gateway/limiter.py` | What happens if a slot arrives in the same moment as a cancellation |
| `Breaker` and `Permit` in `gateway/breaker.py` | Three outcomes, not two, and why results carry an era |
| `Flight.join` in `gateway/flight.py` | Why the first reader's deadline must not end the second reader's answer |
| `sim/clock.py` | How the same code runs in simulated time |

## Likely questions

**Why open-loop?** Real users do not wait for each other. A closed loop sends less when the server slows down, so it never
sees the queue. Same server, same intended load of 1.5 times capacity: the median was 0.7 s closed and 15 s open.

**Why does goodput collapse without protection, even though callers who leave are dropped?** First come, first served means
the next in line has always waited almost the whole deadline. The model works all the time, on answers that arrive late.

**Little's law here?** Requests in the system = arrival rate x time in the system. With 8 slots and 0.5 s per answer,
capacity is 16 a second. Anything above that grows the queue without end.

**Why did the simple limit beat you?** Its queue length happened to fit this deadline, and it does not estimate. Mine lets
in a few percent who are late because the mean is noisy. Doubling that queue length made it far worse, and nobody retunes
it when a provider slows down.

**Why not hedge?** It adds load when load is the problem, and each copy of a language model call is expensive.

**Why is the breaker needed if the deadline check exists?** A provider that hangs completes nothing, so there is nothing
to measure. Without the breaker, answers in time during that outage fell from 98% to 81%.

**Why is the breaker not enough?** A slow provider still succeeds. The breaker stays closed, and the estimate moves traffic.

**Why no semantic cache?** Similar questions can have different answers, and I had no way to measure the errors here.

**What breaks with two copies of the gateway?** Each has its own queue, breaker and cache, so together they can send twice
the slots. Share the limit in a store, or give each copy its part.

## Answer these without help

1. A probe is waiting in the half-open state and its caller leaves. Walk through the code. What would happen if the permit
   were not released?
2. The wait estimate is `(waiting + 1) x mean / slots`. When is it wrong, and in which direction? What does that cost?
3. Two people share a flight. The first has 1 second left, the second 10. Follow both deadlines through `Flight`.

## Resume bullets

- Built an OpenAI-compatible LLM gateway in Python (asyncio) with deadline-aware admission, circuit breaking, streaming
  fallback and cancellation that reaches the model. During a simulated provider hang, 98% of requests were answered in time
  against 71% with fixed limits and 66% without protection (20 paired open-loop runs, p < 0.001).
- Ran the same gateway code in simulated time, bit-identical on macOS and Linux, and checked it against real HTTP. Routing
  between two local Qwen3 models raised correct, on-time answers from 49% to 63% at the larger model's capacity, and gave no
  gain at twice that load.
