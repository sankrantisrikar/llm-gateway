"""Numbers for the routing table, from the single requests in results/routing-*.json."""

from math import comb

from .summary import percentile


def mcnemar(only_one, only_other):
    """Exact two-sided p for paired yes/no results: could this split come from a fair coin?"""
    n, k = only_one + only_other, min(only_one, only_other)
    return min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2**n)


def describe(rows):
    answered = [r for r in rows if r["outcome"] == "answered"]
    share = len(rows)
    return {
        "requests": share,
        "right": sum(r["right"] for r in rows) / share,
        "in_time": len(answered) / share,
        "right_of_answered": sum(r["right"] for r in answered) / max(1, len(answered)),
        "from_large": sum(r["provider"] == "large" for r in answered) / max(1, len(answered)),
        "p95": percentile([r["seconds"] for r in rows if r["outcome"] in ("answered", "late")], 0.95),
    }


def summarize(requests):
    out = []
    for rate in sorted({r["rate"] for r in requests}):
        rows = [r for r in requests if r["rate"] == rate]
        routes = {name: [r for r in rows if r["route"] == name] for name in dict.fromkeys(r["route"] for r in rows)}
        right = {name: {(r["seed"], r["n"]): r["right"] for r in part} for name, part in routes.items()}
        pairs = {}
        for other in sorted(set(routes) - {"adaptive"}):
            wins = sum(ok and not right[other][q] for q, ok in right["adaptive"].items())
            losses = sum(right[other][q] and not ok for q, ok in right["adaptive"].items())
            pairs[other] = {"only_adaptive": wins, "only_other": losses, "p": mcnemar(wins, losses)}
        out.append({"rate": rate, "routes": {name: describe(routes[name]) for name in sorted(routes, reverse=True)},
                    "adaptive_against": pairs})
    return {"rates": out}
