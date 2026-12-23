"""Fixed against adaptive routing with two real local models and questions that code can check.

python -m bench.routing --server PATH/llama-server --models DIR            three rounds of about 9 minutes
python -m bench.routing ... --seed 300                                     one round
python -m bench.routing ... --dev                                          one model at a time, development questions
"""

import argparse
import asyncio
import contextlib
import json
import os
import socket
import subprocess
import time
import urllib.request
from pathlib import Path

from sim.users import Arrival, schedule

from .http_users import open_loop
from .machine import about
from .process import gateway
from .questions import is_right, make
from .simulate import RESULTS

MODELS = {
    "large": ("Qwen3-1.7B-Q8_0.gguf", "Qwen/Qwen3-1.7B-GGUF@90862c4b9d2787eaed51d12237eafdfe7c5f6077"),
    "small": ("Qwen3-0.6B-Q8_0.gguf", "Qwen/Qwen3-0.6B-GGUF@23749fefcc72300e3a2ad315e1317431b06b590a"),
}
SLOTS = 2
ROUTES = {"always large": ["large"], "always small": ["small"], "adaptive": ["large", "small"]}
RATES = (0.5, 1.0, 2.0)  # requests per second; the large model alone manages about 1
SEEDS = (300, 301, 302)
SECONDS = 45
PATIENCE = 4.0
ASK = {"temperature": 0, "max_tokens": 120}
WARM_UP = [Arrival(i * 1.0, q, 30.0) for i, (q, _) in enumerate(make(4, "warm-up"))]


@contextlib.contextmanager
def llama(binary, model_file):
    """A llama.cpp server on a free port. Prompt caching is off: runs repeat questions and must not help each other."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    command = [binary, "-m", str(model_file), "--host", "127.0.0.1", "--port", str(port), "-ngl", "99",
               "-c", str(1024 * SLOTS), "-np", str(SLOTS), "--reasoning", "off",
               "--no-cache-prompt", "--cache-ram", "0"]
    process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(240):
            if process.poll() is not None:
                raise SystemExit("llama-server stopped while starting")
            with contextlib.suppress(OSError):
                urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2).close()
                break
            time.sleep(0.5)
        yield f"http://127.0.0.1:{port}/v1"
    finally:
        process.terminate()
        process.wait()


def one_run(models, route, rate, seed):
    """A fresh gateway, a few questions to learn how fast the models are, then the measured traffic."""
    arrivals = schedule(rate, SECONDS, seed, (PATIENCE,))
    questions = make(len(arrivals), seed)
    asked = [Arrival(a.at, text, a.patience) for a, (text, _) in zip(arrivals, questions, strict=True)]
    routes = {"auto": ROUTES[route], "large": ["large"], "small": ["small"]}
    with gateway(models, routes=routes) as url:
        for name in models:
            asyncio.run(open_loop(url, WARM_UP, {**ASK, "model": name}))
        seen, _ = asyncio.run(open_loop(url, asked, ASK))
    return [{"route": route, "rate": rate, "seed": seed, "n": n, "outcome": e.outcome, "seconds": round(e.seconds, 3),
             "provider": e.provider, "right": e.outcome == "answered" and is_right(text, expected)}
            for n, ((e, text), (_, expected)) in enumerate(zip(seen, questions, strict=True))]


def development(models, rate, seconds):
    """How good and how fast is each model alone? Used once to choose the questions, the rates and the patience."""
    questions = make(int(rate * seconds), "dev")
    asked = [Arrival(i / rate, text, 60.0) for i, (text, _) in enumerate(questions)]
    for name in models:
        with gateway({name: models[name]}) as url:
            start = time.monotonic()
            seen, _ = asyncio.run(open_loop(url, asked, ASK))
            took = time.monotonic() - start
        right = [is_right(text, expected) for (_, text), (_, expected) in zip(seen, questions, strict=True)]
        times = sorted(e.seconds for e, _ in seen)
        print(f"{name}: right {sum(right)}/{len(right)}, median {times[len(times) // 2]:.2f} s, all in {took:.1f} s")
        for (_, text), (question, expected), ok in list(zip(seen, questions, right, strict=True))[:12]:
            print("  ", "ok " if ok else "BAD", expected, "|", question[:70], "|", repr((text or "")[-60:]))


def one_round(models, seed):
    rows, order = [], list(ROUTES)
    order = order[seed % 3:] + order[:seed % 3]
    for rate in RATES:
        order.append(order.pop(0))  # change who goes first, so heat or background work favours nobody
        for route in order:
            run = one_run(models, route, rate, seed)
            rows += run
            right = sum(r["right"] for r in run)
            print(f"seed {seed}, {rate}/s, {route}: {right} right in time of {len(run)}", flush=True)
    return rows


def save(seed, facts, rows):
    settings = {"slots": SLOTS, "patience": PATIENCE, "seconds": SECONDS, "seed": seed, "rates": RATES, **ASK}
    lines = ",\n  ".join(json.dumps(row) for row in rows)
    text = f'{{"about": {json.dumps(facts)},\n "settings": {json.dumps(settings)},\n "requests": [\n  {lines}\n]}}\n'
    (RESULTS / f"routing-{seed}.json").write_text(text)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--server", default=os.environ.get("LLAMA_SERVER"), required="LLAMA_SERVER" not in os.environ)
    parser.add_argument("--models", type=Path, default=os.environ.get("MODELS_DIR"))
    parser.add_argument("--seed", type=int, choices=SEEDS)
    parser.add_argument("--dev", action="store_true")
    parser.add_argument("--rate", type=float, default=0.5)
    args = parser.parse_args()
    facts = about()
    version = subprocess.run([args.server, "--version"], capture_output=True, text=True)
    facts["llama_cpp"] = (version.stdout + version.stderr).strip().splitlines()[0]
    facts["models"] = {name: source for name, (_, source) in MODELS.items()}

    with (
        llama(args.server, Path(args.models) / MODELS["large"][0]) as large,
        llama(args.server, Path(args.models) / MODELS["small"][0]) as small,
    ):
        models = {"large": (large, SLOTS), "small": (small, SLOTS)}
        if args.dev:
            return development(models, args.rate, 60)
        for seed in [args.seed] if args.seed else SEEDS:
            save(seed, facts, one_round(models, seed))


if __name__ == "__main__":
    main()
