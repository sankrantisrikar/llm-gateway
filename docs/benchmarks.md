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
<!-- end -->

- Up to capacity, all three do about the same.
- Without protection, more load means fewer answers in time. The next in line has always waited for nearly 2 seconds.
- Simple limits beat this gateway by 1 to 3 points in overload. The gateway admits a few callers who are then late.
- There is no second provider here. With one, the gateway would win by using more hardware, not by deciding better.

### When things change

<!-- table:situations -->
<!-- end -->

- **Mixed deadlines** (1 s or 4 s, at random, at 1.5 times capacity). A fixed queue lets the hurried in although they have
  no chance, and turns away patient callers who had time. It does even worse than no protection.
- **Half speed.** The load is 0.8 of normal capacity, and the provider halves its speed from second 20 to 40.
- **Outages.** Load 0.75, seconds 20 to 40, with a second provider. If errors come at once, a plain retry is enough.
- "First choice" is the share answered by the better model. The gateway uses it a little less than the others: it is
  careful for a few seconds after an outage, and it sends some callers to the faster model when the queue is long.

### Parts removed and settings changed

Load 1.5 with one provider, except the last two rows, which are outages.

<!-- table:variants -->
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
<!-- end -->

At 1.5 times capacity the closed loop reports a healthy server. It never sent that load: it slowed down with the server.

## 2. Real HTTP and real time

`make bench-http` writes `results/http.json`. About 9 minutes. Models, gateway and users are separate processes on one
machine. The models are still simulated, but behind real sockets. Two runs of 26 s per row (seeds 200 and 201), outage from
second 8 to 17. The simulated column is the same traffic with the same seeds.

<!-- table:http -->
<!-- end -->

The simulation and the real runs agree closely, so the simulation is not missing something large such as connection
handling. It shares the simulated models, so it says nothing about how real models behave. At worst, the load generator
sent a request LATENESS ms after its scheduled time. Result files made while other, unrelated files were being edited say
`uncommitted_changes: true`.

One request at a time, to a model that takes no time, alternating between the two paths (400 each):

<!-- table:overhead -->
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
<!-- end -->

Question by question, against each fixed route (exact McNemar test, no correction for six comparisons):

<!-- table:routing-pairs -->
<!-- end -->

ROUTINGTEXT

**Development.** The first set of questions was too easy: the models scored about the same. It also had a confusing answer
format. I made two kinds harder and fixed the format. On 72 development questions the large model then got 48 right and the
small one 28. The rates were set from that run too: the large model alone managed about 1 a second.

### Does leaving stop a real model?

`results/hang-up.json`. A caller asks the 1.7B model for a 700-token story, streamed, and disconnects after 1 second.
Then llama.cpp's own `/slots` page is asked whether it is still working. HANGUPDETAIL

## Fault check

`make mutants` copies the project, checks that the tests pass, then breaks 20 protections one at a time
([list](../scripts/mutation_check.py), `results/mutations.json`). All 20 are caught. The first run caught 18:

- *The estimate ignores the queue* was missed. The test counted answers, not refusals. It now also checks that nearly
  nobody is admitted and then late.
- *The connection stays open* was missed because the change had no effect: `aiohttp` closes an unread connection on
  `release()` too. It was replaced by leaving out the call.
