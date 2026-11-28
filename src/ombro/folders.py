"""Shared folders: places outside a job that the user has granted, by name.

A job's own workspace/ and scratch/ need no grant. Everything else on the
machine does. Grants live in folders.md, are made only by the user (a model
can suggest a folder, but the harness asks and writes), and apply to every
crew. A spec names the ones its job may write to (and then gets only those); a job whose
spec names none may read every shared folder and write to none.

What can be granted is a fixed rule: a folder inside the user's home folder,
or on a mounted drive or server share, never the root, system folders, the
home folder itself, a hidden folder, ~/Library, or anything holding or held
by the Ombro home.

Before a job that can write to a shared folder starts, the folder is cloned
into the job's backup/ where the disk allows it (APFS on macOS, reflinks on
Linux). The job's changes are worked out by comparing the folder before and
after.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import os
import platform
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ombro import mdfile
from ombro.home import Home
from ombro.settings import SetupError

ACCESS = ("read", "write")
NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,30}$")
MANIFEST_MAX_FILES = 20_000  # a folder with more files is not compared before and after
CHANGES_LISTED = 200

FOLDERS_BODY = """\
Folders on this machine that jobs may use, by name. A job's own workspace/
and scratch/ need no grant; everything else does. Grants apply to every
crew. A job whose spec names no folders may read all of them and change
none. A spec that names folders (`folders: [brand, photos]`) gets only
those, at their access here, and may lower write to read
(`folders: {photos: read}`).

- access: read (roles can read and list it) or write (they can also change,
  add and remove files, as you could). Changes are listed in the report.
- Before a job that can write to a folder starts, Ombro clones it into the
  job's backup/ folder if the disk allows (same disk as the Ombro home, on
  APFS or a file system with reflinks). Server shares usually cannot be
  cloned; their own backups and version history are the remedy.
- declined: folders you said no to when Ombro offered to share them. Ombro
  does not ask about them again.

