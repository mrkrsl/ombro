"""Your circle over `ombro serve`: the page's view, folders, people, sending and forgetting, and the
circle_changed message. A real serve on loopback; Bob is a second home sharing an invented folder."""

from __future__ import annotations

from ombro import circle
from ombro.settings import set_preference
from test_circle import folder, make_home
from test_serve_sessions import loopback, serve  # noqa: F401 - fixtures
from test_chat_circle import box  # noqa: F401 - fixture


def req(serve, method, path, body=None, status=200):
    r = serve.http.request(method, path, json=body)
    assert r.status_code == status, r.text
    return r.json()


def test_the_circle_page_from_empty_to_an_update_and_back(serve, home, box, tmp_path):
    view = serve.get("/circle")
    assert view["folders"] == [] and view["new"] == 0
    pair = folder(box, "Mark and Bob")
    bad = req(serve, "POST", "/circle/folders", {"path": str(pair), "name": "bob"}, status=400)
    assert "needs your name" in bad["error"]
    added = req(serve, "POST", "/circle/folders", {"path": str(pair), "name": "bob", "your_name": "Mark Russell"}, 201)
    assert added["me"].startswith("mark-")

    bob = make_home(tmp_path, "Bob Smith")
    circle.add_folder(bob, pair, "mark")
    view = serve.get("/circle")
    (member,) = view["folders"][0]["members"]
    assert member["state"] == "waiting" and member["name"] == "Bob Smith"
    req(serve, "PUT", f"/circle/folders/bob/members/{member['id']}", {"state": "accept"})
    req(serve, "PUT", f"/circle/people/{member['id']}", {"about": "Finance and investors"})
    circle.set_state(bob, "mark", "mark", "accept")

    rt = req(serve, "POST", "/circle/route", {"to": ["Bob"]})
    assert rt == {"folders": ["bob"], "to": ["Bob Smith"], "also": ""}
    sent = req(serve, "POST", "/circle/send", {"to": ["bob"], "text": "The deck is final."})
    assert sent["written"] == ["bob"]
    circle.scan(bob)
    assert circle.updates(bob)[0]["source"] == "the Your circle page"

    circle.send(bob, ["mark"], "Thanks, got it.")
    (u,) = serve.get("/circle/updates")
    assert u["name"] == "Bob Smith" and u["text"] == "Thanks, got it." and u["from"] == member["id"]
    assert serve.get("/circle")["people"][0]["new"] == 1
    req(serve, "POST", "/circle/viewed")
    assert serve.get("/circle")["new"] == 0
    req(serve, "DELETE", f"/circle/updates/{u['id']}")
    assert serve.get("/circle/updates") == []
    req(serve, "DELETE", "/circle/folders/bob")
    assert serve.get("/circle")["folders"] == []


def test_serve_looks_in_the_folders_by_itself_and_tells_every_window(serve, home, box, tmp_path, monkeypatch):
    from ombro.serve import circle_routes

    monkeypatch.setattr(circle_routes, "SCAN_SECONDS", 0)
    set_preference(home, "name", "Mark Russell")
    pair = folder(box, "Pair")
    circle.add_folder(home, pair, "bob")
    ws = serve.socket()
    try:
        bob = make_home(tmp_path, "Bob Smith")
        circle.add_folder(bob, pair, "mark")
        got = ws.until(lambda m: m.get("type") == "circle_changed")
        assert got == {"type": "circle_changed", "new": 0}
    finally:
        ws.close()
