"""Start another program of this repository and stop it again."""

import contextlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).parent.parent


@contextlib.contextmanager
def program(*args):
    """Runs `python -m ...` and yields the address it prints once it is listening."""
    process = subprocess.Popen([sys.executable, "-m", *map(str, args)], stdout=subprocess.PIPE, text=True, cwd=ROOT)
    try:
        address = process.stdout.readline().strip()
        if not address:
            raise RuntimeError(f"{args[0]} did not start")
        yield address
    finally:
        process.terminate()
        process.wait()


@contextlib.contextmanager
def gateway(models, policy="full", routes=None):
    """`models` maps a name to (address, slots)."""
    providers = [{"name": name, "base_url": url, "model": name, "slots": n} for name, (url, n) in models.items()]
    settings = {"providers": providers, "routes": routes or {"auto": list(models)}, "keys": {"bench": "bench"}}
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "config.json"
        path.write_text(json.dumps(settings))
        with program("gateway", path, "--policy", policy) as address:
            yield address
