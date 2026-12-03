"""Signed-in sites: Ombro's own lasting browser profile, and the sites the user has signed in to there.

Every job's browser is new and empty (ombro.browser), so it knows nobody. This profile is the one
place sign-ins last: the user signs in to the sites they choose, by hand, in a visible window of the
browser set in Settings › Setup, and presses Done. Ombro never sees a password; the browser keeps the
session, as it would for anyone, encrypted with the system's own keychain (macOS Keychain, or
libsecret on Linux), unlike the throwaway profiles, which use a fixed key.

A job is given only the sites named for it: their cookies are copied from this profile into the job's
own browser when it starts, and those the sites refreshed are copied back when it ends. Nothing else
of the profile is ever loaded into a job, so a page in one job can't act on a site it wasn't given.

The profile is opened by one browser at a time (a file lock): a short headless start to read or write
cookies, or the sign-in window while it is open. It never goes through Ombro's proxy: no page is
opened by Ombro in it, only by the user, by hand, in the sign-in window."""

from __future__ import annotations

import fcntl
import re
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from ombro.carry import site_of

FOLDER = "signed-in"  # under profiles_dir (~/Ombro/.browser): Ombro's lasting profile
LOCK_WAIT = 30.0  # seconds a job waits for the profile while another browser has it open
# A lasting profile is an ordinary one: the system's keychain, not the throwaway profiles'
# --use-mock-keychain and --password-store=basic.
LASTING_FLAGS = (
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-sync",
    "--disable-default-apps",
    "--remote-allow-origins=",
)


class SignedInError(Exception):
    pass


def browser_name(home: Any) -> str:
    """The browser set in Settings › Setup, by name ("Helium", "Google Chrome"): sign-ins are its own."""
    from ombro.browser import _name

    return _name(_exe(home))


def folder(home: Any) -> Path:
    """The lasting profile of the browser set in Settings › Setup. Each browser has its own: a browser
    keeps sign-ins under its own keychain key, which another can't read, so switching browsers means
    signing in again, not sign-ins that silently stop working."""
    import re

    from ombro.browser import profiles_dir

    slug = re.sub(r"[^a-z0-9]+", "-", browser_name(home).lower()).strip("-") or "browser"
    return profiles_dir(home) / f"{FOLDER}-{slug}"


def sites(home: Any) -> list[dict[str, Any]]:
    """The signed-in sites, as kept in preferences: {"site", "added", "used", "browser"}."""
    from ombro.settings import load_preferences

    return list(load_preferences(home).signed_in_sites)


def sites_here(home: Any) -> list[str]:
    """The signed-in sites of the browser set now: those signed in to in another browser need signing
    in again in this one."""
    try:
        here = browser_name(home)
    except SignedInError:
        return []
    # By slug: a sign-in kept as "google-chrome" (before Linux browsers had their proper names) is
    # the same browser, and the same lasting profile folder, as "Google Chrome".
    return [r["site"] for r in sites(home) if _slug(r.get("browser", "")) in ("", _slug(here))]


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-")


def _keep(home: Any, rows: list[dict[str, Any]]) -> None:
    from ombro.settings import set_preference

    set_preference(home, "signed_in_sites", rows)


def _allow(home: Any, site: str) -> None:
    """Signing in to a site (or bringing a sign-in over) says the user wants Ombro working there: it
    joins the allowed sites (ombro.settings), where typing at length and filling in forms is free."""
    from ombro.settings import load_preferences, set_preference

    kept = load_preferences(home).allowed_sites
    if site not in kept:
        set_preference(home, "allowed_sites", [*kept, site])


def mark_used(home: Any, names: list[str]) -> None:
    today = time.strftime("%Y-%m-%d")
    rows = sites(home)
    for r in rows:
        if r["site"] in names:
            r["used"] = today
    _keep(home, rows)


def _mine(cookies: list[dict], site: str) -> list[dict]:
    return [c for c in cookies if c.get("domain", "").lstrip(".") == site or c.get("domain", "").endswith("." + site)]


def _settable(cookies: list[dict]) -> list[dict]:
    """Cookies as Storage.setCookies takes them: without what getCookies adds (size, session), and a
    session cookie without an expiry."""
    keep = (
        "name",
        "value",
        "domain",
        "path",
        "secure",
        "httpOnly",
        "sameSite",
        "expires",
        "priority",
        "sourceScheme",
        "partitionKey",
    )
    out = []
    for c in cookies:
        d = {k: c[k] for k in keep if k in c and c[k] is not None}
        if d.get("expires", 0) < 0 or c.get("session"):
            d.pop("expires", None)
        out.append(d)
    return out


@contextmanager
def _locked(home: Any, wait: float = LOCK_WAIT) -> Iterator[Path]:
    """The lasting profile, for one browser at a time."""
    from ombro.browser import private_dir

    path = folder(home)
    private_dir(path.parent)
    private_dir(path)
    with open(path.parent / ".signed-in.lock", "a") as lock:
        deadline = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise SignedInError(
                        "Ombro's signed-in browser is open (a sign-in window, perhaps): finish with it, then try again"
                    ) from None
                time.sleep(0.25)
        try:
            yield path
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


