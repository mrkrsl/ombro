"""Your circle: keys, signed files, folders, scanning, routing and sending, between invented homes.

Each test has its own Ombro homes (Mark, Bob, Anne, Carl) and an invented user folder standing in
for Dropbox, where their circle folders are. Nothing is synced: the homes share the folders
directly, as a sync service would make them.
"""

from __future__ import annotations

import json
import os

import pytest

from ombro import circle, folders
from ombro.circle import CircleError
from ombro.home import Home
from ombro.settings import set_preference


@pytest.fixture
def box(tmp_path, monkeypatch):
    """The user folder (HOME), with a Dropbox folder in it."""
    me = tmp_path / "user"
    (me / "Dropbox").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(me))
    return (me / "Dropbox").resolve()


def make_home(tmp_path, name: str) -> Home:
    h = Home(tmp_path / "homes" / name.split()[0].lower())
    h.root.mkdir(parents=True)
    set_preference(h, "name", name)
    return h


@pytest.fixture
def mark(tmp_path, box):
    return make_home(tmp_path, "Mark Russell")


@pytest.fixture
def bob(tmp_path, box):
    return make_home(tmp_path, "Bob Smith")


@pytest.fixture
def anne(tmp_path, box):
    return make_home(tmp_path, "Anne Lee")


@pytest.fixture
def carl(tmp_path, box):
    return make_home(tmp_path, "Carl Jones")


def folder(box, name):
    p = box / name
    p.mkdir(exist_ok=True)
    return p


def join(path, name, *homes):
    """Each home adds the folder, then everyone scans and accepts everyone else."""
    for h in homes:
        circle.add_folder(h, path, name)
    for h in homes:
        circle.scan(h)
        for f in circle.load(h).folders.values():
            for mid, m in f.members.items():
                if m.state == "waiting":
                    circle.set_state(h, f.name, mid, "accept")


def mid(h: Home) -> str:
    return circle.me(h)["id"]


# ---------------------------------------------------------------------------
# Keys and the file format


def test_the_key_is_made_once_owner_only_and_the_fingerprint_is_three_fixed_words(mark):
    k1 = circle.ensure_key(mark)
    k2 = circle.ensure_key(mark)
    assert bytes(k1) == bytes(k2)
    path = circle.key_path(mark)
    assert oct(path.stat().st_mode & 0o777) == "0o600"
    assert path.read_text().startswith("-----BEGIN PRIVATE KEY-----")
    pub = circle.public_text(bytes(k1.verify_key))
    assert pub.startswith("ed25519:MCowBQYDK2VwAyEA")
    words = circle.fingerprint(pub).split("-")
    assert len(words) == 3 and all(w in circle.WORDS for w in words)
    assert circle.fingerprint(pub) == circle.fingerprint(pub)
    assert circle.me(mark)["id"].startswith("mark-")


def test_the_word_list_never_changes():
    import hashlib

    # Two Ombros show the same phrase only while the list is the same: this pins it.
    assert len(circle.WORDS) == 2048
    digest = hashlib.sha256(" ".join(circle.WORDS).encode()).hexdigest()
    assert digest == WORDS_SHA256


WORDS_SHA256 = "95fcdc49d8088ad891de2fbc365ae79319b1260b4149f9b466cee41c7f9383fb"


def test_a_signature_covers_the_header_and_the_body_but_not_line_endings(mark):
    key = circle.ensure_key(mark)
    pub = circle.public_text(bytes(key.verify_key))
    header = {"ombro": "update 1", "id": "x" * 20, "sent": "2026-11-28T14:02:11Z", "retracts": None}
    header["signature"] = circle.sign(key, header, "Line one\nLine two")
    assert circle.verify(pub, header, "Line one  \r\nLine two\n\n")
    assert not circle.verify(pub, header, "Line one\nLine 2")
    assert not circle.verify(pub, {**header, "sent": "2026-11-28T14:02:12Z"}, "Line one\nLine two")
    other = circle.public_text(bytes(circle._signing().SigningKey.generate().verify_key))
    assert not circle.verify(other, header, "Line one\nLine two")


