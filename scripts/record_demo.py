"""Record the guided demo from a real run: the replay's events, the video, the GIF and two screenshots."""

import asyncio
import datetime
import json
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import imageio_ffmpeg
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
from demo.server import make_app  # noqa: E402
from demo.session import STEPS, Session  # noqa: E402
from gateway.server import start  # noqa: E402

MEDIA = ROOT / "docs" / "media"
SIZE = {"width": 1366, "height": 850}
READ_SECONDS = 4


async def record_events():
    """The replay: every event of one session, with its time."""
    session, steps = Session(), {}
    for number in range(1, STEPS + 1):
        steps[number] = [event async for event in session.play(number)]
        await asyncio.sleep(2)  # a short reading pause, as a visitor would make
    recording = {"recorded": datetime.date.today().isoformat(), "steps": steps}
    (ROOT / "docs/demo/recording.json").write_text(json.dumps(recording, separators=(",", ":")) + "\n")


def serve_in_background():
    """Returns the port once the server is listening."""
    ready, found = threading.Event(), []

    async def serve():
        _, port = await start(make_app(), 0)
        found.append(port)
        ready.set()
        await asyncio.Event().wait()

    threading.Thread(target=lambda: asyncio.run(serve()), daemon=True).start()
    ready.wait(20)
    return found[0]


def encode(video):
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    subprocess.run(
        [ffmpeg, "-y", "-loglevel", "error", "-i", video, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "25",
         "-movflags", "+faststart", MEDIA / "demo.mp4"], check=True)
    palette = "[a]palettegen=max_colors=64:stats_mode=diff[p];[b][p]paletteuse=dither=none:diff_mode=rectangle"
    subprocess.run(
        [ffmpeg, "-y", "-loglevel", "error", "-i", video, "-vf",
         f"fps=4,scale=860:-1:flags=lanczos,split[a][b];{palette}", MEDIA / "demo.gif"], check=True)


def record_video(browser, url, folder):
    context = browser.new_context(viewport=SIZE, record_video_dir=folder, record_video_size=SIZE)
    page = context.new_page()
    page.goto(url)
    expect(page.locator("#start")).to_be_enabled()
    page.wait_for_timeout(2500)
    page.locator("#start").click()
    for step in range(1, STEPS + 1):
        expect(page.locator("#count")).to_have_text(f"Step {step} of {STEPS}")
        expect(page.locator("#next")).to_be_enabled(timeout=30_000)
        page.wait_for_timeout(READ_SECONDS * 1000)
        if step == 4:
            page.screenshot(path=MEDIA / "outage.png")
        page.locator("#next").click()
    page.wait_for_timeout(3000)
    context.close()


def record_phone(browser, url):
    page = browser.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2)
    page.goto(url)
    page.locator("#start").click()
    for step in (1, 2):
        expect(page.locator("#count")).to_have_text(f"Step {step} of {STEPS}")
        expect(page.locator("#next")).to_be_enabled(timeout=30_000)
        if step == 1:
            page.locator("#next").click()
    page.wait_for_timeout(500)
    page.screenshot(path=MEDIA / "phone.png")
    page.close()


def main():
    MEDIA.mkdir(parents=True, exist_ok=True)
    asyncio.run(record_events())
    url = f"http://127.0.0.1:{serve_in_background()}/demo/"
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        browser = p.chromium.launch()
        record_video(browser, url, folder)
        record_phone(browser, url)
        encode(next(Path(folder).glob("*.webm")))
        browser.close()
    print(f"Wrote {MEDIA} and docs/demo/recording.json")


if __name__ == "__main__":
    main()
