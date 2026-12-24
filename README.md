# LLM Gateway

Keeps answers from language models arriving on time when too many people ask, or when a provider fails.

[![ci](https://github.com/sankrantisrikar/llm-gateway/actions/workflows/ci.yml/badge.svg)](https://github.com/sankrantisrikar/llm-gateway/actions/workflows/ci.yml)

![The guided demo: a provider stops answering, one gateway lets every user wait for nothing, the other opens its breaker and answers from a second provider, then twice as many users arrive as can be served](docs/media/demo.gif)

This is a real recording of the demo running locally ([video](docs/media/demo.mp4)). You can also [click through a recorded run](https://sankrantisrikar.github.io/llm-gateway/demo/). That page replays saved events; nothing is running behind it. In the demo, the gateways are real and the models and users are simulated.

```bash
git clone https://github.com/sankrantisrikar/llm-gateway.git
cd llm-gateway
make demo
```

Needs `make` and Python 3.12 or newer (tested on 3.13). No API key, no account and no model download.

## The problem

A language model server answers a few requests at a time and lets the rest wait. When more people ask than it can serve, everyone waits a little longer, then too long, and people leave. The server stays busy with answers that nobody receives. A provider that accepts requests and never replies does the same damage.

A fixed queue length or timeout helps until deadlines differ or the provider changes speed.

## How it works

Every request has a deadline. **Before any work starts, the gateway asks for each provider: can it still finish this in time?** The first that can gets the request. If none can, the caller hears no at once.

```mermaid
flowchart LR
    U["Request with<br/>a deadline"] --> C{"Same question<br/>stored or running?"}
    C -->|yes| R["Share that answer<br/>(same tenant only)"]
    C -->|no| Q{"Next provider:<br/>breaker closed and<br/>can finish in time?"}
    Q -->|yes| S["Wait for a slot,<br/>stream the answer"]
    Q -->|"none can"| N["Refuse now<br/>503, Retry-After"]
    S -->|"fails before<br/>the first text"| Q
```

- **The estimate** is queue length times mean service time per slot, plus a cautious service time. The method comes from TCP's retransmission timer.
- **The circuit breaker** stops calls to a provider that keeps failing, moves its waiting requests to the next provider, and tests it with one request at a time.
- **Leaving stops the model.** When a caller disconnects, the gateway closes the connection to the provider and frees the slot.
- **The interface** is OpenAI's chat completions, whole or streamed, plus an `X-Deadline-Ms` header. The official Python client works unchanged.

The core is about 900 lines in [`gateway/`](gateway), starting at [`gateway/core.py`](gateway/core.py).

![Four phases of the demo side by side: normal traffic, an outage, recovery and overload](docs/media/outage.png)

## Results

Three policies got the same requests. *No protection* forwards everything. *Simple limits* has a concurrency limit, a fixed queue, a timeout and a second provider on error. **Models are simulated here**: 20 runs of 60 simulated seconds each, 2-second deadlines unless stated.

<!-- table:headline -->
| Answered in time | No protection | Simple limits | This gateway | Gateway minus simple, points | Paired p |
| --- | ---: | ---: | ---: | ---: | ---: |
| Below capacity (0.8 x) | 100.0% | 100.0% | 100.0% | +0.0 ± 0.0 | 1.000 |
| Overload (2 x) | 10.0% | 51.2% | 48.4% | -2.7 ± 0.2 | < 0.001 |
| Overload (1.5 x), deadlines of 1 s and 4 s mixed | 53.9% | 50.6% | 66.6% | +16.1 ± 0.4 | < 0.001 |
| Provider at half speed for 20 s | 76.2% | 78.5% | 86.6% | +8.0 ± 0.6 | < 0.001 |
| Outage: errors at once | 65.5% | 99.4% | 99.4% | +0.0 ± 0.0 | 1.000 |
| Outage: accepts, never answers | 65.5% | 71.0% | 98.5% | +27.5 ± 1.4 | < 0.001 |
| Outage: five times slower | 68.6% | 68.3% | 97.6% | +29.4 ± 0.8 | < 0.001 |
<!-- end -->

- **Without protection, overload is a collapse, not a slowdown.** At twice capacity, 10% are answered in time, although the model never rests.
- **With steady overload and equal deadlines, a fixed queue is slightly better than this gateway.** Its length happened to fit. With a queue twice as long, it dropped to 41% at 1.5 times capacity.
- **The deadline check pays off when things vary**: mixed deadlines, a slower provider, a provider that hangs. When a provider fails with instant errors, simple limits do as well.

**Is the simulation believable?** The same gateway code also ran over real HTTP, in separate processes and real time. The share answered in time differed by at most 0.9 points in nine comparisons. The gateway added about 0.7 ms to a request (median).

**With two real local models** (Qwen3 1.7B and 0.6B), on questions whose answers code can check, 4-second deadlines:

<!-- table:routing -->
| Rate | Route | Requests | Right and in time | In time | Right, of those answered | Answered by large | p95 |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 0.5/s | always small | 59 | 41% | 100% | 41% | 0% | 1.11 s |
| 0.5/s | always large | 59 | 76% | 93% | 82% | 100% | 2.80 s |
| 0.5/s | adaptive | 59 | 76% | 100% | 76% | 88% | 3.42 s |
| 1/s | always small | 142 | 49% | 100% | 49% | 0% | 1.13 s |
| 1/s | always large | 142 | 49% | 65% | 75% | 100% | gave up |
| 1/s | adaptive | 142 | 63% | 98% | 64% | 53% | 3.67 s |
| 2/s | always small | 295 | 48% | 100% | 48% | 0% | 2.08 s |
| 2/s | always large | 295 | 35% | 44% | 79% | 100% | 3.83 s |
| 2/s | adaptive | 295 | 45% | 78% | 58% | 29% | gave up |
<!-- end -->

- **Light load (0.5/s):** adaptive is as good as always using the large model.
- **At about the large model's limit (1/s): adaptive is best.** 63% right and in time, against 49% for either model alone (paired p < 0.001).
- **At twice that (2/s), adaptive does not help.** Always small got 48% and adaptive 45% (p = 0.25). Both models share one GPU, so each question sent to the large one slows the small one too.

Everything ran on one Apple M4 laptop with other work going on. Methods, spread and more tables: [docs/benchmarks.md](docs/benchmarks.md).

## What was tested

180 automated tests. Most run in simulated time, so an outage takes milliseconds. They include these attempts to break it:

| Attempt | Result |
|---|---|
| 60 random mixes of faults, departures and shared requests | Nobody waited past the deadline, no slot was lost, no task was left behind |
| Hang up on a real llama.cpp model in the middle of an answer, 10 times | The model was idle within 0.05 s. The whole answer would have taken 14.6 s |
| A slot arrives in the same moment as a cancellation | It goes to the next in line |
| A provider dies after sending half an answer | An error, never two models' halves joined |
| A slow spell makes every estimate too long | One probe every 5 seconds gets it out again |
| The same question from two tenants at once | Two separate calls, never a shared answer |
| The first of several readers leaves, or has a shorter deadline | The others still get the whole answer |
| Providers that send garbage, cut off, or refuse connections | The next provider answers |
| 26 malformed bodies and deadlines | 400, and no model saw them |

`make mutants` breaks 20 protections one at a time. All 20 are caught. In the first run, 18 were: one test was too weak and is fixed, and one change had no effect and was replaced.

## Design trade-offs

| Choice | Gains | Costs |
|---|---|---|
| Decide by estimate, not by queue length | Adapts to deadlines and speed | A few are admitted and still late: 3.5% at twice capacity |
| Refuse early | The rest get answers, callers can react | More visible refusals |
| No fallback after the first text | Never a mixed answer | A late failure reaches the caller |
| No hedging | No extra load when load is the problem | Slower tail when there is spare capacity |
| Exact-match cache, `temperature: 0` only | Never a wrong match | Few hits on free text |
| One process, state in memory | Simple, no other service | Two copies would each use the full limit |

More in [docs/decisions.md](docs/decisions.md).

## Limitations

- **The large comparisons use simulated models** with steady speed and short answers. Real traffic has longer tails, which makes estimates worse.
- **One process.** Limits, breakers and cache are not shared between copies and are lost on restart.
- **No fairness between tenants.** One tenant can fill the queue. Quotas belong in front, as in [Tenant AI](https://github.com/sankrantisrikar/tenant-ai).
- The estimate ignores how long the prompt is, and that providers on one machine slow each other down. Before the first measurement, everything is admitted.
- A refusal is instant only if the estimate saw it coming. After a provider hangs, some callers lose one timeout first.
- Hosted providers: the adapter is the same one used for llama.cpp, but **no hosted service was called**.
- Not supported and refused with a clear message: tools, images, several answers per request. Token usage is not reported.
- API keys in `config/` are invented and compared from a plain file. Never deployed.

## Commands

| Command | What it runs |
|---|---|
| `make demo` | The guided demo on a free local port |
| `make test` | Every test, about two minutes. Browser tests are skipped if no browser can start |
| `make lint` | Style, and that every table matches its result file |
| `make bench` | Simulation (4 minutes) and real HTTP (9 minutes), then the tables |
| `make bench-routing` | Two local models, about 30 minutes. Needs `LLAMA_SERVER` and `MODELS_DIR` |
| `make mutants` | Breaks 20 protections one at a time |
| `make record` | Re-creates the video, screenshots and replay |

To put it in front of your own servers, edit [`config/local.json`](config/local.json) and run `.venv/bin/python -m gateway config/local.json --port 8080`.

`gateway/` is the gateway, `sim/` the simulated clock, models and users, `demo/` the demo server, `docs/demo/` its page, `bench/` writes `results/`. Interview notes are in [docs/interview.md](docs/interview.md).

## Credits and license

Built by Srikar Sankranti with substantial help from Claude, Anthropic's AI model, which wrote much of the code, tests and documentation under my direction.

[aiohttp](https://docs.aiohttp.org) (Apache 2.0) is the only runtime dependency. The routing benchmark uses [llama.cpp](https://github.com/ggml-org/llama.cpp) (MIT) and [Qwen3](https://huggingface.co/Qwen) (Apache 2.0); neither is included here. The code is under the [MIT License](LICENSE).
