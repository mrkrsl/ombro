"""`ombro circle`: your circle's folders and people, sending an update, and what has arrived.

Sending from here is the user's own yes: `ombro circle send` shows where the update goes and who
else it reaches, and asks before it signs and writes (unless --yes).
"""

from __future__ import annotations

import sys

from ombro import circle
from ombro.circle import CircleError
from ombro.home import Home
from ombro.settings import SetupError

STATE_WORDS = {"waiting": "waiting for you to accept", "accepted": "accepted", "ignored": "ignored", "muted": "muted"}


def _cli():
    from ombro import cli

    return cli


def cmd_circle(args) -> int:
    cli = _cli()
    home = cli._home()
    action = args.action or "show"
    rest = list(args.rest or [])
    try:
        if action == "show":
            circle.scan(home)
            if args.json:
                return cli._print_json(circle.status(home))
            return _show(home)
        if action == "add":
            if not rest:
                raise cli.CliError("Give the folder: `ombro circle add ~/Dropbox/Marketing --name marketing`.")
            return _add(home, rest[0], args.name, args.your_name)
        if action == "leave":
            name = _one(rest, "Name the folder: `ombro circle leave marketing`.")
            f = circle.leave(home, name)
            print(
                f"Left {f.name} ({f.path}). Nothing more is read from it or written to it. What already "
                "arrived is kept, and so are your own files there."
            )
            return 0
        if action in ("accept", "ignore", "mute", "unmute"):
            if len(rest) != 2:
                raise cli.CliError(f"Say which folder and who: `ombro circle {action} marketing anne`.")
            m = circle.set_state(home, rest[0], rest[1], action)
            where = "everywhere" if action in ("mute", "unmute") else f"on {rest[0]}"
            print(f"{m.name} is {STATE_WORDS[m.state]} {where}.")
            if action == "accept":
                print(f"Their fingerprint is {circle.fingerprint(m.key)}: compare it with them if you can.")
                got = circle.scan(home)
                if got.arrived:
                    print(f"{_count(len(got.arrived), 'update')} from them arrived.")
            return 0
        if action == "about":
            if not rest:
                raise cli.CliError(
                    'Say who and what they care about: `ombro circle about bob "Finance and investors"`.'
                )
            p = circle.set_about(home, rest[0], " ".join(rest[1:]))
            print(f"{p.name} cares about: {p.about}" if p.about else f"Cleared what {p.name} cares about.")
            return 0
        if action == "send":
            text = " ".join(rest).strip()
            if not text and not sys.stdin.isatty():
                text = sys.stdin.read().strip()
            if not args.to or not text:
                raise cli.CliError('Say who and what: `ombro circle send --to bob,anne "We\'re going with option B."`.')
            return _send(home, [t.strip() for t in args.to.split(",") if t.strip()], text, args.yes)
        if action == "updates":
            circle.scan(home)
            found = circle.updates(home)
            if args.json:
                return cli._print_json(found)
            return _updates(home, found, args.all)
        if action == "forget":
            uid = _one(rest, "Give the update's id, as `ombro circle updates` shows it.")
            circle.forget(home, uid)
            print(f"Forgot {uid}. It won't come back, even if it's still in a folder.")
            return 0
        if action == "check":
            return _check(home)
    except CircleError as e:
        raise cli.CliError(str(e)) from None
    except SetupError as e:
        raise cli.CliError(f"circle.md has a problem: {e}") from None
    raise cli.CliError(f"unknown action {action!r}")


def _one(rest: list[str], hint: str) -> str:
    if len(rest) != 1:
        raise _cli().CliError(hint)
    return rest[0]


