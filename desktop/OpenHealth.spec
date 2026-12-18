import base64
import os
import sys
import tomllib
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, copy_metadata

root = Path(SPECPATH).parent
mac = sys.platform == "darwin"
icon = str(root / "openhealth" / "static" / "touch-icon.png")
patterns = tomllib.loads((root / "pyproject.toml").read_text())["tool"]["setuptools"]["package-data"]["openhealth"]
data = [(str(p), str(p.parent.relative_to(root))) for pattern in patterns for p in (root / "openhealth").glob(pattern)]
data.append((str(root / "LICENSE"), "."))
data.extend(collect_data_files("tzdata"))
data.extend(copy_metadata("pystray", recursive=True))
if public := os.environ.get("OPENHEALTH_UPDATE_PUBLIC_KEY"):
    key = base64.b64decode(public, validate=True)
    if len(key) != 32:
        raise ValueError("Expected a base64 Ed25519 public key.")
    path = Path(workpath) / "updates.pub"
    path.write_bytes(key)
    data.append((str(path), "."))

app = Analysis([str(root / "desktop" / "launcher.py")], pathex=[str(root)], datas=data,
               hiddenimports=["pystray._darwin" if mac else "pystray._win32"])
exe = EXE(PYZ(app.pure), app.scripts, [], exclude_binaries=True, name="OpenHealth", console=False, icon=icon, upx=False)
bundle = COLLECT(exe, app.binaries, app.datas, name="OpenHealth", upx=False)
if mac:
    BUNDLE(bundle, name="OpenHealth.app", icon=icon, bundle_identifier="io.github.jordanhilado.OpenHealth",
           info_plist={"LSUIElement": True, "CFBundleShortVersionString": os.environ["OPENHEALTH_VERSION"],
                       "CFBundleVersion": os.environ["OPENHEALTH_VERSION"]})
