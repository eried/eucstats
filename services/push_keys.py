"""This server's VAPID key pair, the identity it signs push messages with.

Made on first use and kept in DATA_DIR/vapid.json, which is gitignored and outside the
SQLite file: a dataset switch must not change the key, or every browser that subscribed
against the old public key would refuse the server's messages. Each instance (prod, dev, a
laptop) therefore has its own key, which is also what stops dev from reaching prod's riders.
"""
from __future__ import annotations

import base64
import json
import os
import threading

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

import config

_lock = threading.Lock()
_cache: dict | None = None


def _path():
    return config.DATA_DIR / "vapid.json"


def _load() -> dict:
    global _cache
    with _lock:
        p = _path()
        if _cache is not None and _cache.get("_path") == str(p) and p.exists():
            return _cache
        if p.exists():
            data = json.loads(p.read_text(encoding="utf-8"))
        else:
            key = ec.generate_private_key(ec.SECP256R1())
            pem = key.private_bytes(serialization.Encoding.PEM,
                                    serialization.PrivateFormat.PKCS8,
                                    serialization.NoEncryption()).decode()
            raw = key.public_key().public_bytes(serialization.Encoding.X962,
                                                serialization.PublicFormat.UncompressedPoint)
            data = {"private_pem": pem,
                    "public": base64.urlsafe_b64encode(raw).rstrip(b"=").decode()}
            tmp = p.with_suffix(".tmp")
            tmp.write_text(json.dumps(data), encoding="utf-8")
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
            tmp.replace(p)
        data["_path"] = str(p)
        _cache = data
        return data


def public_key() -> str:
    """The urlsafe-base64 uncompressed P-256 point browsers take as applicationServerKey."""
    return _load()["public"]


def private_key_pem() -> str:
    return _load()["private_pem"]