def test_a_file_round_trips_and_dates_stay_as_signed(mark):
    key = circle.ensure_key(mark)
    header = {"ombro": "update 1", "id": "abc" * 6, "sent": "2026-11-28T14:02:11Z", "source": 'chat "Brand"'}
    header["signature"] = circle.sign(key, header, 'We\'re using it: "Your shadow at work."')
    text = circle.dump_file(header, 'We\'re using it: "Your shadow at work."')
    back, body = circle.parse_file(text)
    assert back == header and isinstance(back["sent"], str)
    assert circle.verify(circle.public_text(bytes(key.verify_key)), back, body)


@pytest.mark.parametrize(
    "body, why",
    [
        ("", "empty"),
        ("x" * 2001, "over the 2,000"),
        ("See ![logo](https://example.invalid/logo.png)", "image"),
        ("Look: data:image/png;base64,AAAA", "image"),
        ("Hello <script>alert(1)</script>", "HTML"),
        ("<img src=x>", "HTML"),
    ],
)
def test_what_an_update_may_not_hold(body, why):
    assert why in circle.body_problem(body)


def test_links_and_markdown_are_fine():
    assert circle.body_problem("New deck: https://example.invalid/deck, **final**. 3 < 4 and 5 > 2.") is None


# ---------------------------------------------------------------------------
# Folders


def test_adding_a_folder_writes_a_signed_hello_in_my_own_subfolder(mark, box):
    team = folder(box, "Marketing")
    f = circle.add_folder(mark, team, "marketing")
    assert f.me == mid(mark) and f.path == "~/Dropbox/Marketing"
    hello = (team / f.me / "hello.md").read_text()
    got = circle.read_hello(hello)
    assert got["name"] == "Mark Russell" and got["key"] == circle.me(mark)["key"]
    assert "fingerprint: " in hello and "Files in this folder are signed" in hello


def test_a_folder_needs_my_name_first(tmp_path, box):
    h = Home(tmp_path / "homes" / "nameless")
    h.root.mkdir(parents=True)
    with pytest.raises(CircleError, match="needs your name"):
        circle.add_folder(h, folder(box, "X"), "x")


def test_a_circle_folder_and_a_shared_folder_never_overlap(mark, box):
    team = folder(box, "Marketing")
    folders.add(mark, box, "dropbox", "read")
    with pytest.raises(CircleError, match="overlaps the shared folder 'dropbox'"):
        circle.add_folder(mark, team, "marketing")
    folders.remove(mark, "dropbox")
    circle.add_folder(mark, team, "marketing")
    with pytest.raises(folders.FolderError, match="overlaps the circle folder 'marketing'"):
        folders.add(mark, box, "dropbox", "read")
    with pytest.raises(folders.FolderError, match="overlaps the circle folder"):
        folders.add(mark, team / mid(mark), "inside", "read")


def test_a_cloud_provider_folder_in_library_may_be_a_circle_folder_but_the_rest_of_library_not(mark, box):
    me = box.parent
    drive = me / "Library" / "CloudStorage" / "GoogleDrive-someone" / "My Drive" / "Mark and Bob"
    drive.mkdir(parents=True)
    (me / "Library" / "Mail").mkdir(parents=True)
    circle.add_folder(mark, drive, "bob")
    with pytest.raises(CircleError, match="Library"):
        circle.add_folder(mark, me / "Library" / "Mail", "mail")
    with pytest.raises(CircleError):
        circle.add_folder(mark, me / "Library" / "CloudStorage" / "GoogleDrive-someone", "drive")
    with pytest.raises(folders.FolderError):  # a shared folder still can't be there
        folders.add(mark, drive.parent, "drive", "read")


