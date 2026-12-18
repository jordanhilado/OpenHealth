"""Optional WebKit checks. Only a temporary loopback app with synthetic data is used."""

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


def contrast(a, b):
    def luminance(rgb):
        values = [v / 255 for v in rgb]
        linear = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in values]
        return sum(v * weight for v, weight in zip(linear, (.2126, .7152, .0722)))
    low, high = sorted((luminance(a), luminance(b)))
    return (high + .05) / (low + .05)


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

    def test_loading_rings(self):
        p = self.page
        pending = []
        p.route("**/api/session", lambda route: pending.append(route))
        with p.expect_request("**/api/session"):
            p.goto(self.origin)
        loader = p.get_by_role("status", name="Loading OpenHealth")
        for w, h, motion in ((320, 568, "no-preference"), (874, 402, "reduce"), (1280, 800, "no-preference")):
            p.set_viewport_size({"width": w, "height": h})
            p.emulate_media(reduced_motion=motion)
            self.check_width(p)
            moving = loader.evaluate("el => el.getAnimations({subtree: true}).some(a => a.playState === 'running')")
            self.assertEqual(moving, motion == "no-preference")
            # Check the moving arcs, not just the SVG: a wrong rotation origin swings them out of their tracks.
            centers = loader.locator("use").evaluate_all("""arcs => arcs.map(arc => {
              const box = arc.getBoundingClientRect()
              return [box.x + box.width / 2, box.y + box.height / 2]
            })""")
            self.assertEqual(len(centers), 5)
            for x, y in centers:
                self.assertAlmostEqual(x, w / 2, delta=1)
                self.assertAlmostEqual(y, h / 2, delta=1)
        pending.pop().continue_()
        p.locator(".page.overview").wait_for()
        self.assertFalse(loader.is_visible())

    def test_overview_goal_stack(self):
        p = self.page
        p.goto(self.origin)
        p.locator(".quick-history").wait_for()
        for width, single_row in ((320, False), (402, False), (584, True), (1280, True)):
            with self.subTest(width=width):
                p.set_viewport_size({"width": width, "height": 874})
                self.check_width(p)
                hrv, sleep, age, steps, calories = p.locator(".quick-history :is(button, a)").evaluate_all(
                    "els => els.map(el => el.getBoundingClientRect().toJSON())")
                self.assertEqual(hrv["top"], sleep["top"])
                self.assertEqual(hrv["top"] == age["top"], single_row)
                self.assertLess(age["right"], steps["left"])
                self.assertEqual(age["top"], steps["top"])
                self.assertEqual(steps["left"], calories["left"])
                self.assertEqual(steps["right"], calories["right"])
                self.assertLess(steps["bottom"], calories["top"])
                self.assertEqual(age["bottom"], calories["bottom"])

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

    def create_vault(self):
        p = self.page
        p.locator('button[data-action=setup]:visible').first.tap()
        form = p.locator('form[data-form=setup]')
        password = secrets.token_urlsafe(18)
        form.locator("[name=name]").fill("Test")
        for name in ("password", "confirm"):
            form.locator(f"[name={name}]").fill(password)
        form.locator('button[type=submit]').tap()
        key = p.locator('#recovery-key').inner_text()
        self.check_width(p)
        p.locator('dialog .btn.primary[data-action=close]').tap()
        p.locator(".sources").wait_for()
        return key

    def test_theme_gallery_and_contrast(self):
        p = self.page
        p.goto(self.origin + "/#settings")
        radios = p.get_by_role("radio")
        radios.first.wait_for()
        self.assertGreaterEqual(radios.count(), 10)
        p.wait_for_selector('link[rel=icon][href^="data:"]', state="attached")
        for mode, width in (("dark", 320), ("light", 1280)):
            p.set_viewport_size({"width": width, "height": 880})
            p.locator("select[name=theme]").select_option(mode)
            logos, icons = set(), set()
            for radio in radios.all():
                with self.subTest(mode=mode, palette=radio.get_attribute("value")):
                    radio.check()
                    self.check_width(p)
                    # Ask the browser to resolve custom properties and color-mix into sRGB.
                    colors = p.evaluate("""() => {
                      const ctx = document.createElement('canvas').getContext('2d')
                      const node = document.createElement('span')
                      document.body.append(node)
                      const read = name => {
                        node.style.color = `var(--${name})`
                        ctx.fillStyle = getComputedStyle(node).color
                        ctx.fillRect(0, 0, 1, 1)
                        return [...ctx.getImageData(0, 0, 1, 1).data].slice(0, 3)
                      }
                      const keys = ['ink', 'key', 'muted', 'soft', 'bg', 'surface', 'raised', 'hover', 'brand', 'glow',
                        'action', 'on-ink', 'axis', 'positive', 'tip-ink', 'tip-bg', 'error-ink', 'error-bg', 'warn-ink', 'warn-bg',
                        'stage-light', 'stage-deep', 'stage-rem', 'stage-awake', 'season-1', 'season-2', 'season-3', 'season-4',
                        'series-1', 'series-2', 'series-3', 'series-4', 'series-5']
                      const colors = Object.fromEntries(keys.map(name => [name, read(name)]))
                      node.remove()
                      return colors
                    }""")
                    for text in ("ink", "key", "muted", "soft", "brand"):
                        for surface in ("bg", "surface", "raised", "hover"):
                            self.assertGreaterEqual(contrast(colors[text], colors[surface]), 4.5, (text, surface))
                    for text, surface in (("on-ink", "action"), ("axis", "surface"), ("positive", "surface"), ("warn-ink", "warn-bg"),
                                          ("error-ink", "error-bg"), ("tip-ink", "tip-bg")):
                        self.assertGreaterEqual(contrast(colors[text], colors[surface]), 4.5, (text, surface))
                    for role, color in colors.items():
                        if role.startswith(("series-", "stage-", "season-")):
                            self.assertGreaterEqual(contrast(color, colors["surface"]), 3, role)
                    for group in ("series-", "stage-", "season-"):
                        marks = [tuple(color) for role, color in colors.items() if role.startswith(group)]
                        self.assertEqual(len(set(marks)), len(marks), group)
                    self.assertGreaterEqual(contrast(colors["glow"], colors["surface"]), 3)
                    self.assertGreaterEqual(contrast(colors["glow"], colors["bg"]), 3)
                    self.assertEqual(p.locator("html").get_attribute("data-palette"), radio.get_attribute("value"))
                    logos.add(p.locator(".brand .brand-mark").evaluate("el => getComputedStyle(el).backgroundImage"))
                    icons.add(p.locator('link[rel=icon]').get_attribute("href"))
            self.assertEqual(len(logos), radios.count())
            self.assertEqual(len(icons), radios.count())
        self.assertEqual(self.errors, [])

    def test_palette_preview_save_and_system_switch_on_lock_screen(self):
        p = self.page
        p.emulate_media(color_scheme="light")
        p.goto(self.origin)
        self.create_vault()
        p.goto(self.origin + "/#settings")
        p.get_by_role("radio", name="Wild Rose").check()
        p.goto(self.origin + "/#overview")
        p.locator(".overview .rings").wait_for()
        self.assertEqual(p.locator("html").get_attribute("data-palette"), "trailhead")
        p.goto(self.origin + "/#settings")
        p.get_by_role("radio", name="Night Swim").check()
        p.locator('form[data-form=profile] button[type=submit]').tap()
        p.get_by_text("Settings saved", exact=True).wait_for()
        p.reload()
        p.locator(".theme-grid").wait_for()
        self.assertTrue(p.get_by_role("radio", name="Night Swim").is_checked())
        p.locator('.settings [data-action=logout]').tap()
        p.locator(".login").wait_for()
        self.assertEqual(p.locator("html").get_attribute("data-palette"), "night-swim")
        theme = p.locator('meta[name=theme-color]')
        light = theme.get_attribute("content")
        p.emulate_media(color_scheme="dark")
        p.wait_for_selector("html.dark")
        self.assertNotEqual(theme.get_attribute("content"), light)
        self.assertEqual(p.locator("html").get_attribute("data-palette"), "night-swim")
        self.assertEqual(self.errors, [])

    def test_onboarding_guides_and_recovery(self):
        p = self.page
        p.goto(self.origin)
        key = self.create_vault()
        p.locator('.sources button[data-action=import]').first.tap()
        p.locator('dialog input[type=file]').set_input_files(
            {"name": "steps.csv", "mimeType": "text/csv", "buffer": b"day,steps\n2026-04-11,4650\n"})
        for option in ("garmin", "strava", "trainingpeaks", "coros", "apple"):
            p.locator(f'dialog [data-action=import-source][data-value={option}]').tap()
            self.check_width(p)
        p.locator('dialog button[type=submit]').tap()
        p.locator('dialog [data-action=latest]').wait_for()
        p.locator('dialog .modal-head button').tap()
        p.goto(self.origin + "/#sources/shortcut")
        p.locator('dialog button[data-action=phone]').tap()
        p.get_by_role("heading", name="Connect your phone").wait_for()
        self.assertIn("Tailscale", p.locator("dialog").inner_text())
        self.assertEqual(p.request.get(self.origin + "/api/clients").json(), [])
        p.goto(self.origin + "/#settings")
        p.locator('.settings [data-action=logout]').tap()
        p.locator('[data-action=recover]').tap()
        p.locator('[name=recovery_key]').fill(key)
        new = secrets.token_urlsafe(18)
        for name in ("password", "confirm"):
            p.locator(f"dialog [name={name}]").fill(new)
        p.locator('dialog button[type=submit]').tap()
        self.assertNotEqual(p.locator('#recovery-key').inner_text(), key)
        self.assertEqual(p.request.get(self.origin + "/api/state").json()["days"][0]["steps"], 4650)
        self.assertEqual(self.errors, [])

    def test_touch_flows(self):
        p = self.page
        p.goto(self.origin)
        steps = p.locator('[data-action="metric-info"][data-value="steps"]')
        steps.tap()
        p.locator('#modal [data-action=coach-attach]').tap()
        self.assertIn("Day log", p.locator("#coach-panel .coach-chip").inner_text())
        p.locator('[data-action=coach-close]').tap()
        steps.tap()
        p.locator('#modal [data-action=explore]').tap()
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
        p.locator("dialog").wait_for(state="hidden")
        p.locator('.running .tabs a[href="#races"]').tap()
        p.locator(".races .finish").first.wait_for()
        self.assertEqual(p.locator(".finish").count(), 4)
        self.create_vault()
        p.locator(".mobile-add").tap()
        p.locator('dialog [data-action=race-result]').tap()
        self.check_width(p)
        p.locator('dialog input[name=seconds]').fill("23:45")
        p.locator('dialog button[type=submit]').tap()
        p.get_by_text("Race result saved", exact=True).wait_for()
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

    def test_desktop_coach_motion(self):
        p = self.browser.new_page(viewport={"width": 1440, "height": 900}, reduced_motion="no-preference")
        p.goto(self.origin + "/#coach")
        trigger = p.locator("[data-action=open-coach]")
        motion = trigger.evaluate("""async button => {
          button.click()
          const panel = document.querySelector('#coach-panel')
          const start = panel.getBoundingClientRect()
          await Promise.all(panel.getAnimations().map(a => a.finished))
          const end = panel.getBoundingClientRect()
          return [start.left >= innerWidth, start.top === end.top, end.right < innerWidth,
                  end.top > 0 && end.bottom < innerHeight, parseFloat(getComputedStyle(panel).borderRadius) > 0]
        }""")
        self.assertTrue(all(motion), motion)
        p.locator("#question").fill("Keep this draft")
        trigger.evaluate("""button => {
          document.querySelector('[data-action=coach-close]').click()
          button.click()
        }""")
        self.ready(p)
        self.assertEqual(p.locator("#question").input_value(), "Keep this draft")
        p.keyboard.press("Escape")
        p.locator("#coach-panel").wait_for(state="detached")
        p.emulate_media(reduced_motion="reduce")
        trigger.click()
        self.assertEqual(p.locator("#coach-panel").evaluate("el => el.getAnimations().length"), 0)

    def test_coach_panel(self):
        p = self.page
        for path, body in (("setup", {"name": "Test", "password": secrets.token_urlsafe(18)}),
                           ("entries", {"day": "2026-04-10", "kind": "daily", "hrv": 55, "sleep": 462}),
                           ("entries", {"day": "2026-04-10", "kind": "activity", "sport": "Run",
                                        "title": "River trail", "duration": 55, "distance": 9})):
            response = p.request.post(self.origin + "/api/" + path, headers={"X-OpenHealth": "1"}, data=body)
            self.assertTrue(response.ok)
        p.goto(self.origin + "/#activities")
        p.locator(".activities [data-action=activity]").first.tap()
        p.locator("#modal [data-action=coach-attach]").tap()
        panel = p.locator("#coach-panel")
        self.assertIn("River trail", panel.locator(".coach-chip").inner_text())
        panel.locator("#question").fill("Compare @")
        panel.locator('[role=combobox]').fill("HRV")
        self.check_width(p)
        panel.locator('[role=option]').tap()
        panel.locator(".coach-picker .btn").tap()
        self.assertEqual(panel.locator(".coach-chip").count(), 2)
        panel.locator("button[type=submit]").tap()
        answer = panel.locator(".coach-turn .coach-copy").inner_text()
        self.assertIn("River trail", answer)
        self.assertIn("55 ms", answer)
        panel.locator("#question").fill("I prefer early runs.")
        panel.locator("#question").press("Enter")
        panel.locator(".coach-turn").nth(1).wait_for()
        panel.locator("[data-action=coach-memory]").tap()
        self.assertIn("early runs", p.locator("#modal .coach-copy").inner_text())
        p.locator("#modal [data-action=coach-edit]").tap()
        p.locator("#modal textarea").fill("**My notes** <img src=x>")
        p.locator("#modal button[type=submit]").tap()
        self.assertIn("<img src=x>", p.locator("#modal .coach-copy").inner_text())
        self.assertEqual(p.locator("#modal img").count(), 0)
        p.locator("#modal [data-action=close]").tap()
        panel.locator("[data-action=coach-history]").tap()
        panel.locator("[data-action=coach-pin]").tap()
        panel.locator('[aria-label="Unpin conversation"]').wait_for()
        panel.locator("[data-action=coach-rename]").tap()
        p.locator("#modal input[name=title]").fill("Trail comparison")
        p.locator("#modal button[type=submit]").tap()
        panel.get_by_text("Trail comparison", exact=True).wait_for()
        p.goto(self.origin + "/#coach")
        p.reload()
        p.locator(".coach [data-action=coach-resume]").tap()
        self.assertEqual(panel.locator("#chat-title").inner_text(), "Trail comparison")
        self.assertEqual(panel.locator(".coach-turn").count(), 2)
        self.assertEqual(panel.locator(".coach-chip").count(), 2)
        self.check_width(p)
        panel.locator("[data-action=coach-history]").tap()
        panel.locator("[data-action=coach-delete]").tap()
        p.locator("#modal [data-action=confirm]").tap()
        panel.locator(".empty").wait_for()
        self.assertEqual(self.errors, [])
