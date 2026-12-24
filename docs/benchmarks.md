# Benchmarks

Every table here is written by `scripts/tables.py` from the files in `results/`, and CI fails if they differ. Machine:
Apple M4, 10 cores, 16 GB, shared with other work. Each result file holds its date, commit, versions and load average.

## 1. Simulation

`make bench-simulation` writes `results/simulation.json`. About 4 minutes.

**Real:** the gateway code, with its queues, estimates, timeouts, breakers and fallback. **Simulated:** the models, the
users and the clock. CI repeats all of it and compares every digit.

| Setting | Value |
|---|---|
| Large model | 8 slots, 0.1 s to the first text, 8 ms per token, 20 to 80 tokens: 0.5 s on average, so 16 answers a second |
| Small model | 8 slots, twice as fast. Used only in the outages |
| Arrivals | Random (Poisson), fixed per seed before the run, the same for every policy |
| Callers | Leave after 2 s, and the time counts from the scheduled arrival |
| Runs | Seeds 100 to 119, 60 s each. Seeds 0 to 4 were used during development and are not reported |
| Intervals | 95%, Student's t over the 20 runs. Differences are paired by run, p from a sign-flip test |

**p50, p95 and p99 include callers who gave up**, at the moment they left. Leaving them out would make the worst policy look
fast, because only its lucky callers would count. Refused callers are not included.

### Load, one provider

<!-- table:overload -->
| Load | Policy | In time | In time per second | Refused | Gave up | p50 | p95 | p99 |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0.5 x | No protection | 100.0% ± 0.0 | 7.9 | 0.0% | 0.0% | 0.51 s | 0.72 s | 0.74 s |
| 0.5 x | Simple limits | 100.0% ± 0.0 | 7.9 | 0.0% | 0.0% | 0.51 s | 0.72 s | 0.74 s |
| 0.5 x | This gateway | 100.0% ± 0.0 | 7.9 | 0.0% | 0.0% | 0.51 s | 0.72 s | 0.74 s |
| 0.8 x | No protection | 100.0% ± 0.0 | 12.7 | 0.0% | 0.0% | 0.57 s | 0.94 s | 1.19 s |
| 0.8 x | Simple limits | 100.0% ± 0.0 | 12.7 | 0.0% | 0.0% | 0.57 s | 0.94 s | 1.18 s |
| 0.8 x | This gateway | 100.0% ± 0.0 | 12.7 | 0.0% | 0.0% | 0.57 s | 0.94 s | 1.19 s |
| 1.0 x | No protection | 95.2% ± 2.0 | 15.1 | 0.0% | 4.8% | 1.07 s | 2.00 s | gave up |
| 1.0 x | Simple limits | 97.6% ± 0.7 | 15.5 | 2.4% | 0.0% | 0.89 s | 1.48 s | 1.65 s |
| 1.0 x | This gateway | 97.8% ± 0.7 | 15.5 | 2.1% | 0.1% | 0.93 s | 1.60 s | 1.80 s |
| 1.2 x | No protection | 60.3% ± 2.8 | 11.4 | 0.0% | 39.7% | 1.93 s | gave up | gave up |
| 1.2 x | Simple limits | 85.2% ± 1.1 | 16.2 | 14.8% | 0.0% | 1.29 s | 1.65 s | 1.76 s |
| 1.2 x | This gateway | 84.7% ± 1.2 | 16.1 | 14.5% | 0.8% | 1.43 s | 1.85 s | 1.99 s |
| 1.5 x | No protection | 28.6% ± 1.5 | 6.8 | 0.0% | 71.4% | gave up | gave up | gave up |
| 1.5 x | Simple limits | 68.3% ± 0.8 | 16.2 | 31.7% | 0.0% | 1.39 s | 1.70 s | 1.80 s |
| 1.5 x | This gateway | 66.8% ± 0.9 | 15.9 | 31.1% | 2.1% | 1.58 s | 1.95 s | gave up |
| 2.0 x | No protection | 10.0% ± 0.5 | 3.2 | 0.0% | 90.0% | gave up | gave up | gave up |
| 2.0 x | Simple limits | 51.2% ± 0.5 | 16.3 | 48.8% | 0.0% | 1.44 s | 1.73 s | 1.83 s |
| 2.0 x | This gateway | 48.4% ± 0.4 | 15.4 | 48.0% | 3.5% | 1.65 s | gave up | gave up |
| 3.0 x | No protection | 2.1% ± 0.1 | 1.0 | 0.0% | 97.9% | gave up | gave up | gave up |
| 3.0 x | Simple limits | 34.2% ± 0.3 | 16.3 | 65.8% | 0.0% | 1.47 s | 1.75 s | 1.84 s |
| 3.0 x | This gateway | 31.6% ± 0.3 | 15.1 | 65.0% | 3.4% | 1.69 s | gave up | gave up |
<!-- end -->

