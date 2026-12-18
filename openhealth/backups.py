"""Authenticated, encrypted copies of the portable ZIP. No credentials in the archive."""

import os
import secrets
import sqlite3
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from . import portable, store
from .model import Problem

MAGIC = b"OpenHealth\x00\x01"
CHUNK = 1024 * 1024


def directory(root):
    if path := os.environ.get("OPENHEALTH_BACKUPS"):
        folder = Path(path).expanduser()
        if not folder.is_absolute():
            raise RuntimeError("OPENHEALTH_BACKUPS must be an absolute directory on the server.")
        return folder
    return root / "backups"


def derive(phrase, salt):
    return Scrypt(salt=salt, length=32, n=2**16, r=8, p=2).derive(phrase.encode("utf-8"))


def configure(db, key, phrase):
    if phrase is None:
        db.execute("DELETE FROM settings WHERE key='backups'")
        return
    salt = secrets.token_bytes(16)
    wrapped = Fernet(key).encrypt(salt + derive(phrase, salt)).decode("ascii")
    store.put(db, "backups", {"wrapped": wrapped, "series": secrets.token_hex(8), "slot": 0})


def status(db, folder):
    config = store.get(db, "backups", {})
    return {"enabled": bool(config), "folder": str(folder), "last": config.get("last"),
            "failed": bool(config.get("failed"))}


def latest(db, folder):
    config = store.get(db, "backups")
    if not config or not config.get("last"):
        raise Problem("There is no completed automatic backup yet.", 404)
    return folder / filename(config, config["slot"])


def filename(config, slot):
    return f"openhealth-{config['series']}-{slot}.ohbackup"


def encrypt(source, output, material):
    # v1: magic, 16-byte scrypt salt, 12-byte nonce, encrypted ZIP, 16-byte GCM tag.
    nonce = secrets.token_bytes(12)
    header = MAGIC + material[:16] + nonce
    cipher = Cipher(algorithms.AES(material[16:]), modes.GCM(nonce)).encryptor()
    cipher.authenticate_additional_data(header)
    output.write(header)
    while block := source.read(CHUNK):
        output.write(cipher.update(block))
    output.write(cipher.finalize())
    output.write(cipher.tag)


def restore(db, source, phrase):
    header = source.read(len(MAGIC) + 28)
    if not header.startswith(MAGIC) or len(header) != len(MAGIC) + 28 or source.seek(0, 2) <= len(header) + 16:
        raise Problem("Choose a complete OpenHealth encrypted backup (.ohbackup).")
    end = source.seek(-16, 2)
    secret = derive(phrase, header[-28:-12])
    cipher = Cipher(algorithms.AES(secret), modes.GCM(header[-12:], source.read(16))).decryptor()
    cipher.authenticate_additional_data(header)
    source.seek(len(header))
    with tempfile.TemporaryFile() as archive:
        while source.tell() < end:
            block = source.read(min(CHUNK, end - source.tell()))
            if not block:
                raise Problem("The backup is incomplete.")
            archive.write(cipher.update(block))
        try:
            archive.write(cipher.finalize())
        except InvalidTag as exc:
            raise Problem("Incorrect backup passphrase or damaged backup.") from exc
        # Never let the ZIP reader see unauthenticated data.
        archive.seek(0)
        return portable.restore(db, archive)


def run_due(db, key, folder):
    config = store.get(db, "backups")
    if not config:
        return
    if attempt := config.get("attempt"):
        interval = timedelta(hours=1 if config.get("failed") else 24)
        if datetime.now(UTC) - datetime.fromisoformat(attempt) < interval:
            return
    config["attempt"] = store.now()
    slot = config["slot"] % 7 + 1
    try:
        material = Fernet(key).decrypt(config["wrapped"])
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        # Keep the previous copy until the new file is complete on the same filesystem.
        with portable.bundle(db) as source:
            output = tempfile.NamedTemporaryFile(dir=folder, suffix=".partial", delete=False)
            try:
                with output:
                    encrypt(source, output, material)
                    output.flush()
                    os.fsync(output.fileno())
                os.replace(output.name, folder / filename(config, slot))
            finally:
                Path(output.name).unlink(missing_ok=True)
    except (OSError, sqlite3.Error, InvalidToken, ValueError, Problem) as exc:
        with db:
            store.put(db, "backups", config | {"failed": True})
        raise Problem("Automatic backup failed. Check the backup folder, disk space and vault key.") from exc
    with db:
        store.put(db, "backups", config | {"last": store.now(), "slot": slot, "failed": False})