def _count(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _show(home: Home) -> int:
    st = circle.status(home)
    me = st["me"]
    if not st["folders"]:
        print("Your circle is empty.")
        print(
            "Make a folder in Dropbox, Drive or similar, share it with the people you want to keep in the loop,\n"
            "then add it with `ombro circle add <folder> --name <name>`. Everyone on a folder sees what you send to it."
        )
        if me.get("fingerprint"):
            print(f"\nYou: {me['name'] or '(no name yet)'}, fingerprint {me['fingerprint']}")
        return 0
    print(f"You: {me['name']} ({me['id']}), fingerprint {me['fingerprint']}\n")
    if st["people"]:
        print("People:")
        for p in st["people"]:
            new = f", {_count(p['new'], 'new update')}" if p["new"] else ""
            print(f"  {p['name']} ({p['id']}) on {', '.join(p['folders'])}: {STATE_WORDS[p['state']]}{new}")
            print(f"      cares about: {p['about'] or '(not said: `ombro circle about ' + p['id'] + ' …`)'}")
            print(f"      fingerprint: {p['fingerprint']}")
        print()
    print("Folders:")
    for f in st["folders"]:
        where = "" if f["reachable"] else "  (can't be reached just now)"
        print(f"  {f['name']}: {f['path']}{where}")
        for m in f["members"]:
            changed = "  KEY CHANGED: don't trust it until you've checked with them" if m["key_changed"] else ""
            print(f"      {m['name']} ({m['id']}): {STATE_WORDS[m['state']]}{changed}")
            if m["state"] == "waiting":
                print(f"          `ombro circle accept {f['name']} {m['id']}`, or ignore")
        if not f["members"]:
            print("      nobody else yet")
        for why, n in f["refused"].items():
            print(f"      {_count(n, 'file')} ignored: {why}")
    if st["new"]:
        print(f"\n{_count(st['new'], 'new update')}: `ombro circle updates`.")
    print(f"\nFile: {circle.circle_md(home)}")
    return 0


def _add(home: Home, path: str, name: str | None, your_name: str | None) -> int:
    from ombro import folders
    from ombro.settings import set_preference

    if your_name:
        set_preference(home, "name", " ".join(your_name.split()))
    elif not circle.my_name(home):
        if not sys.stdin.isatty():
            raise CircleError(
                "Ombro needs your name first, so the people in your circle know who this is: add --your-name."
            )
        given = input("Your name, as the people in your circle know you: ").strip()
        if not given:
            print("Nothing was added.")
            return 1
        set_preference(home, "name", " ".join(given.split()))
    taken = set(circle.load(home).folders)
    name = name or folders.suggest_name(path, taken)
    f = circle.add_folder(home, path, name)
    me = circle.me(home)
    print(f"Added {f.name}: {f.path}. Your Ombro writes into {f.me}/ there.")
    print(f"Your fingerprint is {me['fingerprint']}. Read it to the others so they can check it's you.")
    waiting = [m for m in f.members.values() if m.state == "waiting"]
    for m in waiting:
        print(f"{m.name}'s Ombro is already there: `ombro circle accept {f.name} {circle.member_id(m.name, m.key)}`.")
    print("An update can't be recalled. Once someone's Ombro has it, they have it.")
    return 0


def _send(home: Home, to: list[str], text: str, yes: bool) -> int:
    r = circle.route(home, to)
    print(f"To {', '.join(p.name for p in r.to)}, written to {', '.join(r.folders)}:")
    print("  " + "\n  ".join(circle.normal_body(text).splitlines()))
    if r.also():
        print(r.also())
    if not yes:
        if not sys.stdin.isatty():
            raise CircleError("add --yes to send without asking")
        if input("Send it? [y/N] ").strip().lower() not in ("y", "yes"):
            print("Nothing was sent.")
            return 1
    sent = circle.send(home, to, text, source="ombro circle send")
    print(f"Sent ({sent.id}), to {', '.join(sent.written)}.")
    for folder, why in sent.failed.items():
        print(f"Couldn't write to {folder}: {why}. The others have it.", file=sys.stderr)
    return 0


def _updates(home: Home, found: list[dict], show_all: bool) -> int:
    if not found:
        print("Nothing has arrived from your circle yet.")
        return 0
    shown = found if show_all else found[:20]
    for u in shown:
        muted = " (muted)" if u["muted"] else ""
        print(f"{u['name']}, {circle.when(u['sent'])}{muted}  [{u['id']}]")
        print("  " + "\n  ".join(u["text"].splitlines()) + "\n")
    if len(found) > len(shown):
        print(f"…and {len(found) - len(shown)} older: `ombro circle updates --all`.")
    circle.mark_viewed(home)
    return 0


def _check(home: Home) -> int:
    got = circle.scan(home)
    for f, mid, name in got.joined:
        print(f"{name}'s Ombro joined {f}: `ombro circle accept {f} {mid}`, or ignore.")
    for f, mid, name in got.changed_keys:
        print(f"{name}'s key changed on {f}. Nothing new from them is trusted until you check and accept again.")
    if got.arrived:
        print(f"{_count(len(got.arrived), 'update')} arrived.")
    for f, rel, why in got.refused:
        print(f"Ignored {f}/{rel}: {why}")
    for f in got.unreachable:
        print(f"Couldn't read {f} just now (is the drive there?)")
    if not (got.changed or got.unreachable):
        print("Nothing new.")
    st = circle.status(home)
    for f in st["folders"]:
        for why, n in f["refused"].items():
            print(f"So far in {f['name']}: {_count(n, 'file')} ignored: {why}")
    return 0
