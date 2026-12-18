"""Run explicitly in the desktop build environment after freezing the application."""

import base64
import hashlib
import json
import os
import plistlib
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.request import urlopen

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from desktop import launcher, updates


class DesktopTest(unittest.TestCase):
    def test_frozen_app_serves_a_private_vault_without_python_or_cwd_assets(self):
        default = "OpenHealth/OpenHealth.exe" if sys.platform == "win32" else "OpenHealth.app/Contents/MacOS/OpenHealth"
        executable = Path(os.environ.get("OPENHEALTH_TEST_EXECUTABLE", "dist/" + default)).resolve()
        with tempfile.TemporaryDirectory() as tmp:
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            origin = f"http://127.0.0.1:{port}"
            env = dict(os.environ, OPENHEALTH_PORT=str(port), OPENHEALTH_ORIGIN=origin, OPENHEALTH_DATA=tmp,
                       OPENHEALTH_OFFLINE="1", OPENHEALTH_BACKUPS="", OPENHEALTH_TAILSCALE_SERVE="")
            child = subprocess.Popen([executable, "--background"], env=env, cwd=tmp)
            try:
                deadline = time.monotonic() + 30
                while True:
                    self.assertIsNone(child.poll(), "The desktop process exited during startup.")
                    try:
                        with urlopen(origin + "/api/session", timeout=1) as response:
                            session = json.load(response)
                        break
                    except OSError:
                        if time.monotonic() >= deadline:
                            raise
                        time.sleep(.2)
                self.assertFalse(session["configured"] or session["setup_code"])
                self.assertTrue((Path(tmp) / "vault.key").is_file())
                for resource in ("/", "/static/imports.js", "/static/fonts/nunito-latin.woff2",
                                 "/api/sample?tz=America%2FLos_Angeles"):
                    with urlopen(origin + resource, timeout=10) as response:
                        self.assertTrue(response.read())
                self.assertIsNone(child.poll())
            finally:
                child.terminate()
                child.wait(timeout=10)

    def test_login_item_is_opt_in_and_suppresses_the_browser(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(sys, "platform", "darwin"), \
                patch.object(launcher, "AGENT", Path(tmp) / "test.plist"):
            self.assertFalse(launcher.login_item())
            launcher.login_item(True)
            self.assertEqual(plistlib.loads(launcher.AGENT.read_bytes())["ProgramArguments"], [sys.executable, "--background"])
            launcher.login_item(False)
            self.assertFalse(launcher.login_item())

    def test_only_signed_updates_for_this_platform_are_downloaded(self):
        key = Ed25519PrivateKey.generate()
        public = key.public_key().public_bytes_raw()
        channel, name = "win-x64", "OpenHealth-1.2.3-win-x64-full.nupkg"
        data = secrets.token_bytes(128)
        asset = dict(PackageId=updates.APP_ID, Version="1.2.3", Type="Full", FileName=name,
                     SHA256=hashlib.sha256(data).hexdigest())
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,
                OPENHEALTH_VERSION="1.2.3", OPENHEALTH_UPDATE_PUBLIC_KEY=base64.b64encode(public).decode(),
                OPENHEALTH_UPDATE_PRIVATE_KEY=base64.b64encode(key.private_bytes_raw()).decode()), \
                patch.object(updates.velopack, "UpdateManager") as manager, patch.object(updates.requests, "get") as get:
            folder = Path(tmp)
            (folder / name).write_bytes(data)
            (folder / f"releases.{channel}.json").write_text(json.dumps({"Assets": [asset]}))
            updates.sign(folder, channel)
            get.return_value.content = (folder / (name + ".sig")).read_bytes()
            candidate = SimpleNamespace(IsDowngrade=False, TargetFullRelease=SimpleNamespace(**asset))
            manager.return_value.check_for_updates.return_value = candidate
            with self.assertRaises(InvalidSignature):
                updates.download("osx-arm64", public)
            candidate.TargetFullRelease.SHA256 = "0" * 64
            with self.assertRaises(InvalidSignature):
                updates.download(channel, public)
            manager.return_value.download_updates.assert_not_called()
            candidate.TargetFullRelease.SHA256 = asset["SHA256"]
            self.assertEqual(updates.download(channel, public), "1.2.3")
            manager.return_value.download_updates.assert_called_once_with(candidate)
