"""From single experiences to a row of numbers."""

import math
import random
from statistics import fmean, stdev

T_95_19 = 2.093  # Student's t for a 95% interval from 20 runs


def percentile(values, share):
    """The smallest value that at least `share` of the values do not exceed."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(share * len(ordered)) - 1)] if ordered else None


def share(experiences, outcome):
    return sum(e.outcome == outcome for e in experiences) / len(experiences)


def describe(runs, seconds):
    """`runs` holds one list of experiences per seed. Shares are averaged over runs, times are pooled."""
    everyone = [e for run in runs for e in run]
    # A refused caller did not wait for an answer. One who gave up did, so leaving it out would flatter the times.
    waited = [e.seconds for e in everyone if e.outcome in ("answered", "late")]
    told_no = [e.seconds for e in everyone if e.outcome in ("refused", "failed")]
    in_time = [share(run, "answered") for run in runs]
    row = {
        "runs": len(runs),
        "requests": len(everyone),
        "in_time": fmean(in_time),
        "goodput_per_second": sum(e.outcome == "answered" for e in everyone) / seconds / len(runs),
        **{outcome: fmean(share(run, outcome) for run in runs) for outcome in ("refused", "late", "failed")},
        "first_choice": fmean(sum(e.outcome == "answered" and e.provider == "large" for e in r) / len(r) for r in runs),
        **{f"p{n}": percentile(waited, n / 100) for n in (50, 95, 99)},
        "told_no_p95": percentile(told_no, 0.95),
    }
    if len(runs) == 20:
        row["in_time_margin"] = T_95_19 * stdev(in_time) / math.sqrt(20)
    return {name: round(v, 4) if isinstance(v, float) else v for name, v in row.items()}


def paired(ours, theirs, rounds=20_000):
    """Mean difference in the share answered in time, run by run, with a sign-flip test."""
    gaps = [share(a, "answered") - share(b, "answered") for a, b in zip(ours, theirs, strict=True)]
    rng = random.Random(0)
    seen = abs(fmean(gaps))
    extreme = sum(abs(fmean(g if rng.random() < 0.5 else -g for g in gaps)) >= seen - 1e-12 for _ in range(rounds))
    margin = T_95_19 * stdev(gaps) / math.sqrt(len(gaps)) if len(gaps) == 20 else None
    return {"difference": round(seen if fmean(gaps) >= 0 else -seen, 4),
            "margin": margin and round(margin, 4), "p": round((extreme + 1) / (rounds + 1), 5)}