Only folders in your home folder, or on mounted drives and server shares
(/Volumes/... on macOS; /mnt, /media, /run/media on Linux), can be shared.
Never the home folder itself, hidden folders, ~/Library, or the Ombro home.
Manage grants with `ombro folder`.
"""


class FolderError(Exception):
    """A folder cannot be shared, or a folders.md entry is wrong. Shown as it is."""


@dataclass(frozen=True)
class Grant:
    name: str
    path: str  # as written in folders.md
    access: str

    def as_dict(self) -> dict[str, str]:
        return {"path": self.path, "access": self.access}


# ---------------------------------------------------------------------------
# What can be granted


def mount_roots() -> list[Path]:
    if platform.system() == "Darwin":
        return [Path("/Volumes")]
    return [Path("/mnt"), Path("/media"), Path("/run/media")]


def user_home() -> Path:
    return Path(os.path.expanduser("~")).resolve()


def expand(path: str | Path) -> Path:
    return Path(os.path.expanduser(str(path)))


def true_path(path: Path) -> Path:
    """path with symlinks followed and, on macOS, each existing part spelt as it is on
    disk. A disk that ignores case finds ~/library as ~/Library; Path.resolve() keeps
    the case as typed, so the fixed rules below would not see it. For a path that does
    not exist yet, the nearest existing folder is spelt as on disk and the rest kept."""
    real = Path(os.path.realpath(path))
    if platform.system() != "Darwin":
        return real
    import fcntl

    missing: list[str] = []
    here = real
    while True:
        try:
            fd = os.open(here, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        except OSError:
            if here.parent == here:
                return real
            missing.insert(0, here.name)
            here = here.parent
            continue
        try:
            on_disk = fcntl.fcntl(fd, fcntl.F_GETPATH, b"\0" * 1024).rstrip(b"\0").decode()
        except OSError:
            return real
        finally:
            os.close(fd)
        return Path(on_disk).joinpath(*missing)


def _key(p: Path) -> tuple[str, ...]:
    """Parts to compare, ignoring case on macOS, whose disks normally ignore it."""
    return tuple(x.casefold() for x in p.parts) if platform.system() == "Darwin" else p.parts


def _same_or_inside(p: Path, folder: Path) -> bool:
    a, b = _key(p), _key(folder)
    return a[: len(b)] == b


def check_place(path: str | Path, home: Home, *, must_exist: bool = True) -> Path:
    """The real path of a folder that may be shared, spelt as on disk, or FolderError
    saying why not. With must_exist=False the folder need not exist yet (a
    placement's parent)."""
    raw = expand(path)
    if not raw.is_absolute():
        raise FolderError(f"{path} is not a full path; give one such as ~/Documents/Brand")
    real = true_path(raw)
    if must_exist and not real.is_dir():
        raise FolderError(f"{path} is not a folder" + ("" if real.exists() else " (it does not exist)"))
    if real == Path("/"):
        raise FolderError("the root folder can never be shared")
    ombro = true_path(home.root)
    if _same_or_inside(real, ombro):
        raise FolderError(f"{path} is inside Ombro's own home, which holds its settings and secrets")
    if _same_or_inside(ombro, real):
        raise FolderError(f"{path} contains Ombro's own home, which holds its settings and secrets")
    for kept in (home.jobs_dir, home.chats_dir):
        k = true_path(kept)
        if _same_or_inside(real, k) or _same_or_inside(k, real):
            raise FolderError(f"{path} is or holds Ombro's {kept.name} folder, which Ombro keeps itself")
    me = true_path(user_home())
    base = None
    if _key(real) != _key(me) and _same_or_inside(real, me):
        base = me
    else:
        for root in mount_roots():
            r = true_path(root) if root.exists() else root
            if _key(real) != _key(r) and _same_or_inside(real, r):
                base = r
                break
    if base is None:
        if _key(real) == _key(me):
            raise FolderError("your whole home folder cannot be shared; share a folder inside it")
        where = ", ".join(str(r) for r in mount_roots())
        raise FolderError(f"{path} is not in your home folder or on a mounted drive ({where}), so it cannot be shared")
    parts = real.parts[len(base.parts) :]
    if any(p.startswith(".") for p in parts):
        raise FolderError(f"{path} is a hidden folder or inside one, so it cannot be shared")
    if base == me and parts and _key(Path(parts[0])) == _key(Path("Library")):
        raise FolderError(f"{path} is in ~/Library, which holds your applications' data, so it cannot be shared")
    return real


# ---------------------------------------------------------------------------
# folders.md


def load(home: Home) -> tuple[dict[str, Grant], list[str]]:
    """Grants by name, and the folders declined. Raises SetupError if the file is wrong."""
    if not home.folders.is_file():
        return {}, []
    try:
        meta, _ = mdfile.read(home.folders)
    except mdfile.FrontMatterError as e:
        raise SetupError(str(e)) from None
    raw = meta.get("folders") or {}
    if not isinstance(raw, dict):
        raise SetupError(f"{home.folders}: `folders` must be a mapping of names")
    grants: dict[str, Grant] = {}
    for name, cfg in raw.items():
        name = str(name)
        if not NAME.match(name):
            raise SetupError(f"{home.folders}: folder name {name!r} must use lower-case letters, digits, - and _")
        if isinstance(cfg, str):
            cfg = {"path": cfg}
        if not isinstance(cfg, dict) or not cfg.get("path"):
            raise SetupError(f"{home.folders}: {name} needs a path, e.g. {{path: ~/Documents/Brand, access: read}}")
        access = str(cfg.get("access") or "read")
        if access not in ACCESS:
            raise SetupError(f"{home.folders}: access for {name} must be read or write")
        bad = set(cfg) - {"path", "access"}
        if bad:
            raise SetupError(f"{home.folders}: {name} has unknown setting(s): {', '.join(sorted(bad))}")
        grants[name] = Grant(name, str(cfg["path"]), access)
    declined = meta.get("declined") or []
    if not isinstance(declined, list):
        raise SetupError(f"{home.folders}: `declined` must be a list of paths")
    return grants, [str(d) for d in declined]


def save(home: Home, grants: dict[str, Grant], declined: list[str]) -> None:
    meta: dict[str, Any] = {"folders": {n: g.as_dict() for n, g in grants.items()}}
    if declined:
        meta["declined"] = declined
    body = mdfile.read(home.folders)[1] if home.folders.is_file() else FOLDERS_BODY
    mdfile.write(home.folders, meta, body or FOLDERS_BODY)


def _same(a: str | Path, b: str | Path) -> bool:
    try:
        return expand(a).resolve() == expand(b).resolve()
    except OSError:
        return False


def find(grants: dict[str, Grant], path: str | Path) -> Grant | None:
    for g in grants.values():
        if _same(g.path, path):
            return g
    return None


def suggest_name(path: str | Path, taken: set[str] = frozenset()) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", expand(path).name.lower()).strip("-")[:24] or "folder"
    if not base[0].isalnum():
        base = "f" + base
    name, n = base, 2
    while name in taken:
        name, n = f"{base}-{n}", n + 1
    return name


def written_path(path: str | Path) -> Path:
    """A grant's path as written, made absolute without following any symlink.
    `~/x` is taken from the real home folder, as display_path writes it."""
    text = str(path)
    if text == "~" or text.startswith("~/"):
        return user_home() / text[2:]
    return Path(os.path.abspath(os.path.expanduser(text)))


def display_path(real: Path) -> str:
    """~/x for a folder in the home folder, the full path otherwise."""
    me = user_home()
    return "~/" + real.relative_to(me).as_posix() if real.is_relative_to(me) and real != me else str(real)


def add(home: Home, path: str | Path, name: str, access: str) -> Grant:
    """Grant a folder. Only ever called after the user has said yes."""
    if access not in ACCESS:
        raise FolderError("access must be read or write")
    if not NAME.match(name):
        raise FolderError(f"the name {name!r} must use lower-case letters, digits, - and _ (up to 31)")
    real = check_place(path, home)
    grants, declined = load(home)
    existing = find(grants, real)
    if existing and existing.name != name:
        raise FolderError(f"{display_path(real)} is already shared as {existing.name!r}")
    if name in grants and not _same(grants[name].path, real):
        raise FolderError(f"the name {name!r} is already used for {grants[name].path}")
    grants[name] = Grant(name, display_path(real), access)
    declined = [d for d in declined if not _same(d, real)]
    save(home, grants, declined)
    return grants[name]


def remove(home: Home, name: str) -> Grant:
    grants, declined = load(home)
    if name not in grants:
        raise FolderError(f"no shared folder is named {name!r}")
    g = grants.pop(name)
    save(home, grants, declined)
    return g


def decline(home: Home, path: str | Path) -> None:
    grants, declined = load(home)
    real = expand(path).resolve()
    if not any(_same(d, real) for d in declined):
        declined.append(display_path(real))
    save(home, grants, declined)


def offer_wanted(home: Home, path: str | Path) -> bool:
    """Whether to offer to share this folder: it could be shared, it isn't, and the
    user hasn't declined it before."""
    try:
        real = check_place(path, home)
        grants, declined = load(home)
    except (FolderError, SetupError):
        return False
    if any(
        real == Path(g.path).expanduser().resolve() or real.is_relative_to(expand(g.path).resolve())
        for g in grants.values()
    ):
        return False
    return not any(_same(d, real) for d in declined)


# ---------------------------------------------------------------------------
# A job's folders


def parse_spec(value: Any) -> dict[str, str | None]:
    """A spec's `folders:` as {name: access or None}. A list names grants; a mapping
    may lower write to read."""
    if value in (None, "", [], {}):
        return {}
    if isinstance(value, str):
        value = [value]
    if isinstance(value, list):
        out: dict[str, str | None] = {}
        for item in value:
            if not isinstance(item, str) or not item.strip():
                raise SetupError("`folders:` in a spec lists the names of shared folders, e.g. [brand, photos]")
            out[item.strip()] = None
        return out
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if v not in (None, "read", "write"):
                raise SetupError(f"`folders:` in a spec: {k} may be read or write, not {v!r}")
            out[str(k)] = v
        return out
    raise SetupError("`folders:` in a spec must be a list of names, or a mapping of names to read or write")


def for_job(home: Home, spec_meta: dict[str, Any] | None) -> tuple[list[dict[str, str]], list[str]]:
    """The folders a job gets, fixed at its start, and why any it named were left out.

    A spec that names folders (`folders: [brand]`, or `{brand: read}`) gets only those, at the
    access it asks for and never more than the grant. A spec that names none, however the job
    started (a live job, a follow-up, a hand-written spec), may read every shared folder and
    write to none: reading is what "pick up yesterday's work" needs, and writing is given only
    where a spec asks for it."""
    wanted = parse_spec((spec_meta or {}).get("folders"))
    try:
        grants, _ = load(home)
    except SetupError as e:
        return [], [f"folders.md could not be read, so no shared folder was given: {e}"]
    if not wanted:
        wanted, ceiling = {name: "read" for name in grants}, True
    else:
        ceiling = False
    out: list[dict[str, str]] = []
    left: list[str] = []
    for name, access in wanted.items():
        g = grants.get(name)
        if g is None:
            left.append(f"the spec names folder {name!r}, which is not shared (`ombro folder add`), so it was left out")
            continue
        try:
            real = check_place(g.path, home)
        except FolderError as e:
            left.append(f"folder {name!r} was left out: {e}")
            continue
        if _key(real) != _key(written_path(g.path)):
            # Somewhere on the way the path now passes through a symlink (perhaps one a
            # script made), so it would lead to a different folder from the one granted.
            left.append(
                f"folder {name!r} was left out: {g.path} now leads to {display_path(real)} through a "
                "symlink. Check it, then share the folder again with `ombro folder add`"
            )
            continue
        final = "read" if "read" in (access, g.access) or ceiling else "write"
        out.append({"name": name, "path": str(real), "access": final})
    return out, left


def for_chat(home: Home) -> tuple[list[dict[str, str]], list[str]]:
    """Every granted folder, with its own access, checked as a job's are: the Lead in
    chat works across all of them, as the user would (it writes only with their yes)."""
    try:
        grants, _ = load(home)
    except SetupError as e:
        return [], [f"folders.md could not be read: {e}"]
    return for_job(home, {"folders": {name: g.access for name, g in grants.items()}})


SAVE_WORDS = re.compile(r"\b(save|saved|saving|write|writing|put|create|store|into|keep a copy)\b", re.I)


def save_target(home: Home, text: str) -> str | None:
    """The shared folder a task saves into, by name, or None. Folders are found by shared/<name>/ or by
    a path under one (~/..., or in full; the innermost when one is inside another), in the clauses, or
    failing that the sentences, that speak of saving or writing. A folder only read from is never the target; with more than one
    named for saving, there is no telling which, so None."""
    try:
        grants, _ = load(home)
    except SetupError:
        return None
    if not grants or not text:
        return None
    places = []  # (path parts, name, as written)
    for name, g in grants.items():
        try:
            real = expand(g.path).resolve()
        except OSError:
            continue
        for written in {str(real), display_path(real), str(g.path)}:
            places.append((len(real.parts), name, written.rstrip("/")))
    places.sort(reverse=True)

    def named_in(chunk: str) -> set[str]:
        found = set(re.findall(r"shared/([A-Za-z0-9](?:[\w.-]*[\w-])?)", chunk)) & set(grants)
        rest = chunk
        for _, name, written in places:  # innermost first, so ~/A/B is not also counted as ~/A
            if written and written in rest:
                found.add(name)
                rest = rest.replace(written, " ")
        return found

    def one(chunks: list[str]) -> str | None:
        saving = set()
        for chunk in chunks:
            if SAVE_WORDS.search(chunk):
                saving |= named_in(chunk)
        return next(iter(saving)) if len(saving) == 1 else None

    sentences = re.split(r"(?<=[.!?])\s+|\n+", text)
    # The clause that speaks of saving first ("Read A and B, then save it in C"), then the whole sentence.
    return one([c for s in sentences for c in re.split(r"[,;:]\s+", s)]) or one(sentences)


def granted_names(home: Home) -> list[str]:
    try:
        return sorted(load(home)[0])
    except SetupError:
        return []


# ---------------------------------------------------------------------------
# Copying a file into place


def safe_copy(src: Path, final: Path) -> None:
    """Copy src to final without ever writing through a symlink.

    The copy is made in a temporary file with a random name, created afresh
    (never an existing file or a symlink), filled and given src's mode and times
    through the open file, then renamed over final. Raises OSError if src or
    final's folder is not what it should be."""
    import stat
    import tempfile

    final = Path(final)
    parent = final.parent
    if os.path.realpath(parent) != str(parent) or not parent.is_dir():
        raise OSError(f"{parent} is not a real folder at that path (a symlink is on the way)")
    if final.is_symlink() or final.is_dir():
        raise OSError(f"{final} is a symlink or a folder")
    src_fd = os.open(src, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        st = os.fstat(src_fd)
        if not stat.S_ISREG(st.st_mode):
            raise OSError(f"{src} is not a file")
        # mkstemp opens with O_CREAT | O_EXCL: it never reuses a name already there.
        fd, tmp = tempfile.mkstemp(dir=parent, prefix=f".{final.name}.", suffix=".ombro-tmp")
        try:
            with os.fdopen(fd, "wb") as out, os.fdopen(os.dup(src_fd), "rb") as inp:
                shutil.copyfileobj(inp, out, 1 << 20)
                out.flush()
                os.fchmod(out.fileno(), stat.S_IMODE(st.st_mode))
                os.utime(out.fileno(), ns=(st.st_atime_ns, st.st_mtime_ns))
            os.replace(tmp, final)
        except BaseException:
            try:
                os.unlink(tmp)
            except FileNotFoundError:
                pass
            raise
    finally:
        os.close(src_fd)


# ---------------------------------------------------------------------------
# Backups


def backup_hint(path: str | Path, home: Home) -> str:
    """Whether a job could clone this folder before writing, as a short phrase."""
    try:
        same = expand(path).resolve().stat().st_dev == home.root.resolve().stat().st_dev
    except OSError:
        return "unknown (the folder cannot be reached)"
    if not same:
        return "no: it is on a different disk from Ombro's home, so no backup can be cloned"
    if platform.system() == "Darwin":
        return "yes: cloned before each job that can write to it"
    return "if the file system supports reflinks (btrfs, xfs); otherwise no"


def _clonefile(src: Path, dst: Path) -> None:
    libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
    fn = libc.clonefile
    fn.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint32]
    if fn(os.fsencode(src), os.fsencode(dst), 0) != 0:
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err))


