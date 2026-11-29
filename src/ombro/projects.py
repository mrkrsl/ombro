"""What the user has on: the projects they're working on, in preferences/projects.md.

All of it is optional. With none, nothing is sent. Each project is a heading with a sentence or two
under it; a comment under the heading keeps its id (so a rename doesn't lose it) and whether it is
paused. A person can edit the file by hand: a heading with no comment gets an id from its name.

    ## Heliotrope
    <!-- id: heliotrope · paused -->
    An e-commerce idea, on hold until the spring.

The UI never calls them projects: it says "What's on your plate?" and uses their names.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from ombro import mdfile
from ombro.home import Home

NAME_MAX = 60
ABOUT_MAX = 1_000
MAX_PROJECTS = 30

PROJECTS_BODY = """\
<!--
What you have on at the moment: one heading for each, with a sentence or two about it.
The Lead is given these in every chat, and uses the one the conversation is about.
A paused one is only named. Comments like this one are not sent to the model.
-->
"""

_META = re.compile(r"^<!--\s*id:\s*([a-z0-9][a-z0-9-]*)\s*(·\s*paused\s*)?-->\s*$", re.M)


class ProjectError(ValueError):
    """A list of projects that can't be saved. The message says why, for the person."""


@dataclass
class Project:
    id: str
    name: str
    about: str
    paused: bool = False

    def row(self) -> dict:
        return {"id": self.id, "name": self.name, "about": self.about, "paused": self.paused}


def path(home: Home) -> Path:
    return home.root / "preferences" / "projects.md"


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40].strip("-") or "project"


def _unique(base: str, taken: set[str]) -> str:
    found, n = base, 2
    while found in taken:
        found, n = f"{base}-{n}", n + 1
    taken.add(found)
    return found


def parse(body: str) -> list[Project]:
    """The projects in a projects.md body, in order."""
    found: list[Project] = []
    taken: set[str] = set()
    parts = re.split(r"^##[ \t]+(.+?)[ \t]*$", body, flags=re.M)
    for i in range(1, len(parts) - 1, 2):
        name = " ".join(parts[i].split())[:NAME_MAX]
        text = parts[i + 1]
        meta = _META.search(text)
        given = meta.group(1) if meta else ""
        paused = bool(meta and meta.group(2))
        about = mdfile.prompt_text(text)
        if not name:
            continue
        found.append(Project(_unique(given or slug(name), taken), name, about, paused))
    return found


def load(home: Home) -> list[Project]:
    p = path(home)
    if not p.is_file():
        return []
    return parse(mdfile.read(p)[1])


def render(projects: list[Project]) -> str:
    out = [PROJECTS_BODY]
    for pr in projects:
        mark = " · paused" if pr.paused else ""
        out.append(f"\n## {pr.name}\n<!-- id: {pr.id}{mark} -->\n")
        if pr.about.strip():
            out.append(pr.about.strip() + "\n")
    return "".join(out)


def tidy(rows: list[dict], old: list[Project] | None = None) -> list[Project]:
    """Projects from what a person sent: blank ones dropped, each checked, ids kept for the ones
    that had them and made for new ones."""
    keep_ids = {p.id for p in old or []}
    taken: set[str] = set()
    found: list[Project] = []
    for r in rows:
        if not isinstance(r, dict):
            raise ProjectError("Each one is a name and a sentence or two about it.")
        name = " ".join(str(r.get("name") or "").split())
        about = str(r.get("about") or "").strip()
        if not name and not about:
            continue  # the blank one ready to type in
        if not name:
            raise ProjectError("Give each one a name.")
        if len(name) > NAME_MAX:
            raise ProjectError(f"“{name[:30]}…” is a long name: keep names under {NAME_MAX} characters.")
        if len(about) > ABOUT_MAX:
            raise ProjectError(f"What you wrote about {name} is long: keep it under {ABOUT_MAX:,} characters.")
        if "<!--" in about or "-->" in about or re.search(r"^##", about, re.M):
            raise ProjectError(f"What you wrote about {name} can't hold comments or ## headings.")
        given = str(r.get("id") or "")
        pid = _unique(given if given in keep_ids else slug(name), taken)
        found.append(Project(pid, name, about, bool(r.get("paused"))))
    if len(found) > MAX_PROJECTS:
        raise ProjectError(f"That's more than {MAX_PROJECTS}. Pause or remove some you've finished with.")
    names = [p.name.lower() for p in found]
    twice = next((p.name for p in found if names.count(p.name.lower()) > 1), None)
    if twice:
        raise ProjectError(f"There are two called {twice}: give each its own name.")
    return found


def save(home: Home, rows: list[dict]) -> list[Project]:
    found = tidy(rows, load(home))
    p = path(home)
    p.parent.mkdir(parents=True, exist_ok=True)
    mdfile.write_atomic(p, render(found))
    return found


def add(home: Home, name: str, about: str, paused: bool | None = None) -> tuple[list[Project], bool]:
    """Add one, or change the one with that name (case aside): an empty `about` or a None `paused`
    leaves that as it was. Returns the list and whether it was new."""
    rows = [p.row() for p in load(home)]
    for r in rows:
        if r["name"].lower() == " ".join(name.split()).lower():
            r["about"] = about or r["about"]
            if paused is not None:
                r["paused"] = paused
            return save(home, rows), False
    return save(home, [*rows, {"name": name, "about": about, "paused": bool(paused)}]), True


PROMPT_RULE = (
    "What the user is working on at the moment. Each is background for conversations about it. "
    "Use only the one the conversation is about, and don't bring the others in unless the user does. "
    "If a request could be for more than one and it matters, ask which."
)


def prompt_text(projects: list[Project]) -> str:
    """For the Lead: the active ones in full, the paused ones by name only. Empty when there are none."""
    active = [p for p in projects if not p.paused]
    paused = [p for p in projects if p.paused]
    if not active and not paused:
        return ""
    lines = [PROMPT_RULE, ""]
    lines += [f"- {p.name}: {' '.join(p.about.split())}" if p.about.strip() else f"- {p.name}" for p in active]
    if paused:
        lines += [
            "",
            "Paused for now (don't bring these up; if the user does, you know the name): "
            + ", ".join(p.name for p in paused)
            + ".",
        ]
    return "\n".join(lines).strip()
