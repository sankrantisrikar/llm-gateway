"""python -m demo: the guided demo in your browser."""

import argparse
import asyncio
import webbrowser

from gateway.server import start

from .server import make_app


async def main():
    parser = argparse.ArgumentParser(prog="demo", description=__doc__)
    parser.add_argument("--port", type=int, default=0, help="0 picks a free port")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    runner, port = await start(make_app(), args.port)  # listening from here on
    url = f"http://127.0.0.1:{port}"
    print(f"""
Open {url}/demo/

The same gateway also speaks OpenAI's chat format (simulated models). In another terminal:
  curl -i {url}/v1/chat/completions -H 'Authorization: Bearer demo-alder' -H 'X-Deadline-Ms: 2000' \\
    -d '{{"model": "auto", "messages": [{{"role": "user", "content": "Hello"}}]}}'

Press Ctrl+C to stop.""", flush=True)
    if not args.no_browser:
        webbrowser.open(f"{url}/demo/")
    try:
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nStopped.")