- Up to capacity, all three do about the same.
- Without protection, more load means fewer answers in time. The next in line has always waited for nearly 2 seconds.
- Simple limits beat this gateway by 0.5 to 3 points in overload. The gateway admits a few callers who are then late.
- There is no second provider here. With one, the gateway would win by using more hardware, not by deciding better.

### When things change

<!-- table:situations -->
| Situation | Policy | In time | By first choice | Refused | Gave up | Failed | p50 | p95 | p99 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Overload (1.5 x), deadlines of 1 s and 4 s mixed | No protection | 53.9% ± 0.7 | 53.9% | 0.0% | 46.1% | 0.0% | 1.00 s | 1.61 s | 1.78 s |
| Overload (1.5 x), deadlines of 1 s and 4 s mixed | Simple limits | 50.6% ± 0.8 | 50.6% | 17.1% | 32.3% | 0.0% | 1.00 s | 1.41 s | 1.52 s |
| Overload (1.5 x), deadlines of 1 s and 4 s mixed | This gateway | 66.6% ± 0.8 | 66.6% | 32.8% | 0.6% | 0.0% | 0.75 s | 1.13 s | 1.31 s |
| Provider at half speed for 20 s | No protection | 76.2% ± 1.6 | 76.2% | 0.0% | 23.8% | 0.0% | 0.74 s | gave up | gave up |
| Provider at half speed for 20 s | Simple limits | 78.5% ± 1.4 | 78.5% | 4.9% | 16.5% | 0.0% | 0.71 s | gave up | gave up |
| Provider at half speed for 20 s | This gateway | 86.6% ± 1.0 | 86.6% | 12.6% | 0.8% | 0.0% | 0.65 s | 1.61 s | 1.98 s |
| Outage: errors at once | No protection | 65.5% ± 0.8 | 65.5% | 0.0% | 0.0% | 34.5% | 0.55 s | 0.83 s | 1.02 s |
| Outage: errors at once | Simple limits | 99.4% ± 0.1 | 65.5% | 0.0% | 0.0% | 0.6% | 0.41 s | 0.78 s | 0.98 s |
| Outage: errors at once | This gateway | 99.4% ± 0.1 | 60.0% | 0.0% | 0.0% | 0.6% | 0.37 s | 0.75 s | 0.95 s |
| Outage: accepts, never answers | No protection | 65.5% ± 0.8 | 65.5% | 0.0% | 34.5% | 0.0% | 0.68 s | gave up | gave up |
| Outage: accepts, never answers | Simple limits | 71.0% ± 1.3 | 67.0% | 4.3% | 24.1% | 0.6% | 0.68 s | gave up | gave up |
| Outage: accepts, never answers | This gateway | 98.5% ± 0.5 | 60.2% | 0.6% | 0.4% | 0.6% | 0.41 s | 0.86 s | 1.39 s |
| Outage: five times slower | No protection | 68.6% ± 0.8 | 68.6% | 0.0% | 31.4% | 0.0% | 0.72 s | gave up | gave up |
| Outage: five times slower | Simple limits | 68.3% ± 0.8 | 68.3% | 4.9% | 26.8% | 0.0% | 0.68 s | gave up | gave up |
| Outage: five times slower | This gateway | 97.6% ± 0.3 | 62.2% | 0.0% | 2.4% | 0.0% | 0.40 s | 0.88 s | gave up |
<!-- end -->