class _Profile:
    """The lasting profile open in a browser over the CDP pipe: headless to read or write cookies,
    or a visible window to sign in."""

    def __init__(self, exe: str, path: Path, url: str | None = None):
        from ombro.browser import Cdp, _Pipe

        args = [*LASTING_FLAGS, f"--user-data-dir={path}", "--remote-debugging-pipe"]
        if url is None:
            # Only cookies are read or written: nothing is fetched (no page, and no proxy that answers).
            args += ["--headless", "--proxy-server=127.0.0.1:9", "--disable-background-networking", "about:blank"]
        else:
            args += [url]
        self.pipe = _Pipe(exe, args)
        self.cdp = Cdp(self.pipe)
        self.cdp.send("Browser.getVersion", timeout=20)

    def cookies(self) -> list[dict]:
        return list(self.cdp.send("Storage.getCookies", {}, timeout=20).get("cookies") or [])

    def set_cookies(self, cookies: list[dict]) -> None:
        if cookies:
            self.cdp.send("Storage.setCookies", {"cookies": _settable(cookies)}, timeout=20)

    def forget(self, site: str) -> None:
        # The browser as a whole can clear all its cookies but not delete one: so all, then the rest back.
        every = self.cookies()
        gone = {id(c) for c in _mine(every, site)}
        self.cdp.send("Storage.clearCookies", {}, timeout=20)
        self.set_cookies([c for c in every if id(c) not in gone])
        for origin in (f"https://{site}", f"https://www.{site}"):
            try:
                self.cdp.send("Storage.clearDataForOrigin", {"origin": origin, "storageTypes": "all"}, timeout=20)
            except Exception:  # noqa: BLE001 - an origin never visited has nothing to clear
                pass

    def running(self) -> bool:
        return not self.cdp.closed and self.pipe.proc.poll() is None

    def close(self) -> None:
        """Quit as a person would, and let it finish, so what it holds is written to the profile."""
        try:
            if not self.cdp.closed:
                self.cdp.send("Browser.close", timeout=5)
        except Exception:  # noqa: BLE001 - already gone
            pass
        try:
            self.pipe.proc.wait(timeout=10)
        except Exception:  # noqa: BLE001
            pass
        self.cdp.close()


def _exe(home: Any) -> str:
    from ombro.browser import find_browser
    from ombro.settings import load_tool_settings

    found = find_browser(load_tool_settings(home).providers.get("browser"))
    if not found or "path" not in found:
        raise SignedInError("signed-in sites need a browser on this computer (Settings › Setup › Browser)")
    return found["path"]


@contextmanager
def opened(home: Any) -> Iterator[_Profile]:
    """The lasting profile, headless, for reading or writing cookies."""
    with _locked(home) as path:
        p = _Profile(_exe(home), path)
        try:
            yield p
        finally:
            p.close()


def cookies_for(home: Any, names: list[str]) -> list[dict]:
    """The cookies of these signed-in sites, to copy into a job's browser."""
    if not names:
        return []
    with opened(home) as p:
        every = p.cookies()
    return [c for n in names for c in _mine(every, n)]


def keep_refreshed(home: Any, names: list[str], cookies: list[dict]) -> None:
    """A job's browser's cookies for these sites, back into the profile: sites refresh their sessions."""
    mine = [c for n in names for c in _mine(cookies, n)]
    if not mine:
        return
    with opened(home) as p:
        p.set_cookies(mine)
    mark_used(home, names)


def forget(home: Any, site: str) -> None:
    """Remove a signed-in site: its cookies and stored data go from the profile, and it from the list."""
    with opened(home) as p:
        p.forget(site)
    _keep(home, [r for r in sites(home) if r["site"] != site])


class SignIn:
    """A visible window of the user's browser on Ombro's profile, at a site's address, for them to
    sign in by hand. It is an ordinary browser, with no remote-control connection: sites look for one
    and turn it away ("blocked by network security"), and Ombro has no need of it while the
    user signs in. done() closes it, as quitting does, then reads what it left: the site is kept if
    it has a sign-in (cookies) there."""

    def __init__(self, home: Any, url: str):
        import subprocess

        url = url.strip()
        if not url.startswith(("https://", "http://")):
            url = "https://" + url.lstrip("/")
        self.home, self.url, self.site = home, url, site_of(url)
        if not self.site or "." not in self.site:
            raise SignedInError(f"{url} isn't a web address")
        self._lock = _locked(home, wait=0)
        path = self._lock.__enter__()
        try:
            self.proc = subprocess.Popen(
                [_exe(home), *LASTING_FLAGS, f"--user-data-dir={path}", url],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except Exception:
            self._lock.__exit__(None, None, None)
            raise

    def open(self) -> bool:
        return self.proc.poll() is None

    def cancel(self) -> None:
        """Close the window without keeping the site."""
        import signal
        import subprocess

        if self.proc.poll() is None:
            self.proc.send_signal(signal.SIGTERM)
            try:
                self.proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self._lock.__exit__(None, None, None)

    def done(self) -> dict[str, Any]:
        """Close the window (if the user hasn't) and keep the site. {"site", "signed_in"}: whether it
        left cookies, which a sign-in does."""
        import signal
        import subprocess

        if self.proc.poll() is None:
            self.proc.send_signal(signal.SIGTERM)  # the browser quits as from its menu, saving what it holds
            try:
                self.proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)
        self._lock.__exit__(None, None, None)
        found = cookies_for(self.home, [self.site])
        if found:
            rows = [r for r in sites(self.home) if r["site"] != self.site]
            rows.append(
                {"site": self.site, "added": time.strftime("%Y-%m-%d"), "used": "", "browser": browser_name(self.home)}
            )
            _keep(self.home, rows)
            _allow(self.home, self.site)
        return {"site": self.site, "signed_in": bool(found)}