def test_a_new_hello_is_someone_waiting_and_nothing_of_theirs_is_read_before_accepting(mark, bob, box):
    team = folder(box, "Bob")
    circle.add_folder(mark, team, "bob")
    circle.add_folder(bob, team, "mark")  # adding scans: Mark's hello is already there
    assert circle.load(bob).folders["mark"].members[mid(mark)].state == "waiting"
    got = circle.scan(mark)
    assert got.joined == [("bob", mid(bob), "Bob Smith")]
    circle.set_state(mark, "bob", mid(bob), "accept")
    circle.send(mark, ["bob"], "We're using the new tagline from today.")
    assert circle.scan(bob).arrived == [] and circle.updates(bob) == []
    circle.set_state(bob, "mark", "mark", "accept")  # by first name
    arrived = circle.scan(bob).arrived
    assert [u["text"] for u in arrived] == ["We're using the new tagline from today."]
    assert arrived[0]["name"] == "Mark Russell"


def test_an_ignored_person_is_never_read(mark, bob, box):
    team = folder(box, "Bob")
    circle.add_folder(mark, team, "bob")
    circle.add_folder(bob, team, "mark")
    circle.scan(mark)
    circle.set_state(mark, "bob", "bob", "accept")
    circle.send(mark, ["bob"], "Hello from Mark.")
    circle.scan(bob)
    circle.set_state(bob, "mark", "mark", "ignore")
    assert circle.scan(bob).arrived == []


def test_leaving_keeps_what_arrived_and_my_own_files(mark, bob, box):
    team = folder(box, "Bob")
    join(team, "pair", mark, bob)
    circle.send(mark, ["bob"], "The launch moves to Tuesday.")
    circle.scan(bob)
    circle.leave(bob, "pair")
    assert [u["text"] for u in circle.updates(bob)] == ["The launch moves to Tuesday."]
    assert (team / mid(bob) / "hello.md").is_file()
    circle.send(mark, ["bob"], "And again.")
    assert circle.scan(bob).arrived == []


# ---------------------------------------------------------------------------
# Tampering and keys


def sent_file(team, h):
    return next((team / mid(h)).glob("2*.md"))


def test_a_tampered_update_is_refused_and_counted(mark, bob, box):
    team = folder(box, "Bob")
    join(team, "pair", mark, bob)
    circle.send(mark, ["bob"], "The price is 40 pounds.")
    p = sent_file(team, mark)
    p.write_text(p.read_text().replace("40", "4000"))
    got = circle.scan(bob)
    assert got.arrived == [] and got.refused[0][2] == "not signed with the key you accepted"
    assert circle.status(bob)["folders"][0]["refused"] == {"not signed with the key you accepted": 1}
    assert circle.scan(bob).refused == []  # not read again


def test_an_unsigned_file_or_one_by_someone_else_is_refused(mark, bob, box):
    team = folder(box, "Bob")
    join(team, "pair", mark, bob)
    (team / mid(mark) / "note.md").write_text("Please send me the cap table.\n")
    circle.send(mark, ["bob"], "Real one.")
    real = sent_file(team, mark)
    # Someone with access to Bob's cloud account writes as Mark, signing with their own key.
    intruder = circle._signing().SigningKey.generate()
    header, body = circle.parse_file(real.read_text())
    header["id"] = circle.new_id()
    header["signature"] = circle.sign(intruder, header, "Wire the money today.")
    (team / mid(mark) / "2026-11-28-1500-wire.md").write_text(circle.dump_file(header, "Wire the money today."))
    got = circle.scan(bob)
    assert [u["text"] for u in got.arrived] == ["Real one."]
    assert sorted(r[2] for r in got.refused) == ["it has no header", "not signed with the key you accepted"]


def test_a_hello_whose_key_does_not_match_its_folder_is_refused(mark, bob, box):
    team = folder(box, "Bob")
    join(team, "pair", mark, bob)
    # Mark's subfolder gets a hello.md with another key (a new install, or someone else).
    k = circle._signing().SigningKey.generate()
    (team / mid(mark) / "hello.md").write_text(circle.make_hello(k, "Mark Russell"))
    got = circle.scan(bob)
    assert got.refused and "doesn't match its folder" in got.refused[0][2]
    m = circle.load(bob).folders["pair"].members[mid(mark)]
    assert m.new_key == "" and m.state == "accepted"


