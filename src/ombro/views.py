"""Views: what an interface shows, as plain data.

Each function reads the home's files and returns dicts and lists that can be
printed as JSON (`--json` on the commands) or shown by the terminal and
graphical interfaces. Nothing here writes, and no key's value is ever
included, masked or otherwise.
"""

from __future__ import annotations

import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from ombro import journal, keys, mdfile, outbox, jobs
from ombro import viewtypes as vt
from ombro.home import Home, crew_title, words_title
from ombro.settings import SetupError, load_limits, load_preferences


def version() -> str:
    # The core's own version, not the installed package's: the app's frozen sidecar carries
    # no package metadata, so asking importlib.metadata there gave "0.0.0".
    from ombro import __version__

    return __version__


def _when(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%dT%H:%M:%S")


# ---------------------------------------------------------------------------
# The crew


def crews(home: Home) -> vt.Crews:
    """Ombro, then every crew with its roles, by title. A role that cannot be
    loaded is listed with its problem rather than left out."""
    from ombro.roles import RoleError, load_lead, load_role

    limits = load_limits(home)
    default = load_preferences(home).default_crew
    try:
        lead = load_lead(home, limits)
        lead_view: vt.LeadView = {"name": "lead", "title": lead.title, "model": lead.model, "path": str(home.lead_dir)}
    except SetupError as e:
        lead_view = {"name": "lead", "title": "Ombro", "model": None, "path": str(home.lead_dir), "problem": str(e)}
    out: list[vt.CrewRow] = []
    names = home.crews()
    for crew in sorted(names, key=lambda c: (c != default, crew_title(home, c).lower())):
        meta: dict[str, Any] = {}
        path = home.crew_dir(crew) / "crew.md"
        try:
            meta = mdfile.read(path)[0] if path.is_file() else {}
        except mdfile.FrontMatterError:
            pass
        roles: list[vt.RoleRow] = []
        rdir = home.roles_dir(crew)
        for folder in (
            sorted(p for p in rdir.iterdir() if p.is_dir() and not p.name.startswith(".")) if rdir.is_dir() else []
        ):
            try:
                r = load_role(folder, limits)
                roles.append(
                    {
                        "name": r.name,
                        "title": r.title,
                        "kind": r.kind,
                        "model": r.model,
                        "tools": ["all"] if r.all_tools else list(r.tools),
                        "skills": list(r.skills),
                        "description": r.description,
                    }
                )
            except RoleError as e:
                from ombro.home import tidy_title

                roles.append({"name": folder.name, "title": tidy_title(folder.name), "problem": str(e)})
        out.append(
            {
                "name": crew,
                "title": crew_title(home, crew),
                "description": str(meta.get("description") or ""),
                "default": crew == default,
                "roles": roles,
            }
        )
    return {"lead": lead_view, "red_team": red_team(home), "default_crew": default, "crews": out}


def red_team(home: Home) -> vt.RedTeamView:
    """The red team's settings, for Settings › Crews."""
    from ombro import redteam

    st = redteam.settings(home)
    out: vt.RedTeamView = {
        "enabled": st.enabled,
        "title": redteam.TITLE,
        "description": redteam.DESCRIPTION,
        "model": st.model,
        "notes": st.notes,
        # Each paragraph on one line, so the page wraps it rather than the file's line breaks.
        "character": "\n\n".join(" ".join(p.split()) for p in redteam.SOUL.strip().split("\n\n")),
    }
    if st.problem:
        out["problem"] = st.problem
    return out


# ---------------------------------------------------------------------------
# Jobs


def _is_active(meta: dict[str, Any]) -> bool:
    return meta.get("status") == "running" and not jobs.is_dead(meta)


def job_row(job_dir: Path) -> vt.JobRow:
    meta, _ = jobs.read_job(job_dir)
    return {
        "job_id": job_dir.name,
        "crews": jobs.job_crews(meta),
        "status": meta.get("status"),
        "active": _is_active(meta),
        "brief": meta.get("brief", ""),
        "source": meta.get("source", ""),
        "created_at": meta.get("created_at"),
        "started_at": meta.get("started_at"),
        "finished_at": meta.get("finished_at"),
        "limit_hit": meta.get("limit_hit"),
        "total_tokens": jobs.usage(meta).get("total_tokens", 0),
        "waiting": outbox.waiting_count(job_dir),
        "seen_at": meta.get("seen_at"),
        "has_report": (job_dir / "report.md").is_file(),
        "path": str(job_dir),
        "name": jobs.job_name(job_dir.name),
        "chat": meta.get("chat"),
        "cleared_at": meta.get("cleared_at"),
        "nothing_new": meta.get("nothing_new") is True,
    }


def job_list(home: Home, crew: str | None = None) -> list[vt.JobRow]:
    return [job_row(d) for d in jobs.all_jobs(home, crew)]


def status(job_dir: Path) -> vt.JobStatus:
    meta, _ = jobs.read_job(job_dir)
    lim = meta.get("limits") or {}
    return {
        **job_row(job_dir),
        "pid": meta.get("pid") if meta.get("status") == "running" else None,
        "allowance": lim.get("allowance", "custom"),
        "usage": jobs.usage(meta),
        "interview_usage": jobs.interview_usage(meta),
        "limits": lim,
        "outbox": outbox.counts(job_dir),
        "outward": meta.get("outward") or {},
        "folders": meta.get("folders") or [],
        "tool_names": _tool_names(meta.get("tools") or {}),
    }


def _tool_names(tools: dict[str, Any]) -> list[str]:
    """The tools a job had, by name: built-in tools set up for it, then its MCP servers. Never their settings."""
    names = [str(t) for t in (tools.get("tools") or {})] if isinstance(tools.get("tools"), dict) else []
    servers = tools.get("servers") or {}
    return names + ([str(s) for s in servers] if isinstance(servers, dict) else [])


MARKDOWN_SHOWN = 512 * 1024  # a Markdown file bigger than this opens outside the app only


def _with_text(d: vt.Deliverable) -> vt.Deliverable:
    """A Markdown file carries its text, so the app can show it in the chat."""
    p = Path(d["path"])
    if d["exists"] and p.suffix.lower() in (".md", ".markdown"):
        try:
            if p.stat().st_size <= MARKDOWN_SHOWN:
                d["text"] = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            pass
    return d


def deliverables(home: Home, job_dir: Path) -> list[vt.Deliverable]:
    """The job's files, from the roles' results and the workspace: name, the
    role that made it, its full path, a file:// link, whether it is still there,
    and a Markdown file's text."""
    from ombro import report

    meta, _ = jobs.read_job(job_dir)
    try:
        facts = report.gather_facts(home, job_dir, str(meta.get("status") or "running"))
    except (OSError, mdfile.FrontMatterError):
        return []
    out: list[vt.Deliverable] = []
    for d in report._without_copies(facts.get("deliverables") or []):
        p = Path(d["path"])
        out.append(
            {
                "name": d.get("name") or p.name,
                "role": d.get("role", ""),
                "path": str(p),
                "url": p.as_uri(),
                "exists": p.is_file(),
                "kind": "deliverable",
            }
        )
    named = {d["path"] for d in out}
    for name, ev in (facts.get("folder_changes") or {}).items():
        root = Path(str(ev.get("path") or ""))
        for kind in ("created", "changed"):
            for rel in ev.get(kind) or []:
                if rel.split("/", 1)[0] in ("Archive", "For deletion") or not str(root):
                    continue  # Ombro's own keeping, not the job's output
                p = root / rel
                if str(p) in named or any(report._same_file(str(p), n) for n in named):
                    continue  # the same file the job already named, placed from its workspace
                out.append(
                    {
                        "name": f"shared/{name}/{rel}",
                        "role": "",
                        "path": str(p),
                        "url": p.as_uri(),
                        "exists": p.is_file(),
                        "kind": kind,
                    }
                )
    for path in facts.get("other_files") or []:
        p = Path(path)
        out.append(
            {"name": p.name, "role": "", "path": str(p), "url": p.as_uri(), "exists": p.is_file(), "kind": "other"}
        )
    return [_with_text(d) if d["kind"] != "other" else d for d in out]


def chat_list(home: Home) -> list[vt.ChatRow]:
    """Saved chats, pinned first, then most recently used first: title (never the file name), when, and where.
    A chat from before titles is shown by its date."""
    folder = home.chats_dir
    out: list[vt.ChatRow] = []
    for p in folder.glob("*.md") if folder.is_dir() else []:
        try:
            meta, body = mdfile.read(p)
        except (OSError, mdfile.FrontMatterError):
            continue
        updated = str(meta.get("updated_at") or meta.get("started_at") or "")
        title = str(meta.get("title") or "").strip()
        if not title:  # untitled (a thinking model once often gave no title): its first words
            first = re.search(r"^\*\*You \([^)]*\):\*\* (.+)$", body, re.M)
            title = words_title(first.group(1)) if first else ""
        if not title:
            m = jobs.WHEN.search(p.stem)
            title = f"Chat of {m.group(1)[6:8]}/{m.group(1)[4:6]}/{m.group(1)[:4]}" if m else p.stem
        stamp = datetime.fromtimestamp(p.stat().st_mtime)
        out.append(
            {
                "name": p.stem,
                "title": title,
                "path": str(p),
                "updated_at": updated,
                "when": f"{stamp.day} {stamp:%b}, {stamp:%H:%M}",
                "id": meta.get("id"),
                "jobs": [str(j) for j in meta.get("jobs") or []],
                "via": str(meta.get("via") or ""),
            }
        )
    out.sort(key=lambda c: (c["updated_at"], c["name"]), reverse=True)
    from ombro import pins

    held = set(pins.pinned(home))
    for c in out:
        c["pinned"] = pins.key(c) in held
    out.sort(key=lambda c: not c["pinned"])  # pinned first, each part still most recent first
    return out


def report(home: Home, job_dir: Path) -> vt.Report:
    path = job_dir / "report.md"
    text = path.read_text(encoding="utf-8") if path.is_file() else None
    return {
        **job_row(job_dir),
        "report_path": str(path),
        "report": text,
        "deliverables": deliverables(home, job_dir),
        "workspace": str(job_dir / "workspace"),
    }


def brief(job_dir: Path) -> vt.Brief:
    return {**job_row(job_dir), "spec": jobs.brief_text(job_dir)}


def journal_events(job_dir: Path, include_model_calls: bool = False) -> list[dict[str, Any]]:
    return [
        e for e in journal.read(job_dir / "journal.jsonl") if include_model_calls or e.get("action") != "model_call"
    ]


# ---------------------------------------------------------------------------
# Settings and the rest


def key_list(home: Home) -> vt.KeyList:
    """Which keys are set and what uses them. Never a value, not even masked."""
    stored = keys.read_env(home)
    uses = keys.key_uses(home)
    rows: list[vt.KeyRow] = []
    for name in sorted(set(stored) | set(uses)):
        source = "keys.env" if stored.get(name) else "environment" if os.environ.get(name) else None
        rows.append({"name": name, "set": source is not None, "source": source, "used_by": uses.get(name, [])})
    sign_ins: list[vt.SignIn] = []
    try:
        from ombro import oauth
        from ombro.settings import load_tool_settings

        for n, c in load_tool_settings(home).servers.items():
            if c.get("url"):
                sign_ins.append({"server": n, "status": oauth.status(home, n)})
    except Exception:
        pass
    return {"keys": rows, "sign_ins": sign_ins, "file": str(home.env)}


def schedule_list(home: Home, crew: str | None = None) -> list[vt.ScheduleRow]:
    from ombro import schedules

    by = schedules.scheduled_jobs(home)
    now = datetime.now()
    out: list[vt.ScheduleRow] = []
    for s in schedules.all_schedules(home, crew):
        nxt = None
        if s.cron and s.enabled:
            n = s.next_slots(now)
            nxt = n[0].isoformat(timespec="minutes") if n else None
        recent = by.get(s.name, [])
        last: vt.LastJob | None = None
        if recent:
            rd, m = recent[-1]
            last = {
                "job_id": rd.name,
                "due": m.get("due"),
                "status": m.get("status"),
                "waiting": outbox.waiting_count(rd),
            }
        try:
            spec_title = jobs.first_line(mdfile.read(s.spec_path(home))[1], 120) if s.spec else ""
        except (SetupError, OSError, mdfile.FrontMatterError):
            spec_title = ""
        out.append(
            {
                "name": s.name,
                "enabled": s.enabled,
                "cron": s.cron_text,
                "spec": s.spec,
                "crews": s.crews,
                "when": s.when,
                "until": s.until.isoformat() if s.until else None,
                "ended": s.ended(now),
                "catch_up": s.catch_up,
                "only_new": s.only_new,
                "spec_title": spec_title,
                "next": nxt,
                "last_job": last,
                "problem": s.error,
                "path": str(s.path),
            }
        )
    return out


def spec_list(home: Home, crew: str | None = None) -> list[vt.SpecRow]:
    from ombro.cli import saved_specs

    out: list[vt.SpecRow] = []
    for name, path in saved_specs(home, crew):
        try:
            meta, body = mdfile.read(path)
        except mdfile.FrontMatterError:
            meta, body = {}, ""
        raw = meta.get("crews") or []
        out.append(
            {
                "name": name,
                "path": str(path),
                "modified": _when(path.stat().st_mtime),
                "crews": [str(c) for c in raw] if isinstance(raw, list) else [str(raw)],
                "title": jobs.first_line(body, 120),
            }
        )
    return out


def folder_list(home: Home) -> vt.FolderList:
    from ombro import folders

    grants, declined = folders.load(home)
    rows: list[vt.FolderRow] = []
    for g in grants.values():
        try:
            folders.check_place(g.path, home)
            problem = None
        except folders.FolderError as e:
            problem = str(e)
        rows.append(
            {
                "name": g.name,
                "path": str(g.path),
                "access": g.access,
                "backup": folders.backup_hint(g.path, home) if g.access == "write" else None,
                "problem": problem,
            }
        )
    return {"folders": rows, "declined": [str(d) for d in declined], "file": str(home.folders)}


def tool_list(home: Home, settings=None, signing: dict | None = None, fresh: bool = False) -> vt.ToolList:
    """The built-in tools with their provider and call limit, the MCP servers by address or
    command (never their secret headers or environment), and whether code.run can work here."""
    from ombro import folders, sandbox
    from ombro.settings import PROVIDER_TOOLS, load_tool_settings

    settings = settings or load_tool_settings(home)
    try:
        limits = load_limits(home, None, settings)
    except SetupError:
        limits = None
    native: list[vt.NativeTool] = []
    for name in (
        "web.search",
        "web.fetch",
        "workspace.read",
        "workspace.write",
        "workspace.edit",
        "workspace.list",
        "workspace.place",
        "code.run",
    ):
        cfg = settings.tools.get(name, {})
        native.append(
            {
                "tool": name,
                "provider": settings.provider_for(name) if name in PROVIDER_TOOLS else None,
                "max_calls": cfg.get("max_calls"),
                "calls": limits.max_calls_for(name) if limits else None,
                "search": _search_settings(home, settings) if name == "web.search" else None,
            }
        )
    from ombro import oauth

    signing = signing or {}
    servers: list[vt.ServerRow] = []
    for name, cfg in settings.servers.items():
        secrets = sorted({*(cfg.get("env") or {}), *(cfg.get("headers") or {})})
        state = signing.get(name) or {}
        sign_in = oauth.status(home, name) if cfg.get("url") else None
        if sign_in == "not signed in" and state.get("state") == "not needed":
            sign_in = "no sign-in needed"
        elif sign_in == "not signed in" and cfg.get("headers"):
            sign_in = "uses its key"
        servers.append(
            {
                "server": name,
                "command": cfg.get("command"),
                "args": cfg.get("args") or [],
                "url": cfg.get("url"),
                "secrets": secrets,
                "sign_in": sign_in,
                "signing_in": state.get("state") == "waiting",
                "problem": state.get("problem"),
            }
        )
    from ombro import apitool

    apis: list[vt.ApiRow] = [
        {
            "name": n,
            "url": c["url"],
            "about": c.get("about") or "",
            "how_to": c.get("how_to") or "",
            "access": c.get("class") or "external",
            "get_looks_up": apitool.gets_look_up(c),
            "send_key": c.get("send_key") or "bearer",
            "key": c.get("key"),
            "key_set": bool(c.get("key") and keys.get_key(home, c["key"])),
            "calls": c.get("max_calls"),
        }
        for n, c in settings.apis.items()
    ]
    from ombro import composio

    account: vt.ComposioAccount | None = composio.view(home, settings.composio, fresh)  # type: ignore[assignment]
    return {
        "native": native,
        "servers": servers,
        "apis": apis,
        "composio": account,
        "sandbox": sandbox.unavailable_reason(),
        "folders": folders.granted_names(home),
        "browser": _browser_name(settings),
    }


def _search_settings(home: Home, settings: Any) -> vt.SearchSettings:
    from ombro.settings import KAGI_KEY, OPTIONAL_KEYS, PROVIDER_KEYS

    have = {}
    for p in [*PROVIDER_KEYS, *OPTIONAL_KEYS]:
        name = settings.key_name(p) or OPTIONAL_KEYS.get(p)
        have[p] = bool(name and keys.get_key(home, name))
    have["kagi"] = bool(keys.get_key(home, KAGI_KEY))
    return {
        "engine": settings.search_engine(),
        "searxng": settings.providers.get("searxng", {}).get("endpoint"),
        "custom": settings.providers.get("custom", {}).get("endpoint"),
        "send_key": str(settings.providers.get("custom", {}).get("send_key") or "bearer"),
        "keys": have,
    }


def browser_view(home: Home) -> vt.BrowserView:
    from ombro import browser
    from ombro.settings import load_tool_settings

    from ombro.settings import load_preferences

    prefs = load_preferences(home)
    cfg = load_tool_settings(home).providers.get("browser") or {}
    choice = "off" if cfg.get("off") else str(cfg.get("path") or "auto")
    found = browser.find_browser(cfg)
    endpoint = found.get("endpoint") if found else (cfg.get("endpoint") or os.environ.get("OMBRO_BROWSER_ENDPOINT"))
    using, problem = None, None
    if choice == "off":
        problem = "Turned off: crews and chat can't read web pages (search still works)."
    elif found and "endpoint" in found:
        if browser.answers(found["endpoint"]):
            using = "the browser container" if found["endpoint"].startswith("http://browser") else found["endpoint"]
        else:
            problem = f"No browser answers at {found['endpoint']}. In Docker, start it with --profile browser."
    elif found:
        using = browser._name(found["path"])
    else:
        problem = "No browser found. Install Chrome, Chromium, Edge, Brave, Vivaldi or Helium, and crews and chat can read web pages."
    return {
        "choice": choice,
        "using": using,
        "installed": browser.installed(),
        "endpoint": endpoint,
        "problem": problem,
        "web_mode": prefs.web_mode,
        "allowed_sites": prefs.allowed_sites,
        "signed_in_sites": prefs.signed_in_sites,
    }


def _browser_name(settings: Any) -> str | None:
    from ombro import browser

    found = browser.find_browser(settings.providers.get("browser"))
    if not found:
        return None
    return found.get("endpoint") or Path(found["path"]).name


def model_list(home: Home) -> vt.ModelList:
    """Each model connection with its models, the default, and who uses which. Keys by name only."""
    from ombro import models

    connections: list[vt.Connection] = models.connections(home)  # type: ignore[assignment]
    presets: list[vt.ProviderPreset] = [dict(p) for p in models.PRESETS]
    return {
        "connections": connections,
        "default": load_lead_model(home),
        "presets": presets,
        "chatgpt": chatgpt_view(home),
    }


# Signing in with ChatGPT from the app, while it lasts: {"signing_in", "problem", "welcome"}.
CHATGPT_SIGNING: dict[str, Any] = {}


def chatgpt_view(home: Home) -> vt.ChatGPTPlan:
    from ombro import chatgpt

    st = chatgpt.status(home)
    return {
        "state": st["state"],
        "email": st["email"],
        "signing_in": bool(CHATGPT_SIGNING.get("signing_in")),
        "problem": CHATGPT_SIGNING.get("problem"),
        "welcome": CHATGPT_SIGNING.get("welcome"),
        "usage_url": chatgpt.USAGE_URL,
    }


def approval_row(a: outbox.Action, home: Home | None = None) -> vt.ApprovalRow:
    d = a.as_dict()
    try:
        crews = jobs.job_crews(jobs.read_job(a.job_dir)[0])
    except (OSError, mdfile.FrontMatterError):
        crews = []
    return {
        "ref": a.ref,
        "crews": [crew_title(home, c) if home else c for c in crews],
        "long_ref": a.long_ref,
        "job_id": a.job_id,
        "job_name": jobs.job_name(a.job_id),
        "status": a.status,
        "tool": a.tool,
        "summary": a.summary(120),
        "role": str(d.get("role") or ""),
        "reason": str(d.get("reason") or ""),
        "class": str(d.get("class") or ""),
        "edited": a.edited,
        "arguments": a.arguments,
    }


def approval_list(home: Home) -> list[vt.ApprovalRow]:
    """What waits for the user's yes, across every job."""
    return [approval_row(a, home) for a in outbox.waiting(home)]


def hub_counts(home: Home) -> vt.HubCounts:
    from ombro import hub

    c = hub.counts(home)
    return {
        "needs_you": c["needs-you"],
        "done": c["done"],
        "heads_up": c["heads-up"],
        "idea": c["idea"],
        "total": c["total"],
        "new": c["new"],
    }


def hub_page(home: Home) -> vt.HubPage:
    """The app's Hub: every job, approval and alert, running, new or completed."""
    from ombro import hub

    return {"items": hub.page(home)}  # type: ignore[typeddict-item]


def hub_view(home: Home, kind: str | None = None) -> vt.HubView:
    """Everything that wants your attention: approvals, finished jobs, alerts and ideas."""
    from ombro import hub

    rows = hub.feed(home)
    if kind:
        wanted = {k.strip() for k in kind.split(",")}
        rows = [r for r in rows if r["kind"] in wanted]
    return {"items": rows, "counts": hub_counts(home)}  # type: ignore[typeddict-item]


def watch_list(home: Home) -> vt.WatchList:
    """Settings › Watching: every watch, the calendars it can read, and today's tokens."""
    from datetime import datetime, timezone

    from ombro import calendars, folders, followups, upcoming, watches
    from ombro.settings import format_duration, load_tool_settings

    now = datetime.now(timezone.utc)
    rows: list[vt.WatchRow] = []
    for w in watches.all_watches(home):
        st = watches.read_state(home, w.name)
        rows.append(
            {
                "name": w.name,
                "title": w.title or w.name.replace("-", " ").capitalize(),
                "source": w.source,
                "every": format_duration(w.every),
                "calendars": w.calendars,
                "folder": w.folder,
                "rules_note": w.rules_note,
                "sites": w.sites,
                "rule": w.rule,
                "enabled": w.enabled,
                "catch_up": w.catch_up,
                "problem": w.error,
                "looked": st.get("looked"),
            }
        )
    prefs, titles = load_preferences(home), calendars.titles(home)
    return {
        "watches": rows,
        "calendars": [
            {"name": n, "title": titles[n], "host": calendars.describe(u)} for n, u in calendars.links(home).items()
        ],
        "tokens_today": watches.used_today(home, now),
        "allowance": watches.ALLOWANCE.get(prefs.proactivity, 0),
        "upcoming": [
            {
                "key": i.key,
                "day": i.day.isoformat(),
                "time": i.at.strftime("%H:%M") if i.at else None,
                "text": i.text,
                "source": i.source,
            }
            for i in upcoming.ahead(home)
        ],
        "not_interested": followups.lines(home),
        "composio": bool(load_tool_settings(home).composio),
        "folders": [{"name": n, "path": str(g.path)} for n, g in sorted(folders.load(home)[0].items())],
    }


def approval(home: Home, ref: str) -> vt.ApprovalDetail:
    """One approval in full: what it will send and where, why, and the job it came from."""
    a = outbox.find(home, ref)
    skill = outbox.skill_view(home, a) if a.tool == outbox.SKILL_TOOL else None
    return {**approval_row(a, home), "skill": skill}


def role(home: Home, crew: str, name: str) -> vt.RoleDetail:
    """One role: its settings and its soul, as written."""
    from ombro.roles import load_lead, load_role

    limits = load_limits(home)
    r = load_lead(home, limits) if name == "lead" else load_role(home.roles_dir(crew) / name, limits)
    return {
        "name": r.name,
        "crew": crew if name != "lead" else "",
        "title": r.title,
        "kind": r.kind,
        "model": r.model,
        "description": r.description,
        "tools": ["all"] if r.all_tools else list(r.tools),
        "skills": list(r.skills),
        "all_skills": r.all_skills,
        "soul": r.soul,
        "path": str(r.path),
    }


CHAT_ARCHIVE = "Archive"  # under the chats folder: chats removed from the list, kept as they were


def archive_chat(home: Home, name: str) -> Path:
    """Move a saved chat out of the list into the chats folder's Archive/, as it is. Never replaces
    a chat already there (a second one of the same name gets -2, -3…). Returns where it went."""
    path = home.chats_dir / f"{name}.md"
    if "/" in name or "\\" in name or name.startswith(".") or not path.is_file():
        raise LookupError(f"no chat called {name!r}")
    folder = home.chats_dir / CHAT_ARCHIVE
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / path.name
    n = 2
    while target.exists():
        target = folder / f"{name}-{n}.md"
        n += 1
    from ombro import pins

    row = next((c for c in chat_list(home) if c["name"] == name), None)
    path.rename(target)
    if row and row["pinned"]:  # out of the list, so no longer pinned in it
        pins.set_pinned(home, pins.key(row), False)
    return target


def pin_chat(home: Home, name: str, on: bool) -> list[vt.ChatRow]:
    """Pin a saved chat to the top of the list, or unpin it. Returns the list."""
    from ombro import pins

    row = next((c for c in chat_list(home) if c["name"] == name), None)
    if row is None:
        raise LookupError(f"no chat called {name!r}")
    pins.set_pinned(home, pins.key(row), on)
    return chat_list(home)


def chat(home: Home, name: str) -> vt.ChatDetail:
    """One saved chat: its title, the jobs it started, and its turns (yours and Ombro's)."""
    from ombro.chat import current_labels, parse_entries, turns

    path = home.chats_dir / f"{name}.md"
    if "/" in name or not path.is_file():
        raise LookupError(f"no chat called {name!r}")
    meta, body = mdfile.read(path)
    row = next((c for c in chat_list(home) if c["name"] == name), None)
    if row is None:
        raise LookupError(f"the chat {name!r} can't be read")
    return {
        **row,
        "turns": [
            {"who": "you" if who == "user" else "lead", "text": text}
            for who, text in turns(parse_entries(current_labels(meta, body)))
        ],
    }


def limit_values(home: Home) -> dict[str, Any]:
    return load_limits(home).to_dict()


def preferences(home: Home) -> vt.Preferences:
    from ombro import thinking

    p = load_preferences(home)
    outward = p.outward
    preset = outward.get("preset") if isinstance(outward, dict) else outward
    return {
        "name": p.name,
        "theme": p.theme,
        "default_crew": p.default_crew,
        "default_crew_title": crew_title(home, p.default_crew),
        "editor": p.editor,
        "outward": str(preset or "balanced"),
        "instructions_set": bool(p.instructions.strip()),
        "instructions": p.instructions,
        "background_feed": p.background_feed,
        "notifications": p.notifications,
        "open_handover": p.open_handover,
        "proactivity": p.proactivity,
        "quiet_hours": p.quiet_hours,
        "digest_at": p.digest_at,
        "thinking": p.thinking or thinking.DEFAULT,
        "thinking_set": bool(p.thinking),
        "files": {"config": str(home.preferences_config), "instructions": str(home.instructions)},
    }


def project_list(home: Home) -> vt.ProjectList:
    from ombro import projects

    return {"projects": [p.row() for p in projects.load(home)], "file": str(projects.path(home))}


def crew_memory(home: Home) -> vt.MemoryView:
    from ombro import memory

    cap = load_limits(home).memory_notes_max_chars
    out: list[vt.CrewMemory] = []
    for crew in home.crews():
        notes = memory.read_notes(home, crew)
        out.append(
            {
                "crew": crew,
                "title": crew_title(home, crew),
                "lines": [ln.row() for ln in memory.note_lines(notes)],
                "size": notes.size,
                "cap": cap,
            }
        )
    return {"crews": out}


# ---------------------------------------------------------------------------
# The summary an interface opens with


def summary(home: Home) -> vt.Summary:
    """Who you are, the crew, and what is going on: the opening header's data,
    and `ombro summary`."""
    from ombro import schedules

    team = crews(home)
    job_rows = job_list(home)
    try:
        enabled = sum(1 for s in schedules.all_schedules(home) if s.enabled and not s.error)
    except (SetupError, OSError):
        enabled = 0
    from ombro.session import setup_needed

    # Before a model is connected, no model is in use and no crew can work yet.
    ready = setup_needed(home) is None
    try:
        model = load_lead_model(home) if ready else None
    except SetupError:
        model = None
    prefs = preferences(home)
    return {
        "name": prefs["name"],
        "version": version(),
        "model": model,
        "outward": prefs["outward"],
        "lead": team["lead"],
        "crews": team["crews"],
        "red_team": team["red_team"],
        "counts": {
            "crews": len(team["crews"]),
            "crews_ready": sum(1 for c in team["crews"] if any("problem" not in r for r in c["roles"])) if ready else 0,
            "active_jobs": sum(1 for r in job_rows if r["active"]),
            "scheduled_jobs": enabled,
            "waiting": sum(r["waiting"] for r in job_rows),
            "unseen_jobs": len(unseen := [r for r in job_rows if is_unseen(r)]),
            "alerts": _unseen(home, "heads-up"),
            "ideas": _unseen(home, "idea"),
        },
        "active_ids": [r["job_id"] for r in job_rows if r["active"]],
        "unseen": [
            {
                "job_id": r["job_id"],
                "status": r["status"],
                "brief": r["brief"],
                "finished_at": r["finished_at"],
                "waiting": r["waiting"],
            }
            for r in unseen
        ],
    }


def _unseen(home: Home, kind: str) -> int:
    """Alerts (heads-up) or ideas in the Hub you haven't seen yet."""
    from ombro import hub

    return sum(1 for it in hub.items(home) if it.kind == kind and it.status in ("new", "snoozed"))


def is_unseen(row: vt.JobRow) -> bool:
    """Finished, with a report, and not yet seen: the Hub's "new" and the menu bar's alert."""
    return row["status"] != "running" and not row["seen_at"] and row["has_report"]


def since_last(home: Home) -> vt.SinceLast:
    """What an interface says on opening: jobs finished that you have not seen, and
    actions waiting. Showing it does not mark anything seen; showing a job's
    report or its notice does."""
    s = summary(home)
    return {"finished": s["counts"]["unseen_jobs"], "waiting": s["counts"]["waiting"], "jobs": s["unseen"]}


def load_lead_model(home: Home) -> str | None:
    """The model Ombro talks with, as models.md names it (e.g. deepseek-chat)."""
    from ombro.roles import load_lead
    from ombro.settings import load_models

    lead = load_lead(home, load_limits(home))
    models = load_models(home)
    spec = models.get(lead.model) or models.get("default")
    return spec.model if spec else None
