"""Windowless launcher for the Windows tray and macOS menu bar."""

import os
import plistlib
import socket
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path
from urllib.parse import urlsplit

import velopack

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
LABEL = "io.github.jordanhilado.OpenHealth"
AGENT = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
PUBLIC_KEY = Path(sys._MEIPASS) / "updates.pub" if getattr(sys, "frozen", False) else None


def login_item(enabled=None):
    exe = Path(sys.executable)
    if sys.platform == "win32":
        import winreg

        stub = exe.parent.parent / exe.name
        if exe.parent.name == "current" and stub.is_file():
            exe = stub
        command = subprocess.list2cmdline([str(exe), "--background"])
        if enabled:
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, LABEL, 0, winreg.REG_SZ, command)
        else:
            access = winreg.KEY_READ if enabled is None else winreg.KEY_READ | winreg.KEY_SET_VALUE
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, access) as key:
                    registered = winreg.QueryValueEx(key, LABEL)[0]
                    if enabled is None:
                        return registered == command
                    if registered == command:
                        winreg.DeleteValue(key, LABEL)
            except FileNotFoundError:
                return False
    elif enabled is None:
        return AGENT.is_file()
    elif enabled:
        AGENT.parent.mkdir(parents=True, exist_ok=True)
        AGENT.write_bytes(plistlib.dumps({"Label": LABEL, "ProgramArguments": [str(exe), "--background"],
                                         "RunAtLoad": True}))
    else:
        AGENT.unlink(missing_ok=True)


def alert(message):
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, message, "OpenHealth", 0x10)
    else:
        from AppKit import NSAlert
        dialog = NSAlert.alloc().init()
        dialog.setMessageText_("OpenHealth")
        dialog.setInformativeText_(message)
        dialog.runModal()


def desktop():
    import platform

    import pystray
    from cryptography.exceptions import InvalidSignature
    from PIL import Image
    from pystray import Menu, MenuItem

    import openhealth
    from desktop import updates
    from openhealth.__main__ import serving

    os.umask(0o077)
    os.environ["OPENHEALTH_BIND"] = "127.0.0.1"
    origin = openhealth.server_origin()
    port = int(os.environ.get("OPENHEALTH_PORT", urlsplit(origin).port or 8787))
    # Reserve the port before initializing SQLite: a duplicate launch must not
    # mark the running instance's in-progress sync as interrupted.
    with socket.socket() as listener:
        try:
            listener.bind(("127.0.0.1", port))
        except OSError as exc:
            raise RuntimeError(f"Cannot listen on port {port}. If OpenHealth is running, open it from its tray icon.") from exc
        listener.listen()
        app = openhealth.create_app(origin=origin)
        origin = app.config["ORIGIN"]
        root = app.config["DATA"]
        auto = root / "auto-update"
        channel = "win-x64" if sys.platform == "win32" else "osx-" + ("arm64" if platform.machine() == "arm64" else "x64")
        check = threading.Event()
        status = f"OpenHealth {openhealth.__version__}"
        can_update = PUBLIC_KEY is not None and PUBLIC_KEY.is_file() and os.environ.get("OPENHEALTH_OFFLINE") != "1"

        def open_dashboard():
            if not webbrowser.open(origin):
                alert(f"Open {origin} in a browser on this computer.")

        def toggle_login(icon, item):
            try:
                login_item(not item.checked)
            except OSError as exc:
                alert(f"Could not change login settings: {exc}")

        def toggle_auto(icon, item):
            try:
                if item.checked:
                    auto.unlink(missing_ok=True)
                else:
                    auto.touch(mode=0o600)
                    check.set()
            except OSError as exc:
                alert(f"Could not change update settings: {exc}")

        def update_loop(icon):
            nonlocal status
            requested = False
            while True:
                if requested or auto.is_file():
                    status = "Checking for updates..."
                    icon.update_menu()
                    try:
                        version = updates.download(channel, PUBLIC_KEY.read_bytes())
                        status = f"Restart to install {version}" if version else f"Up to date ({openhealth.__version__})"
                    except (InvalidSignature, ValueError, OSError, RuntimeError) as exc:
                        status = "Update failed: " + (str(exc) or "invalid signature")[:90]
                    icon.update_menu()
                requested = check.wait(24 * 3600)
                check.clear()

        def start(icon):
            icon.visible = True
            if "--background" not in sys.argv:
                open_dashboard()
            if can_update:
                threading.Thread(target=update_loop, args=(icon,), daemon=True).start()

        menu = Menu(MenuItem("Open dashboard", open_dashboard, default=True),
                    MenuItem("Start at login", toggle_login, checked=lambda _: login_item(),
                             enabled=getattr(sys, "frozen", False)),
                    Menu.SEPARATOR,
                    MenuItem(lambda _: status, None, enabled=False),
                    MenuItem("Download updates automatically", toggle_auto, checked=lambda _: auto.is_file(), visible=can_update),
                    MenuItem("Check and download update", lambda: check.set(), visible=can_update),
                    Menu.SEPARATOR, MenuItem("Quit OpenHealth", lambda icon: icon.stop()))
        image = Image.open(Path(app.static_folder) / "touch-icon.png")
        icon = pystray.Icon("OpenHealth", image, "OpenHealth", menu)
        with serving(app, sockets=[listener]) as server:
            threading.Thread(target=server.run, daemon=True, name="openhealth-http").start()
            try:
                icon.run(start)
            finally:
                server.task_dispatcher.shutdown()


if __name__ == "__main__":
    updater = velopack.App().set_auto_apply_on_startup(PUBLIC_KEY is not None and PUBLIC_KEY.is_file())
    updater.on_before_uninstall_fast_callback(lambda _: login_item(False)).run()
    try:
        desktop()
    except (OSError, RuntimeError, ValueError) as exc:
        alert(str(exc))
        sys.exit(1)
