import io
import json
import os
import secrets
import tempfile
import unittest
from contextlib import chdir, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from openhealth import create_app, server_origin, store
from openhealth.__main__ import main


class LaunchTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.enterContext(chdir(self.root))
        self.enterContext(patch.dict(os.environ, {"OPENHEALTH_BIND": "127.0.0.1", "OPENHEALTH_PORT": "8791",
                                                   "OPENHEALTH_OFFLINE": "1"}))
        os.environ.pop("OPENHEALTH_DATA", None)
        os.environ.pop("OPENHEALTH_ORIGIN", None)
        os.environ.pop("OPENHEALTH_TAILSCALE_SERVE", None)
        os.environ.pop("OPENHEALTH_SETUP_CODE", None)
        self.default = self.root / "user" / "OpenHealth"
        self.enterContext(patch("openhealth.store.user_data_path", return_value=self.default))

    def cli(self, *args, interactive=False):
        with patch("sys.argv", ["openhealth", *args]), redirect_stdout(io.StringIO()) as output:
            output.isatty = lambda: interactive
            main()
            return output.getvalue().strip()

    def test_stable_vault_across_launch_directories_and_commands(self):
        self.assertEqual(self.cli("data-dir"), str(self.default))
        self.assertFalse(self.default.exists())
        app = create_app()
        self.assertEqual(app.config["DATA"], self.default)
        self.assertEqual(app.config["ORIGIN"], "http://127.0.0.1:8791")
        with chdir(self.root / "user"):
            self.assertEqual(store.data_directory(), self.default)
        legacy = self.root / "data"
        store.initialize(legacy)
        with self.assertRaisesRegex(RuntimeError, "OPENHEALTH_DATA"):
            store.data_directory()
        with patch.dict(os.environ, OPENHEALTH_DATA="data"):
            self.assertEqual(self.cli("data-dir"), str(legacy))
            self.assertEqual(create_app().config["DATA"], legacy)

    def test_existing_source_install_stays_on_legacy_vault(self):
        legacy = self.root / "data"
        store.initialize(legacy)
        self.assertEqual(create_app().config["DATA"], legacy)
        self.assertFalse(self.default.exists())

    def test_packaged_dashboard_and_fonts_are_served(self):
        browser = create_app(origin="http://localhost").test_client()
        for asset in ("/", "/static/app.js", "/static/style.css", "/static/theme.js", "/static/palettes.css", "/static/app.webmanifest",
                      "/static/touch-icon.png", "/static/mark.svg", "/static/fonts/nunito-latin.woff2"):
            with self.subTest(asset=asset), browser.get(asset) as response:
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.data)

    def test_private_serve_origin_and_authenticated_phone_links(self):
        host = "openhealth-1.example.ts.net"
        origin = "https://" + host
        status = self.root / "status.json"
        code = secrets.token_urlsafe(24)
        with patch.dict(os.environ, OPENHEALTH_TAILSCALE_SERVE=str(status), OPENHEALTH_SETUP_CODE=code):
            for config in ({}, {"Web": {"example.org:443": {}}}, {"Web": {host + ":443": {}, "another": {}}},
                           {"Web": {host + ":443": {}}, "AllowFunnel": {host + ":443": True}}):
                status.write_text(json.dumps(config))
                with self.assertRaises(RuntimeError):
                    server_origin()
            status.write_text(json.dumps({"Web": {host + ":443": {}}, "AllowFunnel": {host + ":443": False}}))
            app = create_app()
            self.assertEqual(app.config["ORIGIN"], origin)
            client = app.test_client()
            self.assertEqual(client.get("/api/phone", base_url=origin).status_code, 401)
            response = client.post("/api/setup", base_url=origin, headers={"X-OpenHealth": "1", "Origin": origin},
                                   json={"name": "Test", "password": secrets.token_urlsafe(20), "code": code})
            self.assertEqual(response.status_code, 200)
            self.assertIn("Secure", response.headers["Set-Cookie"])
            link = client.get("/api/phone?url=https://other.example", base_url=origin)
            self.assertEqual(link.json["url"], origin + "/")
            self.assertTrue(link.json["qr"].startswith("data:image/png;base64,"))
            self.assertNotIn(code.encode(), link.data)
            self.assertEqual(link.headers["Cache-Control"], "no-store")
            self.assertEqual(client.get("/api/phone?shortcut=1", base_url=origin).json["url"],
                             origin + "/#sources/shortcut")
            with self.assertLogs(app.logger, "WARNING") as log:
                self.assertEqual(client.get("/", base_url="http://localhost").status_code, 400)
            self.assertIn(host, log.output[0])
            self.assertIn("localhost", log.output[0])
            create_app()
            self.assertFalse((self.default / "setup-code").exists())

    def test_short_managed_setup_code_is_not_accepted(self):
        with patch.dict(os.environ, OPENHEALTH_BIND="0.0.0.0", OPENHEALTH_SETUP_CODE="short"):
            with self.assertRaisesRegex(RuntimeError, "OPENHEALTH_SETUP_CODE"):
                create_app()
            self.assertFalse((self.default / "setup-code").exists())

    @patch("openhealth.__main__.create_server")
    @patch("openhealth.__main__.webbrowser.open")
    def test_browser_opens_only_for_interactive_local_launch(self, browser, server):
        self.cli(interactive=True)
        browser.assert_called_once_with("http://127.0.0.1:8791")
        browser.reset_mock()
        self.cli()
        self.cli("--no-browser", interactive=True)
        self.cli("serve", "--no-browser", interactive=True)
        with patch.dict(os.environ, OPENHEALTH_ORIGIN="https://health.example.org"):
            self.cli(interactive=True)
        server.side_effect = OSError("Address already in use")
        with self.assertRaises(SystemExit), patch("sys.stderr", new=io.StringIO()):
            self.cli(interactive=True)
        browser.assert_not_called()

    @patch("openhealth.__main__.create_server")
    @patch("openhealth.__main__.webbrowser.open")
    def test_nonlocal_bind_keeps_one_time_code_out_of_logs(self, browser, server):
        with patch.dict(os.environ, OPENHEALTH_BIND="0.0.0.0"):
            output = self.cli(interactive=True)
            app = server.call_args.args[0]
        browser.assert_not_called()
        code = self.cli("setup-code")
        self.assertTrue(code)
        self.assertNotIn(code, output)
        self.assertIn("setup-code", output)
        client = app.test_client()
        origin = app.config["ORIGIN"]
        self.assertTrue(client.get("/api/session", base_url=origin).json["setup_code"])
        fields = {"name": "Test", "password": "a test passphrase"}
        def submit():
            return client.post("/api/setup", base_url=origin, json=fields, headers={"X-OpenHealth": "1"})
        self.assertEqual(submit().status_code, 403)
        with patch.object(Path, "read_text", return_value=""):
            self.assertEqual(submit().status_code, 403)
        fields["code"] = f" {code}\n"
        self.assertEqual(submit().status_code, 200)
        self.assertEqual(client.get("/api/phone", base_url=origin).json, {"url": None, "qr": None})
        self.assertFalse((self.default / "setup-code").exists())
        with self.assertRaises(SystemExit), patch("sys.stderr", new=io.StringIO()):
            self.cli("setup-code")