- **Mixed deadlines** (1 s or 4 s, at random, at 1.5 times capacity). A fixed queue lets the hurried in although they have
  no chance, and turns away patient callers who had time. It does even worse than no protection.
- **Half speed.** The load is 0.8 of normal capacity, and the provider halves its speed from second 20 to 40.
- **Outages.** Load 0.75, seconds 20 to 40, with a second provider. If errors come at once, a plain retry is enough.
- "By first choice" is the share answered by the better model. The gateway uses it a little less than the others: it is
  careful for a few seconds after an outage, and it sends some callers to the faster model when the queue is long.

### Parts removed and settings changed

Load 1.5 with one provider, except the last two rows, which are outages.

<!-- table:variants -->
| Variant | In time | Refused | Gave up | p95 |
| --- | ---: | ---: | ---: | ---: |
| none, model keeps working after the caller leaves | 5.4% ± 0.6 | 0.0% | 94.6% | gave up |
| simple, 1 waiting per slot | 67.7% ± 0.8 | 32.3% | 0.0% | 1.19 s |
| simple, 2 waiting per slot | 68.3% ± 0.8 | 31.7% | 0.0% | 1.70 s |
| simple, 4 waiting per slot | 41.0% ± 1.3 | 17.9% | 41.1% | gave up |
| full, 0 deviations | 58.1% ± 1.1 | 27.6% | 14.3% | gave up |
| full, 1 deviations | 63.0% ± 1.1 | 30.0% | 7.0% | gave up |
| full, 2 deviations | 66.8% ± 0.9 | 31.1% | 2.1% | 1.95 s |
| full, 4 deviations | 68.1% ± 0.9 | 31.8% | 0.1% | 1.70 s |
| full, hang, no breaker | 81.1% ± 0.9 | 13.9% | 4.4% | gave up |
| full, slow, no deadline check | 68.3% ± 0.8 | 4.9% | 26.8% | gave up |
<!-- end -->

- A model that keeps working after its caller has left makes the collapse much deeper. *No protection* in the other tables
  does stop the model, so it is not a weak opponent.
- The simple queue length matters: 1 or 2 per slot fits a 2-second deadline, 4 does not.
- 4 deviations would have done better here than the 2 chosen in advance. The reported results keep 2.
- Without the breaker, a hanging provider keeps receiving requests. Without the deadline check, a slow one does.

### Open and closed loop

A closed loop has a fixed number of users who wait for an answer before asking again. Here it has as many users as someone
would calculate for the intended load. No protection, and callers who wait 30 seconds.

<!-- table:loops -->
| Intended load | Generator | Sent per second | p50 | p95 | p99 |
| ---: | --- | ---: | ---: | ---: | ---: |
| 0.8 x | Closed loop | 12.1 | 0.50 s | 0.72 s | 0.74 s |
| 0.8 x | Open loop | 12.7 | 0.57 s | 0.94 s | 1.19 s |
| 1.5 x | Closed loop | 16.2 | 0.75 s | 1.02 s | 1.10 s |
| 1.5 x | Open loop | 23.8 | 15.05 s | 28.84 s | gave up |
<!-- end -->

At 1.5 times capacity the closed loop reports a healthy server. It never sent that load: it slowed down with the server.

## 2. Real HTTP and real time

`make bench-http` writes `results/http.json`. About 9 minutes. Models, gateway and users are separate processes on one
machine. The models are still simulated, but behind real sockets. Two runs of 26 s per row (seeds 200 and 201), outage from
second 8 to 17. The simulated column is the same traffic with the same seeds.

<!-- table:http -->
| Situation | Policy | Requests | In time, real HTTP | In time, simulated | p95, real HTTP | p95, simulated |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Below capacity (0.8 x) | No protection | 700 | 100.0% | 100.0% | 0.90 s | 0.88 s |
| Below capacity (0.8 x) | Simple limits | 700 | 100.0% | 100.0% | 0.91 s | 0.88 s |
| Below capacity (0.8 x) | This gateway | 700 | 100.0% | 100.0% | 0.90 s | 0.88 s |
| Overload (2 x) | No protection | 1738 | 10.8% | 11.3% | gave up | gave up |
| Overload (2 x) | Simple limits | 1738 | 49.5% | 50.1% | 1.75 s | 1.74 s |
| Overload (2 x) | This gateway | 1738 | 46.9% | 47.1% | gave up | gave up |
| Outage: accepts, never answers | No protection | 654 | 64.2% | 63.9% | gave up | gave up |
| Outage: accepts, never answers | Simple limits | 654 | 71.6% | 70.7% | gave up | gave up |
| Outage: accepts, never answers | This gateway | 654 | 95.7% | 95.4% | 0.90 s | 0.90 s |
<!-- end -->