MAX_COOKIES = 400  # one site's sign-in, sent from another computer: more is not a sign-in


def take(home: Any, site: str, cookies: list[dict]) -> dict[str, Any]:
    """A site's sign-in sent from another computer (capture): kept in this computer's lasting profile,
    for the browser set here. Only that site's cookies are taken."""
    if not isinstance(cookies, list) or len(cookies) > MAX_COOKIES:
        raise SignedInError(f"a sign-in is a list of at most {MAX_COOKIES} cookies")
    mine = _mine([c for c in cookies if isinstance(c, dict) and c.get("name") and c.get("domain")], site)
    if not mine:
        raise SignedInError(f"no sign-in for {site} came: sign in before closing the window")
    with opened(home) as p:
        p.set_cookies(mine)
    rows = [r for r in sites(home) if r["site"] != site]
    rows.append({"site": site, "added": time.strftime("%Y-%m-%d"), "used": "", "browser": browser_name(home)})
    _keep(home, rows)
    _allow(home, site)
    return {"site": site, "signed_in": True}


class LiveSignIn:
    """Signing in through the app: the site in a hidden browser of Ombro's, as a job's is (the kind
    sites let through, where a new visible window of some browsers is turned away), shown in the app's
    live view, where the user signs in by hand. On a server it is the server's own browser, on its own
    connection, so the sign-in is made by the browser that will use it. done() keeps the site's
    cookies in the lasting profile (take); cancel() keeps nothing. The user's keystrokes pass through
    Ombro on their way to the page, and are never kept."""

    def __init__(self, home: Any, url: str):
        from ombro.browser import Browser, BrowserError, LiveView
        from ombro.settings import load_tool_settings

        url = url.strip()
        if not url.startswith(("https://", "http://")):
            url = "https://" + url.lstrip("/")
        self.home, self.url, self.site = home, url, site_of(url)
        if not self.site or "." not in self.site:
            raise SignedInError(f"{url} isn't a web address")
        cfg = load_tool_settings(home).providers.get("browser") or {}
        self.browser = Browser({**cfg, "window": "headless"})
        try:
            self.page = self.browser.page("sign-in", 45)
            self.page.open(url, 45)
            self.live = LiveView(self.page)
        except (BrowserError, Exception) as e:  # noqa: BLE001 - nothing open is left behind
            self.browser.close()
            raise SignedInError(f"{self.site} could not be opened: {e}") from None

    def done(self) -> dict[str, Any]:
        try:
            where = {"browserContextId": self.browser.context} if self.browser.context else {}
            every = list(self.browser.cdp.send("Storage.getCookies", where, timeout=20).get("cookies") or [])
        finally:
            self.cancel()
        mine = _mine(every, self.site)
        if not mine:
            return {"site": self.site, "signed_in": False}
        return take(self.home, self.site, mine)

    def cancel(self) -> None:
        self.live.close()
        self.browser.close()


_open_signins: dict[str, Any] = {}  # SignIn or LiveSignIn, by site
_signins_lock = threading.Lock()


def start(home: Any, url: str, window: bool = True) -> dict[str, Any]:
    """Open a site for the user to sign in to. On their own computer (`window`): a real window of the
    browser, on Ombro's profile, where their password manager can work once added there ({"site",
    "window": true}). On a server, which has no screen: the site in the app's live view ({"site",
    "live": the live view's key})."""
    with _signins_lock:
        for site, old in list(_open_signins.items()):  # one sign-in at a time: the profile is one
            old.cancel()
            _open_signins.pop(site, None)
        if window:
            s: Any = SignIn(home, url)
            out: dict[str, Any] = {"site": s.site, "window": True}
        else:
            s = LiveSignIn(home, url)
            out = {"site": s.site, "live": s.live.key}
        _open_signins[s.site] = s
        return out


def finish(site: str, keep: bool = True) -> dict[str, Any]:
    with _signins_lock:
        s = _open_signins.pop(site, None)
    if s is None:
        raise SignedInError(f"no sign-in is open for {site}")
    if keep:
        return s.done()
    s.cancel()
    return {"site": site, "signed_in": False}