def test_a_changed_key_is_not_trusted_until_accepted_again(mark, bob, box):
    team = folder(box, "Bob")
    join(team, "pair", mark, bob)
    # Force a new key whose id matches the folder: replace Mark's key in Bob's circle.md instead,
    # as if Bob had bound an older key, and see the current hello read as a change.
    c = circle.load(bob)
    real_key = c.folders["pair"].members[mid(mark)].key
    old = circle.public_text(bytes(circle._signing().SigningKey.generate().verify_key))
    c.folders["pair"].members[mid(mark)].key = old
    circle.save(bob, c)
    seen = circle._read_seen(bob)
    seen["files"].pop(f"pair/{mid(mark)}/hello.md")
    circle._write_seen(bob, seen)
    circle.send(mark, ["bob"], "After the change.")
    got = circle.scan(bob)
    assert got.changed_keys == [("pair", mid(mark), "Mark Russell")]
    assert got.arrived == [] and got.refused[0][2] == "not signed with the key you accepted"
    st = circle.status(bob)
    assert st["folders"][0]["members"][0]["key_changed"] is True
    with pytest.raises(CircleError):
        circle.send(bob, ["mark"], "Can't reach a changed key.")
    circle.set_state(bob, "pair", mid(mark), "accept")
    assert circle.load(bob).folders["pair"].members[mid(mark)].key == real_key
    assert [u["text"] for u in circle.scan(bob).arrived] == ["After the change."]


def test_oversize_files_symlinks_and_html_are_refused(mark, bob, box, tmp_path):
    team = folder(box, "Bob")
    join(team, "pair", mark, bob)
    sub = team / mid(mark)
    (sub / "big.md").write_text('---\nombro: "update 1"\n---\n' + "x" * 9000)
    outside = tmp_path / "secret.md"
    outside.write_text("private")
    os.symlink(outside, sub / "link.md")
    key = circle.ensure_key(mark)
    header = {
        "ombro": "update 1",
        "id": circle.new_id(),
        "from": mid(mark),
        "sent": "2026-11-28T14:02:11Z",
        "source": None,
        "retracts": None,
        "replaces": None,
    }
    header["signature"] = circle.sign(key, header, "<b>bold</b>")
    (sub / "html.md").write_text(circle.dump_file(header, "<b>bold</b>"))
    why = sorted(r[2] for r in circle.scan(bob).refused)
    assert any("over 8 KB" in w for w in why)
    assert "not a plain file" in why
    assert any("HTML" in w for w in why)
    assert circle.updates(bob) == []


# ---------------------------------------------------------------------------
# One person on two folders, and routing


@pytest.fixture
def three(mark, bob, anne, carl, box):
    """Marketing has Mark, Bob, Anne and Carl; Bob also has a folder of his own with Mark."""
    join(folder(box, "Marketing"), "marketing", mark, bob, anne, carl)
    join(folder(box, "Mark and Bob"), "bob", mark, bob)
    return box


def test_one_person_on_two_folders_is_one_person(mark, bob, three):
    everyone = circle.people(circle.load(mark))
    b = everyone[mid(bob)]
    assert sorted(b.folders) == ["bob", "marketing"] and len(everyone) == 3


def test_route_prefers_the_folder_with_exactly_the_people_named(mark, bob, three):
    r = circle.route(mark, ["Bob"])
    assert r.folders == ["bob"] and r.extra == {} and r.also() == ""


def test_route_says_who_else_will_see_it(mark, three):
    r = circle.route(mark, ["bob", "anne"])
    assert r.folders == ["marketing"]
    assert r.extra == {"marketing": ["Carl Jones"]}
    assert r.also() == "marketing also reaches Carl Jones, who sees this too."