The simulation and the real runs agree closely, so the simulation is not missing something large such as connection
handling. It shares the simulated models, so it says nothing about how real models behave. At worst, the load
generator sent a request 128 ms after its scheduled time; that delay counts as waiting.

One request at a time, to a model that takes no time, alternating between the two paths (400 each). An
earlier run measured 0.22 and 0.56 ms, so the added time is under a millisecond, and not known more precisely:

<!-- table:overhead -->
| Path | p50 | p95 |
| --- | ---: | ---: |
| Straight to the instant model | 0.43 ms |  |
| Through the gateway | 1.11 ms | 1.41 ms |
<!-- end -->

## 3. Two local language models

`make bench-routing LLAMA_SERVER=... MODELS_DIR=...` writes `results/routing-*.json`. Three rounds of about 9 minutes.

- **Models:** Qwen3 1.7B and 0.6B, 8-bit, on llama.cpp with 2 slots each, thinking off, prompt cache off. Both share one
  GPU, so using both at once slows each of them.
- **Questions:** four kinds (two-step shopping sums, train times, chains of ages, looking up an order), made from a seed.
  Code compares the stated answer. No model judges another.
- **Traffic:** open loop, 45 s per run, 4 s of patience. The three routes get the same questions at the same times.
- **Routes:** *always large* and *always small* use one model with full protection. *Adaptive* asks for the large one first
  and uses the small one when the large one cannot finish in time.
- A run that is refused or late counts as not right.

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

Question by question, against each fixed route (exact McNemar test, no correction for six comparisons):

<!-- table:routing-pairs -->
| Rate | Adaptive against | Right only with adaptive | Right only with the other | McNemar p |
| ---: | --- | ---: | ---: | ---: |
| 0.5/s | always large | 1 | 1 | 1.000 |
| 0.5/s | always small | 22 | 1 | < 0.001 |
| 1/s | always large | 27 | 7 | < 0.001 |
| 1/s | always small | 23 | 3 | < 0.001 |
| 2/s | always large | 64 | 34 | 0.003 |
| 2/s | always small | 20 | 29 | 0.253 |
<!-- end -->

- At 0.5/s there is time for the large model almost always, and adaptive uses it for 88% of the questions.
- At 1/s the fixed large route refuses a third. Adaptive gives most of those to the small model instead.
- At 2/s the small model alone keeps up with everything. Adaptive keeps trying the better model, and the shared GPU makes
  both slower: a tenth of its callers gave up. The estimate looks at each provider alone and cannot see that they compete.
  On separate hardware this could look different; that was not measured.

**Development.** The first set of questions was too easy: the models scored about the same. It also had a confusing answer
format. I made two kinds harder and fixed the format. On 72 development questions the large model then got 48 right and the
small one 28. The rates were set from that run too: the large model alone managed about 1 a second.

### Does leaving stop a real model?

`results/hang-up.json`. A caller asks the 1.7B model for a 700-token story, streamed, and disconnects after 1 second.
Then llama.cpp's own `/slots` page is asked whether it is still working. In 10 of
10 tries it was idle within 0.05 seconds. The same request, read to the end, took 14.6 seconds.

## Fault check

`make mutants` copies the project, checks that the tests pass, then breaks 20 protections one at a time
([list](../scripts/mutation_check.py), `results/mutations.json`). All 20 are caught. The first run caught 18:

- *The estimate ignores the queue* was missed. The test counted answers, not refusals. It now also checks that nearly
  nobody is admitted and then late.
- *The connection stays open* was missed because the change had no effect: `aiohttp` closes an unread connection on
  `release()` too. It was replaced by leaving out the call.
