"""Portable paths shared by source and frozen builds."""
from __future__ import annotations
import hashlib
import os
import sys
from pathlib import Path

def app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]

def user_data_dir() -> Path:
    identity = os.environ.get("USERPROFILE") or "\\".join(
        (os.environ.get("USERDOMAIN", ""), os.environ.get("USERNAME", "default"))
    )
    token = hashlib.sha256(identity.casefold().encode("utf-8")).hexdigest()[:12]
    return app_dir() / "user_data" / token

def configure_runtime() -> Path:
    data = user_data_dir()
    data.mkdir(parents=True, exist_ok=True)
    cache = data / "selenium"
    cache.mkdir(parents=True, exist_ok=True)
    os.environ["SE_CACHE_PATH"] = str(cache)
    return data
