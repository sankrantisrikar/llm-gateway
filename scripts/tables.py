"""Write the result tables in the docs, and the chart, from the files in results/.

python scripts/tables.py            rewrite
python scripts/tables.py --check    fail if something differs, change nothing
"""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
from bench.compare_routes import summarize  # noqa: E402

DOCS = [ROOT / "README.md", ROOT / "docs/benchmarks.md"]
CHART = ROOT / "docs/demo/overload.svg"
POLICIES = {"none": "No protection", "simple": "Simple limits", "full": "This gateway"}
SITUATIONS = {
    "load-0.8": "Below capacity (0.8 x)", "load-2.0": "Overload (2 x)",
    "mixed-deadlines": "Overload (1.5 x), deadlines of 1 s and 4 s mixed",
    "half-speed": "Provider at half speed for 20 s", "outage-errors": "Outage: errors at once",
    "outage-hang": "Outage: accepts, never answers", "outage-slow": "Outage: five times slower",
}


def results(name):
    path = ROOT / "results" / f"{name}.json"
    return json.loads(path.read_text()) if path.exists() else None


def routing_results():
    """All rounds together."""
    rounds = [json.loads(path.read_text()) for path in sorted((ROOT / "results").glob("routing-*.json"))]
    return summarize([row for one in rounds for row in one["requests"]])


def table(head, rows):
    is_text = [str(cell)[:1].isalpha() and cell != "gave up" for cell in rows[0]]
    lines = ["| " + " | ".join(head) + " |", "| " + " | ".join("---" if text else "---:" for text in is_text) + " |"]
    return "\n".join(lines + ["| " + " | ".join(map(str, row)) + " |" for row in rows])


def percent(value, digits=1):
    return f"{100 * value:.{digits}f}%"


def seconds(value, patience=2.0):
    """Times at the end of the callers' patience mean that they gave up."""
    return "gave up" if value is not None and value >= patience - 0.0005 else "" if value is None else f"{value:.2f} s"


def p_value(p):
    return "< 0.001" if p < 0.001 else f"{p:.3f}"


def headline():
    scenarios = results("simulation")["scenarios"]
    rows = []
    for name, title in SITUATIONS.items():
        cells = scenarios[name]
        gap = cells["full_minus_simple"]
        rows.append([title, *(percent(cells[p]["in_time"]) for p in POLICIES),
                     f"{100 * gap['difference']:+.1f} ± {100 * gap['margin']:.1f}", p_value(gap["p"])])
    return table(["Answered in time", *POLICIES.values(), "Gateway minus simple, points", "Paired p"], rows)


def overload():
    scenarios = results("simulation")["scenarios"]
    rows = []
    for name, cells in scenarios.items():
        if name.startswith("load-"):
            for policy, title in POLICIES.items():
                c = cells[policy]
                rows.append([f"{name[5:]} x", title, f"{percent(c['in_time'])} ± {100 * c['in_time_margin']:.1f}",
                             f"{c['goodput_per_second']:.1f}", percent(c["refused"]), percent(c["late"]),
                             *(seconds(c[p]) for p in ("p50", "p95", "p99"))])
    return table(["Load", "Policy", "In time", "In time per second", "Refused", "Gave up", "p50", "p95", "p99"], rows)


def situations():
    scenarios = results("simulation")["scenarios"]
    rows = []
    for name, title in SITUATIONS.items():
        if name.startswith("load-"):
            continue
        for policy, policy_title in POLICIES.items():
            c = scenarios[name][policy]
            patience = 4.0 if name == "mixed-deadlines" else 2.0
            rows.append([title, policy_title, f"{percent(c['in_time'])} ± {100 * c['in_time_margin']:.1f}",
                         percent(c["first_choice"]), percent(c["refused"]), percent(c["late"]), percent(c["failed"]),
                         *(seconds(c[p], patience) for p in ("p50", "p95", "p99"))])
    return table(["Situation", "Policy", "In time", "By first choice", "Refused", "Gave up", "Failed",
                  "p50", "p95", "p99"], rows)


def variants():
    rows = results("simulation")["scenarios"]["variants"]
    return table(["Variant", "In time", "Refused", "Gave up", "p95"],
                 [[name, f"{percent(c['in_time'])} ± {100 * c['in_time_margin']:.1f}", percent(c["refused"]),
                   percent(c["late"]), seconds(c["p95"])] for name, c in rows.items()])


def loops():
    rows = []
    for name, c in results("simulation")["loops"].items():
        kind, load = name.split("-")
        rows.append([f"{load} x", {"closed": "Closed loop", "open": "Open loop"}[kind],
                     f"{c['requests'] / c['runs'] / 60:.1f}", *(seconds(c[p], 30.0) for p in ("p50", "p95", "p99"))])
    return table(["Intended load", "Generator", "Sent per second", "p50", "p95", "p99"], rows)


