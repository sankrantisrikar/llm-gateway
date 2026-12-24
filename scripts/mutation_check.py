"""Break one protection at a time and see whether a test notices. Works on a copy. Writes results/mutations.json."""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).parent.parent
TESTS = ["tests/test_parts.py", "tests/test_gateway.py", "tests/test_cache.py", "tests/test_http.py"]
# (what is broken, file, exact text, replacement)
MUTANTS = [
    ("cache ignores the tenant", "cache.py", "[request.tenant, shapes_answer]", "[shapes_answer]"),
    ("sampled answers are shared", "cache.py", 'if request.body.get("temperature") != 0:', "if False:"),
    ("second-choice answers are kept", "core.py", ' and flight.provider == self.routes[flight.request.body["model"]][0].name', ""),
    ("fallback after text was sent", "core.py", "if flight.chunks:\n                    raise", "if False:\n                    raise"),
    ("the model keeps working after the caller left", "core.py", "flight.task.cancel()", "pass"),
    ("the first reader to leave stops the others", "core.py", "if flight.readers == 0 and not flight.done:", "if not flight.done:"),
    ("a stopped flight can still be joined", "core.py", "self._forget(flight)\n                flight.task", "flight.task"),
    ("a shared flight keeps the first deadline", "flight.py", "if deadline > self.deadline:", "if False:"),
    ("a slot is lost when cancelled at handover", "limiter.py", "self._release()  # the slot", "pass  # the slot"),
    ("a newcomer can take a handed-over slot", "limiter.py", "turn.set_result(None)\n                return", "turn.set_result(None)\n                break"),
    ("waiting requests stay with a broken provider", "core.py", "lane.limiter.send_waiting_away()", "pass"),
    ("old failures count against a recovered provider", "breaker.py", "if self.era == self.breaker.era:", "if True:"),
    ("a probe whose caller left blocks all later probes", "breaker.py", "        self.probe_running = False\n        if ok is False:", "        self.probe_running = ok is None\n        if ok is False:"),
    ("many probes at once", "breaker.py", "(self.state == HALF_OPEN and self.probe_running)", "False"),
    ("a bad estimate is never tested again", "estimate.py", "if now - self.measured_at < self.probe_after:", "if True:"),
    ("the estimate ignores the queue", "core.py", "if self.expected_wait() + self.service.cautious <= seconds_left:", "if self.service.cautious <= seconds_left:"),
    ("no first-token timeout", "policy.py", "first_token_timeout: float | None = 1.0", "first_token_timeout: float | None = None"),
    ("a cut-off answer counts as complete", "core.py", 'raise ProviderError("ended without finishing") from None', "return"),
    ("unknown fields are ignored", "request.py", "raise InvalidRequest(f\"Not supported: {', '.join(unknown)}.\")", "pass"),
    ("the connection to the model stays open", "openai.py", "response.close()  # closes", "pass  # closes"),
]


def tests_pass(folder):
    command = [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", *TESTS]
    try:
        return subprocess.run(command, cwd=folder, capture_output=True, timeout=120).returncode == 0
    except subprocess.TimeoutExpired:
        return False


def main():
    outcomes = {}
    with tempfile.TemporaryDirectory() as temp:
        copy = Path(temp) / "copy"
        shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".venv", ".git", "docs", "__pycache__", "out"))
        if not tests_pass(copy):
            raise SystemExit("The tests fail before anything is broken, so nothing can be concluded.")
        for what, name, old, new in MUTANTS:
            path = copy / "gateway" / name
            original = path.read_text()
            if original.count(old) != 1:
                raise SystemExit(f"{what}: the text to replace occurs {original.count(old)} times in {name}")
            path.write_text(original.replace(old, new))
            outcomes[what] = "missed" if tests_pass(copy) else "caught"
            path.write_text(original)
            print(f"{outcomes[what]:7} {what}", flush=True)
    (ROOT / "results/mutations.json").write_text(json.dumps({"control": "passed", "mutants": outcomes}, indent=1) + "\n")
    missed = [what for what, outcome in outcomes.items() if outcome == "missed"]
    print(f"{len(outcomes) - len(missed)} of {len(outcomes)} caught")
    raise SystemExit(bool(missed))


if __name__ == "__main__":
    main()
