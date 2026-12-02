"""Bringing a site's sign-in over from the user's own browser (ombro.bring_over), from an invented
Chromium cookie file encrypted as Chromium does it, with an invented key: no real browser or keychain."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import subprocess
import sys

import pytest

from ombro import bring_over


def _encrypt(value: str, host: str, key: bytes, mark: bytes = b"v10") -> bytes:
    plain = hashlib.sha256(host.encode()).digest() + value.encode()  # format 24: the site's hash first
    r = subprocess.run(
        ["openssl", "enc", "-aes-128-cbc", "-K", key.hex(), "-iv", bring_over.IV.hex()],
        input=plain,
        capture_output=True,
        check=True,
    )
    return mark + r.stdout


# On Linux a browser marks the cookies it locks with the keyring's key v11 (v10: Chromium's fixed key).
KEYRING = b"v10" if sys.platform == "darwin" else b"v11"


@pytest.fixture
def helium(tmp_path, monkeypatch):
    """An invented Helium with cookies for two sites, its key "invented-key"."""
    root = tmp_path / "helium"
    (root / "Default").mkdir(parents=True)
    (root / "Local State").write_text(json.dumps({"profile": {"last_used": "Default"}}))
    monkeypatch.setattr(bring_over, "_folder", lambda name: root if name == "Helium" else tmp_path / "none")
    raw = b"invented-key"
    key = hashlib.pbkdf2_hmac("sha1", raw, bring_over.SALT, 1003 if sys.platform == "darwin" else 1, 16)
    db = sqlite3.connect(root / "Default" / "Cookies")
    db.execute("create table meta (key text, value text)")
    db.execute("insert into meta values ('version', '24')")
    db.execute(
        "create table cookies (host_key text, name text, encrypted_value blob, path text, expires_utc integer,"
        " is_secure integer, is_httponly integer, samesite integer)"
    )
    in_2030 = (1_893_456_000 + bring_over.EPOCH_GAP) * 1_000_000
    for host, name, value in (
        (".shop.test", "session", "ada-signed-in"),
        ("www.shop.test", "pref", "dark"),
        (".elsewhere.test", "session", "not-this-one"),
    ):
        db.execute(
            "insert into cookies values (?, ?, ?, '/', ?, 1, 1, 1)",
            (host, name, _encrypt(value, host, key, KEYRING), in_2030),
        )
    db.commit()
    db.close()
    return lambda name: raw


def test_only_the_sites_own_cookies_come_over_decrypted(helium):
    assert bring_over.browsers() == ["Helium"]
    got = bring_over.read("Helium", "shop.test", password=helium)
    assert sorted((c["domain"], c["name"], c["value"]) for c in got) == [
        (".shop.test", "session", "ada-signed-in"),
        ("www.shop.test", "pref", "dark"),
    ]
    assert got[0]["httpOnly"] and got[0]["secure"] and got[0]["sameSite"] == "Lax"
    assert round(got[0]["expires"]) == 1_893_456_000


def test_a_wrong_key_or_another_browser_says_so(helium):
    with pytest.raises(bring_over.BringOverError, match="key"):
        bring_over.read("Helium", "shop.test", password=lambda name: b"wrong")
    with pytest.raises(bring_over.BringOverError, match="isn't on this computer"):
        bring_over.read("Brave", "shop.test", password=helium)
    assert bring_over.read("Helium", "nowhere.test", password=helium) == []


def test_on_linux_a_cookie_without_the_keyring_needs_no_keyring(tmp_path, monkeypatch):
    # A Linux browser with no keyring locks cookies with Chromium's fixed key (v10): the keyring isn't asked.
    monkeypatch.setattr(sys, "platform", "linux")
    root = tmp_path / "chromium"
    (root / "Default").mkdir(parents=True)
    monkeypatch.setattr(bring_over, "_folder", lambda name: root)
    fixed = hashlib.pbkdf2_hmac("sha1", bring_over.FIXED, bring_over.SALT, 1, 16)
    db = sqlite3.connect(root / "Default" / "Cookies")
    db.execute("create table meta (key text, value text)")
    db.execute("insert into meta values ('version', '24')")
    db.execute(
        "create table cookies (host_key text, name text, encrypted_value blob, path text, expires_utc integer,"
        " is_secure integer, is_httponly integer, samesite integer)"
    )
    db.execute(
        "insert into cookies values ('.shop.test', 'session', ?, '/', 0, 1, 1, 1)",
        (_encrypt("ada", ".shop.test", fixed, b"v10"),),
    )
    db.commit()
    db.close()

    def keyring(name):
        raise AssertionError("the keyring was asked")

    [c] = bring_over.read("Chromium", "shop.test", password=keyring)
    assert c["value"] == "ada"
