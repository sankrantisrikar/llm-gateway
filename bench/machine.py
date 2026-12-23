"""Where and when a result was made."""

import datetime
import importlib.metadata
import os
import platform
import subprocess


def _output(*command):
    try:
        return subprocess.run(command, capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def about():
    return {
        "date": datetime.date.today().isoformat(),
        "commit": _output("git", "rev-parse", "--short", "HEAD"),
        "uncommitted_changes": bool(_output("git", "status", "--porcelain", "-uno", "--", "gateway", "sim", "bench")),
        "machine": _output("sysctl", "-n", "machdep.cpu.brand_string") or platform.processor() or platform.machine(),
        "cores": os.cpu_count(),
        "system": platform.platform(),
        "python": platform.python_version(),
        "aiohttp": importlib.metadata.version("aiohttp"),
        "load_average_at_start": [round(x, 1) for x in os.getloadavg()],
    }