def http():
    data = results("http")
    rows = []
    for name, cells in data["scenarios"].items():
        for policy, title in POLICIES.items():
            real, simulated = cells[policy]["real"], cells[policy]["simulated"]
            rows.append([SITUATIONS[name], title, real["requests"], percent(real["in_time"]),
                         percent(simulated["in_time"]), seconds(real["p95"]), seconds(simulated["p95"])])
    return table(["Situation", "Policy", "Requests", "In time, real HTTP", "In time, simulated",
                  "p95, real HTTP", "p95, simulated"], rows)


def overhead():
    o = results("http")["overhead"]
    through = [f"{o[f'through_gateway_ms_{p}']:.2f} ms" for p in ("p50", "p95")]
    return table(["Path", "p50", "p95"], [["Straight to the instant model", f"{o['direct_ms_p50']:.2f} ms", ""],
                                          ["Through the gateway", *through]])


def routing():
    rows = []
    for row in routing_results()["rates"]:
        for route, c in row["routes"].items():
            rows.append([f"{row['rate']:g}/s", route, c["requests"], percent(c["right"], 0), percent(c["in_time"], 0),
                         percent(c["right_of_answered"], 0), percent(c["from_large"], 0), seconds(c["p95"], 4.0)])
    return table(["Rate", "Route", "Requests", "Right and in time", "In time", "Right, of those answered",
                  "Answered by large", "p95"], rows)


def routing_pairs():
    rows = []
    for row in routing_results()["rates"]:
        for other, pair in row["adaptive_against"].items():
            rows.append([f"{row['rate']:g}/s", other, pair["only_adaptive"], pair["only_other"], p_value(pair["p"])])
    head = ["Rate", "Adaptive against", "Right only with adaptive", "Right only with the other", "McNemar p"]
    return table(head, rows)


def chart():
    scenarios = results("simulation")["scenarios"]
    points = {p: [(16 * float(name[5:]), cells[p]["goodput_per_second"])
                  for name, cells in scenarios.items() if name.startswith("load-")] for p in POLICIES}

    def x(rate):
        return 60 + rate * 11.6

    def y(goodput):
        return 320 - goodput * 15.5

    looks = {"none": ("#a12a22", ""), "simple": ("#526070", ' stroke-dasharray="7 5"'), "full": ("#0e5a63", "")}
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 720 380" font-family="system-ui, sans-serif" '
             'font-size="14" fill="#18222e"><rect width="720" height="380" fill="#fff"/>',
             '<text x="60" y="26" font-weight="600">Answers in time, per second</text>']
    for value in (0, 5, 10, 15):
        parts.append(f'<path d="M60 {y(value)}H640" stroke="#dfe4ea"/><text x="50" y="{y(value) + 5}" '
                     f'text-anchor="end" fill="#526070">{value}</text>')
    parts.append(f'<path d="M{x(16)} {y(17)}V{y(0)}" stroke="#526070" stroke-dasharray="2 4"/>'
                 f'<text x="{x(16) + 6}" y="{y(0) - 8}" fill="#526070">capacity</text>')
    for rate in (0, 8, 16, 24, 32, 40, 48):
        parts.append(f'<text x="{x(rate)}" y="342" text-anchor="middle" fill="#526070">{rate}</text>')
    parts.append('<text x="350" y="366" text-anchor="middle">Requests per second</text>')
    for policy, line in points.items():
        color, dash = looks[policy]
        path = " ".join(f"{x(rate):.1f},{y(goodput):.1f}" for rate, goodput in line)
        parts.append(f'<polyline points="{path}" fill="none" stroke="{color}" stroke-width="3"{dash}/>')
    parts.append(f'<text x="{x(41)}" y="{y(17.1)}" text-anchor="middle" fill="#526070">simple limits</text>'
                 f'<text x="{x(41)}" y="{y(13.6)}" text-anchor="middle" fill="#0e5a63" font-weight="600">'
                 f'this gateway</text>'
                 f'<text x="{x(31)}" y="{y(5)}" fill="#a12a22" font-weight="600">no protection</text></svg>')
    return "\n".join(parts) + "\n"


TABLES = {"headline": headline, "overload": overload, "situations": situations, "variants": variants, "loops": loops,
          "http": http, "overhead": overhead, "routing": routing, "routing-pairs": routing_pairs}


def main():
    check = "--check" in sys.argv
    wanted = {CHART: chart()}
    for path in DOCS:
        wanted[path] = re.sub(
            r"(<!-- table:([\w-]+) -->\n).*?(<!-- end -->)",
            lambda m: f"{m[1]}{TABLES[m[2]]()}\n{m[3]}", path.read_text(), flags=re.DOTALL)
    stale = [str(path.relative_to(ROOT)) for path, text in wanted.items()
             if not path.exists() or path.read_text() != text]
    if check and stale:
        raise SystemExit(f"Out of date: {', '.join(stale)}. Run: make tables")
    if not check:
        for path, text in wanted.items():
            path.write_text(text)
    print("The docs match the results." if check else f"Updated: {', '.join(stale) or 'nothing'}")


if __name__ == "__main__":
    main()
