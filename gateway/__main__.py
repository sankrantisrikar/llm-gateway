"""python -m gateway config/local.json --port 8080"""

import argparse
import asyncio

from . import config, server
from .policy import POLICIES


async def main():
    parser = argparse.ArgumentParser(prog="gateway", description="Run the gateway on this computer.")
    parser.add_argument("config")
    parser.add_argument("--port", type=int, default=0, help="0 picks a free port")
    parser.add_argument("--policy", choices=POLICIES)
    args = parser.parse_args()
    gateway, keys, deadline = config.load(args.config, args.policy)
    runner, port = await server.start(server.make_app(gateway, keys, deadline), args.port)
    print(f"http://127.0.0.1:{port}/v1", flush=True)
    try:
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()
        for lane in gateway.lanes.values():
            await lane.provider.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Stopped.")