def clone(src: Path, dst: Path) -> None:
    """A copy-on-write copy of src at dst. Raises OSError if the disk cannot do it."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if platform.system() == "Darwin":
        _clonefile(src, dst)
        return
    proc = subprocess.run(["cp", "-a", "--reflink=always", str(src), str(dst)], capture_output=True, text=True)
    if proc.returncode != 0:
        shutil.rmtree(dst, ignore_errors=True)
        raise OSError(proc.stderr.strip() or "cp could not clone the folder")


def backup(job_dir: Path, folder: dict[str, str]) -> dict[str, Any]:
    """Clone one writable folder into job_dir/backup/<name>. Returns what to record."""
    dst = Path(job_dir) / "backup" / folder["name"]
    try:
        clone(Path(folder["path"]), dst)
    except OSError as e:
        import errno

        why = (
            "it is on a different disk from Ombro's home"
            if e.errno == errno.EXDEV
            else "the disk cannot clone files"
            if e.errno in (errno.ENOTSUP, errno.EOPNOTSUPP)
            else str(e.strerror or e)
        )
        return {"backup": None, "backup_note": f"no backup was taken: {why}"}
    return {"backup": str(dst), "backup_note": "cloned before the job started"}


# ---------------------------------------------------------------------------
# Before and after


def manifest(root: Path, skip: tuple[str, ...] = ()) -> dict[str, tuple[int, int]] | None:
    """Every file under root (not following symlinks) with its size and modified
    time, or None if there are more than MANIFEST_MAX_FILES."""
    out: dict[str, tuple[int, int]] = {}
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        return out  # a root that has become a symlink is never followed
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        here = Path(dirpath)
        rel_dir = here.relative_to(root).as_posix()
        if rel_dir != "." and any(rel_dir == s or rel_dir.startswith(s + "/") for s in skip):
            dirnames[:] = []
            continue
        for name in filenames:
            p = here / name
            try:
                st = p.lstat()
            except OSError:
                continue
            rel = p.relative_to(root).as_posix()
            out[rel] = (st.st_size, st.st_mtime_ns)
            if len(out) > MANIFEST_MAX_FILES:
                return None
    return out


def diff(before: dict[str, tuple[int, int]] | None, after: dict[str, tuple[int, int]] | None) -> dict[str, Any]:
    if before is None or after is None:
        return {"too_large": True, "created": [], "changed": [], "removed": []}
    created = sorted(set(after) - set(before))
    removed = sorted(set(before) - set(after))
    changed = sorted(k for k in set(before) & set(after) if before[k] != after[k])
    return {"created": created, "changed": changed, "removed": removed}


def count(d: dict[str, Any]) -> int:
    return len(d.get("created") or []) + len(d.get("changed") or []) + len(d.get("removed") or [])
