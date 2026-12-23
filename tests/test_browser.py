"""The page in a real browser, twice: with the gateway running behind it, and as a replay from plain files."""

import functools
import re
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from playwright.sync_api import Error, expect, sync_playwright

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from record_demo import serve_in_background  # noqa: E402

TIMEOUT = 40_000
expect.set_options(timeout=TIMEOUT)


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


@pytest.fixture(scope="module")
def replay():
    server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(ROOT / "docs")))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/demo/"
    server.shutdown()
    server.server_close()


@pytest.fixture(scope="module")
def live():
    return f"http://127.0.0.1:{serve_in_background()}/demo/"


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except Error as problem:
            pytest.skip(f"no browser: {problem.message.splitlines()[0]}")
        yield browser
        browser.close()


@pytest.fixture
def open_page(browser):
    contexts, problems = [], []

    def open_page(url, width=1366, height=850):
        context = browser.new_context(viewport={"width": width, "height": height}, reduced_motion="reduce")
        context.set_default_timeout(TIMEOUT)
        contexts.append(context)
        page = context.new_page()
        page.on("pageerror", lambda e: problems.append(str(e)))
        page.goto(url)
        return page

    yield open_page
    for context in contexts:
        context.close()
    assert problems == []


def fits(page):
    return page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def notice_in_view(page):
    box = page.locator("#notice").bounding_box()
    return box is not None and box["y"] >= -1 and box["y"] + box["height"] < 200


def walk(page, check=lambda: None):
    """Click through every step and return what each one reported."""
    page.locator("#start").click()
    outcomes = []
    while True:
        expect(page.locator("#count")).to_have_text(re.compile(rf"^Step {len(outcomes) + 1} of 7$"))
        expect(page.locator("#next")).to_be_enabled()
        outcomes.append(page.inner_text("#outcome"))
        assert fits(page)
        check()
        page.locator("#next").click()
        if len(outcomes) == 7:
            expect(page.locator("#guide")).to_be_hidden()
            return outcomes


def in_time(outcome):
    """(answered, all) without protection, then with it."""
    pairs = re.findall(r"(\d+) of (\d+)", outcome)
    return [(int(a), int(b)) for a, b in pairs]


@pytest.mark.parametrize("size", [(1366, 850), (390, 844)], ids=["desktop", "phone"])
def test_replay_to_the_end(open_page, replay, size):
    page = open_page(f"{replay}?speed=12", *size)
    expect(page.locator("#notice")).to_contain_text("Recorded replay")
    assert page.evaluate("scrollY") == 0 and notice_in_view(page) and fits(page)

    def label_stays():
        assert notice_in_view(page)

    outcomes = walk(page, label_stays)
    (bare, total), (guarded, same) = in_time(outcomes[1])
    assert total == same and bare < total / 4 and guarded > 0.85 * total
    (bare, total), (guarded, _) = in_time(outcomes[3])
    assert bare < guarded < total  # some had to be refused
    assert "20 answers from 2 calls" in outcomes[5]


def test_live_to_the_end(open_page, live):
    page = open_page(live)
    expect(page.locator("#start")).to_be_enabled()
    expect(page.locator("#notice")).to_be_hidden()
    outcomes = walk(page)
    (bare, total), (guarded, _) = in_time(outcomes[1])
    assert bare < guarded <= total
    assert "20 answers from 2 calls" in outcomes[5]
    stopped = int(re.search(r"stopped at (\d+) of 400", outcomes[4])[1])
    assert 0 < stopped < 200


def test_the_guide_works_from_the_keyboard_and_can_be_restarted(open_page, replay):
    page = open_page(f"{replay}?speed=40")
    expect(page.locator("#start")).to_be_enabled()
    page.locator("#start").focus()
    page.keyboard.press("Enter")
    expect(page.locator("#next")).to_be_enabled()
    page.locator("#next").focus()
    page.keyboard.press("Enter")
    expect(page.locator("#count")).to_have_text("Step 2 of 7")
    page.locator("#close").click()
    expect(page.locator("#guide")).to_be_hidden()
    page.locator("#start").click()
    expect(page.locator("#count")).to_have_text("Step 1 of 7")
    expect(page.locator("#next")).to_be_enabled()
    counted = page.locator(".lane").first.locator("dd.good").inner_text()
    assert f"{counted} of" in page.inner_text("#outcome")


def test_slow_files_keep_the_button_closed(open_page, browser, replay):
    page = open_page("about:blank")
    page.route("**/*.json", lambda route: (time.sleep(0.8), route.continue_()))
    page.goto(f"{replay}?speed=40")
    expect(page.locator("#start")).to_be_disabled()
    expect(page.locator("#start")).to_be_enabled()
    page.locator("#start").click()
    expect(page.locator("#next")).to_be_enabled()


def test_missing_files_and_a_stopped_server_are_explained(open_page, replay, live):
    page = open_page("about:blank")
    page.route("**/recording.json", lambda route: route.fulfill(status=503))
    page.goto(replay)
    expect(page.locator("#problem")).to_contain_text("503")
    page = open_page(live)
    page.route("**/step/1", lambda route: route.abort())
    page.locator("#start").click()
    expect(page.locator("#problem")).to_contain_text("Reload the page")
