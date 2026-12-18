"""Only accept update packages authorized by the publisher embedded at build time."""

import base64
import hashlib
import json
import os
import re
from pathlib import Path

import requests
import velopack
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

APP_ID = "io.github.jordanhilado.OpenHealth"
REPO = "https://github.com/jordanhilado/OpenHealth"


def release_identity(channel, version, filename, sha256):
    if not (re.fullmatch(r"\d+\.\d+\.\d+", version) and re.fullmatch(r"[\w.-]+-full\.nupkg", filename)
            and re.fullmatch(r"[a-fA-F0-9]{64}", sha256)):
        raise ValueError("Invalid release metadata.")
    return "\n".join([APP_ID, channel, version, filename, sha256.lower()]).encode()


def download(channel, public_key):
    manager = velopack.UpdateManager(velopack.GithubSource(REPO), velopack.UpdateOptions(False, -1, channel))
    update = manager.check_for_updates()
    if not update:
        return None
    asset = update.TargetFullRelease
    if update.IsDowngrade or asset.PackageId != APP_ID:
        raise ValueError("Unexpected update target.")
    message = release_identity(channel, asset.Version, asset.FileName, asset.SHA256)
    response = requests.get(f"{REPO}/releases/download/v{asset.Version}/{asset.FileName}.sig", timeout=30)
    response.raise_for_status()
    Ed25519PublicKey.from_public_bytes(public_key).verify(response.content, message)
    manager.download_updates(update)
    return asset.Version


def sign(directory, channel):
    key = Ed25519PrivateKey.from_private_bytes(base64.b64decode(os.environ["OPENHEALTH_UPDATE_PRIVATE_KEY"], validate=True))
    if key.public_key().public_bytes_raw() != base64.b64decode(os.environ["OPENHEALTH_UPDATE_PUBLIC_KEY"], validate=True):
        raise ValueError("The update signing key does not match the application.")
    feed = json.loads((directory / f"releases.{channel}.json").read_text(encoding="utf-8-sig"))
    asset, = [a for a in feed["Assets"] if a["Type"] == "Full"]
    name, version = asset["FileName"], asset["Version"]
    message = release_identity(channel, version, name, asset["SHA256"])
    if asset["PackageId"] != APP_ID or version != os.environ["OPENHEALTH_VERSION"]:
        raise ValueError("Unexpected desktop release.")
    with (directory / name).open("rb") as package:
        if hashlib.file_digest(package, "sha256").hexdigest() != asset["SHA256"].lower():
            raise ValueError("Incorrect package digest.")
    (directory / (name + ".sig")).write_bytes(key.sign(message))


if __name__ == "__main__":
    sign(Path("Releases"), os.environ["CHANNEL"])
