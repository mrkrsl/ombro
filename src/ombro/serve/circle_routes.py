"""Your circle's routes: the page's view (scanning first), adding and leaving folders, accepting and
muting people, what each cares about, sending an update and forgetting one. Each calls what
`ombro circle` calls. Sending here is the user's own yes, on the page."""

from __future__ import annotations

from typing import Any

from starlette.requests import Request
from starlette.routing import Route

from ombro import circle
from ombro.serve.app import HttpError, Serve, _handler, _need

SCAN_SECONDS = 30  # how often serve looks in the circle's folders by itself


def _circle(fn):
    """A CircleError is something the user can put right (400), with its words as they are."""

    def run(*args):
        try:
            return fn(*args)
        except circle.CircleError as e:
            raise HttpError(400, str(e)) from None

    return run


def _names(data: dict[str, Any]) -> list[str]:
    to = data.get("to")
    if isinstance(to, str):
        to = [t for t in to.split(",")]
    if not isinstance(to, list) or not all(isinstance(t, str) for t in to):
        raise HttpError(400, "`to` must be a list of names")
    return [t.strip() for t in to if t.strip()]


def scan_and_tell(s: Serve) -> None:
    """Look in the folders; tell every window if anything arrived or changed."""
    try:
        got = circle.scan(s.home)
    except Exception:  # noqa: BLE001 - a folder being synced; the next look tries again
        return
    if got.changed:
        changed(s)


def changed(s: Serve) -> None:
    try:
        new = circle.status(s.home)["new"]
    except Exception:  # noqa: BLE001
        new = 0
    s.relay.publish({"type": "circle_changed", "new": new})


def circle_routes(s: Serve) -> list[Route]:
    home = s.home

    def after() -> None:
        changed(s)

    @_circle
    def view(r: Request) -> Any:
        circle.scan(home)
        return circle.status(home)

    @_circle
    def updates(r: Request) -> Any:
        circle.scan(home)
        return circle.updates(home)

    @_circle
    def viewed(r: Request) -> Any:
        circle.mark_viewed(home)
        return {"ok": True}

    @_circle
    def add_folder(r: Request, data: dict[str, Any]) -> Any:
        from ombro import folders
        from ombro.settings import set_preference

        path = _need(data, "path")
        if str(data.get("your_name") or "").strip():
            set_preference(home, "name", " ".join(str(data["your_name"]).split()))
        name = str(data.get("name") or "").strip() or folders.suggest_name(path, set(circle.load(home).folders))
        f = circle.add_folder(home, path, name)
        return {"name": f.name, "path": f.path, "me": f.me}

    @_circle
    def leave(r: Request) -> Any:
        f = circle.leave(home, r.path_params["name"])
        return {"name": f.name}

    @_circle
    def member_state(r: Request, data: dict[str, Any]) -> Any:
        state = _need(data, "state")
        if state not in ("accept", "ignore", "mute", "unmute"):
            raise HttpError(400, "state is accept, ignore, mute or unmute")
        m = circle.set_state(home, r.path_params["name"], r.path_params["member"], state)
        return {"name": m.name, "state": m.state}

    @_circle
    def about(r: Request, data: dict[str, Any]) -> Any:
        p = circle.set_about(home, r.path_params["member"], str(data.get("about") or ""))
        return {"id": p.id, "about": p.about}

    @_circle
    def route(r: Request, data: dict[str, Any]) -> Any:
        rt = circle.route(home, _names(data))
        return {"folders": rt.folders, "to": [p.name for p in rt.to], "also": rt.also()}

    @_circle
    def send(r: Request, data: dict[str, Any]) -> Any:
        sent = circle.send(home, _names(data), _need(data, "text"), source="the Your circle page")
        return {"id": sent.id, "written": sent.written, "failed": sent.failed}

    @_circle
    def forget(r: Request) -> Any:
        return circle.forget(home, r.path_params["id"])

    return [
        Route("/circle", _handler(view), methods=["GET"]),
        Route("/circle/updates", _handler(updates), methods=["GET"]),
        Route("/circle/viewed", _handler(viewed, after=after), methods=["POST"]),
        Route("/circle/folders", _handler(add_folder, status=201, with_body=True, after=after), methods=["POST"]),
        Route("/circle/folders/{name}", _handler(leave, after=after), methods=["DELETE"]),
        Route(
            "/circle/folders/{name}/members/{member}",
            _handler(member_state, with_body=True, after=after),
            methods=["PUT"],
        ),
        Route("/circle/people/{member}", _handler(about, with_body=True), methods=["PUT"]),
        Route("/circle/route", _handler(route, with_body=True), methods=["POST"]),
        Route("/circle/send", _handler(send, with_body=True), methods=["POST"]),
        Route("/circle/updates/{id}", _handler(forget, after=after), methods=["DELETE"]),
    ]