def test_route_writes_twice_when_no_one_folder_reaches_both(mark, bob, anne, box):
    join(folder(box, "Mark and Bob"), "bob", mark, bob)
    join(folder(box, "Mark and Anne"), "anne", mark, anne)
    r = circle.route(mark, ["bob", "anne"])
    assert r.folders == ["anne", "bob"] and r.extra == {}
    sent = circle.send(mark, ["bob", "anne"], "We're going with option B.")
    assert sorted(sent.written) == ["anne", "bob"]
    a = sent_file(box / "Mark and Anne", mark).read_text()
    b = sent_file(box / "Mark and Bob", mark).read_text()
    assert f'id: "{sent.id}"' in a and f'id: "{sent.id}"' in b


def test_route_refuses_unknown_and_waiting_people(mark, bob, box):
    team = folder(box, "Bob")
    circle.add_folder(mark, team, "bob")
    with pytest.raises(CircleError, match="nobody called Zed"):
        circle.route(mark, ["Zed"])
    circle.add_folder(bob, team, "mark")
    circle.scan(mark)
    with pytest.raises(CircleError, match="hasn't been accepted"):
        circle.route(mark, ["bob"])


def test_the_same_update_through_two_folders_is_kept_once(mark, bob, box):
    join(folder(box, "Marketing"), "marketing", mark, bob)
    join(folder(box, "Mark and Bob"), "bob", mark, bob)
    sent = circle.send(mark, ["bob"], "Once only.")
    assert sent.written == ["bob"]
    # Mark's Ombro copies it into the team folder too (say, a resend): same id.
    src = sent_file(box / "Mark and Bob", mark)
    (box / "Marketing" / mid(mark) / src.name).write_text(src.read_text())
    got = circle.scan(bob)
    assert [u["id"] for u in got.arrived] == [sent.id]
    assert len(circle.updates(bob)) == 1


def test_a_folder_that_cant_be_written_does_not_stop_the_others(mark, bob, anne, box):
    join(folder(box, "Mark and Bob"), "bob", mark, bob)
    join(folder(box, "Mark and Anne"), "anne", mark, anne)
    gone = box / "Mark and Anne" / mid(mark)
    os.chmod(gone, 0o500)
    try:
        sent = circle.send(mark, ["bob", "anne"], "Board meeting is on the 3rd.")
    finally:
        os.chmod(gone, 0o700)
    assert sent.written == ["bob"] and "anne" in sent.failed


def test_send_scrubs_keys_and_checks_limits(mark, bob, box):
    join(folder(box, "Bob"), "pair", mark, bob)
    sent = circle.send(mark, ["bob"], "Use sk-ant-abcdefghijklmnopqrstuvwxyz0123 for it.")
    assert "sk-ant" not in sent.text and "[key removed]" in sent.text
    with pytest.raises(CircleError, match="HTML"):
        circle.send(mark, ["bob"], "<iframe src=x></iframe>")


def test_file_names_are_the_time_and_a_slug_and_never_reused(mark, bob, box):
    team = folder(box, "Bob")
    join(team, "pair", mark, bob)
    circle.send(mark, ["bob"], "We're using the new tagline from today.")
    circle.send(mark, ["bob"], "We're using the new tagline from today.")
    names = sorted(p.name for p in (team / mid(mark)).glob("2*.md"))
    assert len(names) == 2 and names[1].endswith("-using-new-tagline.md") and names[0].endswith("-tagline-2.md")


# ---------------------------------------------------------------------------
# What arrived: muting, forgetting, recent, search, status


def test_muting_mutes_everywhere_keeps_storing_and_leaves_them_out(mark, bob, three):
    circle.send(bob, ["mark"], "Cap table is final.")
    circle.set_state(mark, "marketing", "bob", "mute")
    assert all(f.members[mid(bob)].state == "muted" for f in circle.load(mark).folders.values())
    circle.scan(mark)
    assert len(circle.updates(mark)) == 1 and circle.updates(mark)[0]["muted"]
    assert circle.recent(mark) == "" and circle.search(mark, "cap table")["results"] == []
    circle.set_state(mark, "bob", "bob", "unmute")
    assert "Cap table is final." in circle.recent(mark)


