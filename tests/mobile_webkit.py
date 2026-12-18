"""Optional touch-WebKit checks. Only a temporary loopback app with synthetic data is used."""

import os
import secrets
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright
from werkzeug.serving import WSGIRequestHandler, make_server

from openhealth import create_app


class QuietRequests(WSGIRequestHandler):
    def log_request(self, code="-", size="-"):
        pass


class MobileWebKit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, {"OPENHEALTH_OFFLINE": "1", "OPENHEALTH_BIND": "127.0.0.1",
                                     "OPENHEALTH_AI_PROVIDER": "off", "OPENHEALTH_WHISPER": ""})
        env.start()
        self.addCleanup(env.stop)
        server = make_server("127.0.0.1", 0, None, threaded=True, request_handler=QuietRequests)
        self.origin = f"http://127.0.0.1:{server.server_port}"
        server.app = create_app(tmp.name, self.origin)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        self.browser = pw.webkit.launch()
        self.addCleanup(self.browser.close)
        self.errors = []
        self.page = self.touch_page(402, 874)

    def touch_page(self, width, height):
        page = self.browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=3,
                                     is_mobile=True, has_touch=True, timezone_id="America/Los_Angeles")
        page.set_default_timeout(6000)
        page.on("pageerror", lambda exc: self.errors.append(str(exc)))
        return page

    def ready(self, page):
        page.evaluate("() => document.fonts.ready.then(() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))))")

    def snapshot(self, label):
        if folder := os.environ.get("OPENHEALTH_TEST_SHOTS"):
            self.page.screenshot(path=Path(folder).joinpath(label + ".png"), scale="css")

    def check_width(self, page):
        self.ready(page)
        layout = page.evaluate("""() => {
          const overflow = [...document.querySelectorAll('main > *, .panel, .finish, .score, dialog[open], .mobile-nav')]
            .filter(el => el.clientWidth && el.scrollWidth > el.clientWidth + 2)
            .map(el => [el.className, el.clientWidth, el.scrollWidth]);
          return [innerWidth, document.documentElement.scrollWidth, overflow]
        }""")
        self.assertEqual(layout[0], page.viewport_size["width"], layout)
        self.assertLessEqual(layout[1], layout[0], layout)
        self.assertEqual(layout[2], [], layout)

    def test_routes(self):
        routes = ("overview", "running", "races", "fitness", "charts", "trends", "activities", "sleep", "training",
                  "journal", "records", "records/age", "coach", "sources", "settings")
        for w, h in ((402, 874), (874, 402), (320, 568), (390, 844), (430, 932), (768, 1024)):
            self.page.set_viewport_size({"width": w, "height": h})
            for route in routes:
                with self.subTest(width=w, route=route):
                    self.page.goto(self.origin + "/#" + route)
                    self.page.locator(".page." + route.split("/")[0]).wait_for()
                    self.check_width(self.page)
                    if w == 402 and route in ("overview", "trends", "running", "races", "sleep"):
                        self.snapshot(route)
        self.assertEqual(self.errors, [])

    def test_touch_flows(self):
        p = self.page
        p.goto(self.origin)
        p.locator('.quick-history [data-value="steps"]').tap()
        p.locator('[data-action=period][data-value=year]').tap()
        self.assertIn("days recorded", p.locator(".step-summary").inner_text())
        p.locator('.history-periods [data-value=custom]').tap()
        self.check_width(p)
        p.locator('dialog button[type=submit],dialog button.primary').first.tap()
        p.locator('.history-shortcuts [data-value=sleep]').tap()
        p.locator(".sport-plot svg").wait_for()
        self.assertEqual(p.locator(".history-averages > div").count(), 3)
        self.check_width(p)
        p.locator('.mobile-nav [data-action=menu]').tap()
        self.assertEqual(p.locator("dialog .all-nav h4").all_text_contents(), ["Training", "Health"])
        p.locator('dialog a[href="#running"]').tap()
        p.locator('.tabs a[href="#races"]').tap()
        p.locator(".races .finish").first.wait_for()
        self.assertEqual(p.locator(".finish").count(), 4)
        p.locator('button[data-action=setup]:visible').first.tap()
        form = p.locator('form[data-form=setup]')
        password = secrets.token_urlsafe(18)
        form.locator("[name=name]").fill("Test")
        for name in ("password", "confirm"):
            form.locator(f"[name={name}]").fill(password)
        form.locator('button[type=submit]').tap()
        p.locator(".sources").wait_for()
        p.locator(".mobile-add").tap()
        p.locator('dialog [data-action=race-result]').tap()
        self.check_width(p)
        p.locator('dialog input[name=seconds]').fill("23:45")
        p.locator('dialog button[type=submit]').tap()
        p.locator("dialog").wait_for(state="hidden")
        p.goto(self.origin + "/#races")
        self.assertEqual(p.locator(".finish strong").first.inner_text(), "23:45")
        for route, action in (("running", "run-config"), ("settings", "provider"), ("training", "make-plan"),
                              ("sources", "import"), ("records", "entry")):
            with self.subTest(dialog=action, route=route):
                p.goto(self.origin + "/#" + route)
                p.locator(f".{route} button[data-action={action}]").first.tap()
                p.locator("dialog[open]").wait_for()
                self.check_width(p)
                self.assertEqual(p.locator('dialog input:visible, dialog select:visible').evaluate_all(
                    "els=>els.filter(e=>parseFloat(getComputedStyle(e).fontSize)<16).length"), 0)
                p.locator("dialog .modal-head button").tap()
        p.goto(self.origin + "/#journal")
        p.locator('.moods label').nth(3).tap()
        p.locator('.journal textarea').fill("Slow morning.\nBetter after a walk.")
        p.locator('.journal form button[type=submit]').tap()
        self.assertIn("Better after a walk.", p.locator(".journal .line-item .prose").first.inner_text())
        self.assertEqual(p.locator(".journal .line-item .pill").first.inner_text(), "Good")
        self.assertTrue(p.locator('.moods input').nth(3).is_checked())
        self.check_width(p)
        self.assertEqual(self.errors, [])
