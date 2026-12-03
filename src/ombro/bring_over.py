"""Bring over a site's sign-in from the user's own browser: the cookies their Chrome, Helium, Brave
or another Chromium browser keeps for that one site, read from a copy of its cookie file and
decrypted with the browser's own key.

Only one site's cookies are read, never passwords or anything else, and the browser is never touched:
it can stay open (its file is copied first). On macOS the key is in the Keychain, under the browser's
own item ("Chrome Safe Storage", "Helium Storage Key"), and macOS asks the user, in its own Allow box,
before Ombro may read it. On Linux it is the fixed key Chromium uses without a keyring, or the one in
the keyring (secret-tool).

Runs on the computer the user's browser is on: the desktop app runs it there and sends the result to
Ombro, here or on a server (ombro.signedin.take)."""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

from ombro.carry import site_of

# name: (folder under the browsers' own data folder on macOS, on Linux; its Keychain item on macOS)
BROWSERS: dict[str, tuple[str, str, str]] = {
    "Helium": ("net.imput.helium", "net.imput.helium", "Helium Storage Key"),
    "Google Chrome": ("Google/Chrome", "google-chrome", "Chrome Safe Storage"),
    "Brave": ("BraveSoftware/Brave-Browser", "BraveSoftware/Brave-Browser", "Brave Safe Storage"),
    "Microsoft Edge": ("Microsoft Edge", "microsoft-edge", "Microsoft Edge Safe Storage"),
    "Vivaldi": ("Vivaldi", "vivaldi", "Vivaldi Safe Storage"),
    "Chromium": ("Chromium", "chromium", "Chromium Safe Storage"),
}
SALT = b"saltysalt"
IV = b" " * 16
EPOCH_GAP = 11_644_473_600  # seconds between 1601 (the browser's clock) and 1970
SAME_SITE = {0: "None", 1: "Lax", 2: "Strict"}


class BringOverError(Exception):
    pass


def _folder(name: str) -> Path:
    mac, linux, _ = BROWSERS[name]
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / mac
    return Path.home() / ".config" / linux


def _cookie_file(name: str) -> Path | None:
    """The cookie file of the browser's last-used profile (Default if it can't tell)."""
    root = _folder(name)
    profile = "Default"
    try:
        state = json.loads((root / "Local State").read_text())
        profile = state.get("profile", {}).get("last_used") or profile
    except (OSError, ValueError):
        pass
    for p in (root / profile / "Network" / "Cookies", root / profile / "Cookies"):
        if p.is_file():
            return p
    return None


def browsers() -> list[str]:
    """The browsers on this computer whose sign-ins can be brought over."""
    return [n for n in BROWSERS if _cookie_file(n) is not None]


def _password(name: str) -> bytes:
    """The browser's own key: from the Keychain on macOS (it asks the user first), or from the
    desktop's keyring on Linux (secret-tool), for cookies a Linux browser locked with it (v11)."""
    if sys.platform == "darwin":
        r = subprocess.run(
            ["/usr/bin/security", "find-generic-password", "-w", "-s", BROWSERS[name][2]],
            capture_output=True,
            text=True,
            timeout=120,  # the user answers macOS's Allow box meanwhile
        )
        if r.returncode != 0:
            raise BringOverError(f"{name}'s key wasn't given (the Keychain asks you to allow it)")
        return r.stdout.strip().encode()
    try:
        r = subprocess.run(
            ["secret-tool", "lookup", "application", "chromium" if name == "Chromium" else "chrome"],
            capture_output=True,
            text=True,
            timeout=30,
        )
    except OSError:
        raise BringOverError(
            f"{name} keeps its sign-ins locked with your desktop's keyring, and Ombro reads it with "
            "secret-tool, which isn't installed (on Ubuntu or Debian: sudo apt install libsecret-tools)"
        ) from None
    if r.returncode != 0 or not r.stdout.strip():
        raise BringOverError(f"{name}'s key isn't in your desktop's keyring (is the keyring unlocked?)")
    return r.stdout.strip().encode()


FIXED = b"peanuts"  # Chromium's key on Linux when there's no keyring (cookies marked v10)


def _decrypt(blob: bytes, key: bytes, hashed: bool) -> str:
    """One cookie value: v10/v11 + AES-128-CBC; from format 24 on, the plaintext starts with a
    32-byte hash of the site, which isn't part of the value."""
    if blob[:3] not in (b"v10", b"v11"):
        return blob.decode("utf-8", "replace")  # kept unencrypted
    openssl = "/usr/bin/openssl" if Path("/usr/bin/openssl").exists() else "openssl"
    r = subprocess.run(
        [openssl, "enc", "-d", "-aes-128-cbc", "-K", key.hex(), "-iv", IV.hex()],
        input=blob[3:],
        capture_output=True,
        timeout=10,
    )
    if r.returncode != 0:
        raise BringOverError("a cookie couldn't be decrypted: the browser's key isn't the one it used")
    plain = r.stdout[32:] if hashed else r.stdout
    return plain.decode("utf-8", "replace")


def read(name: str, site: str, password: Callable[[str], bytes] = _password) -> list[dict[str, Any]]:
    """`site`'s cookies in browser `name`, as Storage.setCookies takes them."""
    if name not in BROWSERS:
        raise BringOverError(f"Ombro can bring sign-ins over from {', '.join(BROWSERS)}")
    path = _cookie_file(name)
    if path is None:
        raise BringOverError(f"{name} isn't on this computer, or has no cookies yet")
    site = site_of("https://" + site) if "//" not in site else site_of(site)
    with tempfile.TemporaryDirectory(prefix="ombro-bring-over-") as tmp:
        copy = Path(tmp) / "Cookies"
        shutil.copyfile(path, copy)  # the browser may be open: it is never touched
        db = sqlite3.connect(copy)
        try:
            version = int((db.execute("select value from meta where key='version'").fetchone() or [0])[0])
            rows = db.execute(
                "select host_key, name, encrypted_value, path, expires_utc, is_secure, is_httponly, samesite"
                " from cookies where host_key = ? or host_key = ? or host_key like ?",
                (site, "." + site, "%." + site),
            ).fetchall()
        finally:
            db.close()
    if not rows:
        return []
    keys: dict[bytes, bytes] = {}

    def key_for(blob: bytes) -> bytes:
        # macOS: always the Keychain's. Linux: v10 is Chromium's fixed key, v11 the keyring's.
        kind = b"keyring" if sys.platform == "darwin" or blob[:3] == b"v11" else b"fixed"
        if kind not in keys:
            raw = password(name) if kind == b"keyring" else FIXED
            keys[kind] = hashlib.pbkdf2_hmac("sha1", raw, SALT, 1003 if sys.platform == "darwin" else 1, 16)
        return keys[kind]

    out = []
    for host, cname, blob, cpath, expires, secure, httponly, samesite in rows:
        blob = bytes(blob)
        c: dict[str, Any] = {
            "name": cname,
            "value": _decrypt(blob, key_for(blob), version >= 24),
            "domain": host,
            "path": cpath or "/",
            "secure": bool(secure),
            "httpOnly": bool(httponly),
        }
        if samesite in SAME_SITE:
            c["sameSite"] = SAME_SITE[samesite]
        if expires:
            c["expires"] = expires / 1_000_000 - EPOCH_GAP
        out.append(c)
    return out