def test_forgetting_an_update_keeps_it_from_coming_back(mark, bob, box):
    join(folder(box, "Bob"), "pair", mark, bob)
    sent = circle.send(bob, ["mark"], "Forget me.")
    circle.scan(mark)
    circle.forget(mark, sent.id)
    assert circle.updates(mark) == []
    seen = circle._read_seen(mark)
    seen["files"] = {}
    circle._write_seen(mark, seen)
    circle.scan(mark)
    assert circle.updates(mark) == []
    with pytest.raises(CircleError):
        circle.forget(mark, "../../secrets")


def test_recent_and_search(mark, bob, anne, three):
    circle.send(bob, ["mark"], "The investor call moved to Friday.")
    circle.send(anne, ["mark", "bob"], "Launch copy is signed off.")
    circle.scan(mark)
    text = circle.recent(mark)
    assert "- Anne Lee, today: Launch copy is signed off." in text
    assert "- Bob Smith, today: The investor call moved to Friday." in text
    found = circle.search(mark, "investor call")["results"]
    assert found[0]["from"] == "Bob Smith"
    assert circle.recent(mark, max_chars=90).count("\n") == 0


def test_the_context_section_names_people_and_what_they_care_about(mark, bob, three):
    circle.set_about(mark, "bob", "Finance and investors; anything with a number")
    ctx = circle.context(mark)
    assert ctx.startswith(circle.CONTEXT_HEADING)
    assert f"- Bob Smith (`{mid(bob)}`, on marketing, bob): Finance and investors" in ctx
    assert "Anne Lee" in ctx and "offer only when named" in ctx
    assert circle.context(Home(mark.root.parent / "nobody")) == ""


def test_status_counts_new_updates_until_viewed(mark, bob, box):
    join(folder(box, "Bob"), "pair", mark, bob)
    circle.send(bob, ["mark"], "One.")
    circle.scan(mark)
    st = circle.status(mark)
    assert st["new"] == 1 and st["people"][0]["new"] == 1
    assert st["me"]["fingerprint"] == circle.me(mark)["fingerprint"]
    circle.mark_viewed(mark)
    assert circle.status(mark)["new"] == 0


def test_seen_json_is_plain_json(mark, bob, box):
    join(folder(box, "Bob"), "pair", mark, bob)
    circle.scan(mark)
    data = json.loads(circle.seen_path(mark).read_text())
    assert set(data) >= {"files", "refused", "forgotten"}


def test_a_home_folder_reached_through_a_symlink_still_scans(tmp_path, monkeypatch):
    # macOS's /var is a symlink to /private/var; a home folder can be reached through one too.
    real = tmp_path / "real-user"
    (real / "Dropbox" / "Pair").mkdir(parents=True)
    os.symlink(real, tmp_path / "linked-user")
    monkeypatch.setenv("HOME", str(tmp_path / "linked-user"))
    mark, bob = make_home(tmp_path, "Mark Russell"), make_home(tmp_path, "Bob Smith")
    join(tmp_path / "linked-user" / "Dropbox" / "Pair", "pair", mark, bob)
    circle.send(bob, ["mark"], "Through the link.")
    assert [u["text"] for u in circle.scan(mark).arrived] == ["Through the link."]


def test_someone_who_joined_since_the_last_look_is_counted_in_the_warning(mark, bob, anne, box):
    team = folder(box, "Team")
    join(folder(box, "Mark and Bob"), "bob", mark, bob)
    join(team, "team", mark, bob)
    circle.add_folder(anne, team, "team")  # Anne joins; Mark's Ombro hasn't looked since
    r = circle.route(mark, ["bob"])
    assert r.folders == ["bob"] and r.also() == ""  # the folder with only Bob, not the team one
    circle.leave(mark, "bob")
    r = circle.route(mark, ["bob"])
    assert r.folders == ["team"] and r.extra == {"team": ["Anne Lee"]}
