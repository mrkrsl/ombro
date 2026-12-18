"""The shapes of what views.py returns, as TypedDicts.

They change nothing at run time: views still return plain dicts. They say what
each dict holds, so a type checker can hold the views to it, and so the
desktop app's TypeScript types can be generated from them (gui/scripts/schema.py).
"""

from __future__ import annotations

from typing import Any, Literal, NotRequired

# Not typing's: pydantic (which reads these for the app's schema) refuses typing.TypedDict
# before Python 3.12, and Ombro supports 3.11.
from typing_extensions import TypedDict

# -- the crew ----------------------------------------------------------------------


class LeadView(TypedDict):
    name: str
    title: str
    model: str | None
    path: str
    problem: NotRequired[str]


class RoleRow(TypedDict):
    """A role in a crew. One that can't be loaded has its name, title and problem only."""

    name: str
    title: str
    kind: NotRequired[str]
    model: NotRequired[str]
    tools: NotRequired[list[str]]
    skills: NotRequired[list[str]]
    description: NotRequired[str]
    problem: NotRequired[str]


class CrewRow(TypedDict):
    name: str
    title: str
    description: str
    default: bool
    roles: list[RoleRow]


class RedTeamView(TypedDict):
    """The red team (ombro.redteam): a critic beside Ombro, in no crew. On by default."""

    enabled: bool
    title: str
    description: str
    model: str  # "default", or a model's name in models.md
    notes: str  # the user's notes, added to its built-in character
    character: str  # the built-in character, shown, not editable
    problem: NotRequired[str]


class Crews(TypedDict):
    lead: LeadView
    red_team: NotRequired[RedTeamView]  # an older server has none
    default_crew: str
    crews: list[CrewRow]


class RoleDetail(TypedDict):
    name: str
    crew: str  # empty for the Lead
    title: str
    kind: str
    model: str
    description: str
    tools: list[str]
    skills: list[str]
    all_skills: bool
    soul: str
    path: str


# -- jobs --------------------------------------------------------------------------


class JobRow(TypedDict):
    job_id: str
    name: str  # readable, from the job id
    crews: list[str]
    status: str | None
    active: bool
    brief: str
    source: str
    created_at: str | None
    started_at: str | None
    finished_at: str | None
    limit_hit: str | None
    total_tokens: int
    waiting: int
    seen_at: str | None
    has_report: bool  # its handover (report.md) has been written
    path: str
    chat: str | None  # the id of the chat that started it
    cleared_at: str | None  # cleared from the app's Hub (hidden, not deleted)
    nothing_new: NotRequired[bool]  # a scheduled run that found nothing new, so nobody was told


class JobStatus(JobRow):
    pid: int | None
    allowance: str
    usage: dict[str, Any]
    interview_usage: dict[str, Any]
    limits: dict[str, Any]
    outbox: dict[str, int]
    outward: dict[str, Any]
    folders: list[Any]
    tool_names: list[str]


class Deliverable(TypedDict):
    name: str
    role: str
    path: str
    url: str  # file://
    exists: bool
    kind: str  # deliverable, created, changed, other
    text: NotRequired[str]  # a Markdown file's contents, to read in the app (up to MARKDOWN_SHOWN bytes)


class Brief(JobRow):
    spec: str  # the brief the job ran from, as Markdown


class Report(JobRow):
    report_path: str
    report: str | None
    deliverables: list[Deliverable]
    workspace: str


# -- chats -------------------------------------------------------------------------


class ChatRow(TypedDict):
    name: str  # the file's name, without .md
    title: str
    path: str
    updated_at: str
    when: str
    id: str | None
    jobs: list[str]
    via: NotRequired[str]  # the chat app it was started from (telegram), or ""; an older server has none
    pinned: bool  # kept at the top of the list


class ChatTurn(TypedDict):
    who: str  # you or lead
    text: str


class ChatDetail(ChatRow):
    turns: list[ChatTurn]


# -- approvals ---------------------------------------------------------------------

ApprovalRow = TypedDict(
    "ApprovalRow",
    {
        "ref": str,
        "crews": list[str],
        "long_ref": str,
        "job_id": str,
        "job_name": str,
        "status": str,
        "tool": str,
        "summary": str,
        "role": str,
        "reason": str,
        "class": str,
        "edited": bool,
        "arguments": Any,
    },
)


class ApprovalDetail(ApprovalRow):
    skill: dict[str, Any] | None


# -- settings ----------------------------------------------------------------------


class KeyRow(TypedDict):
    name: str
    set: bool
    source: str | None  # keys.env or environment
    used_by: list[str]


class SignIn(TypedDict):
    server: str
    status: str


class KeyList(TypedDict):
    keys: list[KeyRow]
    sign_ins: list[SignIn]
    file: str


class LastJob(TypedDict):
    job_id: str
    due: str | None
    status: str | None
    waiting: int


class ScheduleRow(TypedDict):
    name: str
    enabled: bool
    cron: str
    spec: str
    crews: list[str]
    when: str  # in words where simple: "Runs weekdays at 6am", "Runs once, at 2pm on Sat 5 Dec"
    until: str | None  # the last day it runs (2026-12-12), local time; None runs on
    ended: bool  # has an end date and no slot left before it
    catch_up: bool  # if the machine was asleep or off when due, the latest missed run starts once it is back
    only_new: NotRequired[bool]  # you're told only when a run finds something new; an older server has none
    spec_title: str
    next: str | None
    last_job: LastJob | None
    problem: str | None
    path: str


class SchedulerState(TypedDict):
    """Whether scheduled jobs can run: the scheduler service (scheduler.check)."""

    ok: bool
    message: str  # why not, for the Scheduled page; empty when ok
    can_install: bool  # Install now would put it right


class SpecRow(TypedDict):
    name: str
    path: str
    modified: str
    crews: list[str]
    title: str


class FolderRow(TypedDict):
    name: str
    path: str
    access: str  # read or write
    backup: str | None
    problem: str | None


class FolderList(TypedDict):
    folders: list[FolderRow]
    declined: list[str]
    file: str


class Preferences(TypedDict):
    name: str
    theme: str
    default_crew: str
    default_crew_title: str
    editor: str
    outward: str
    instructions_set: bool
    instructions: str  # the profile, as the Lead is given it
    background_feed: bool
    notifications: bool
    open_handover: bool  # the app opens its side panel on a job's handover when it is delivered
    proactivity: NotRequired[str]  # off, normal or keen (Settings › Watching); an older server has none
    quiet_hours: NotRequired[str]  # "22:00-07:30", or "" for none
    digest_at: NotRequired[str]  # the morning digest's time, or "" for none
    thinking: str  # off, low, medium, high or xhigh: what models use unless models.md gives their own
    thinking_set: bool  # false while it is the built-in default
    files: dict[str, str]


class ProjectRow(TypedDict):
    id: str  # kept across renames
    name: str
    about: str  # a sentence or two
    paused: bool  # the Lead is only given its name


class ProjectList(TypedDict):
    """Settings › You › What's on your plate: the projects the user has on, in order."""

    projects: list[ProjectRow]
    file: str


class MemoryLine(TypedDict):
    key: str  # sent back unchanged, so the server knows which line it was
    source: Literal["you", "jobs"]  # yours (a remember, or one you edited) or learnt from a job
    text: str
    date: str  # the day you added it (yours only), YYYY-MM-DD, or ""


class CrewMemory(TypedDict):
    crew: str
    title: str
    lines: list[MemoryLine]
    size: int  # notes.md in characters
    cap: int  # memory_notes_max_chars


class MemoryView(TypedDict):
    """Settings › Memory: each crew's notes, line by line."""

    crews: list[CrewMemory]


class InstalledBrowser(TypedDict):
    name: str  # "Google Chrome"
    path: str


class SignedInSite(TypedDict):
    """A site signed in to in Ombro's own browser: when it was added and last used by a job."""

    site: str
    added: str
    used: str
    browser: str  # the browser it was signed in to: another one needs signing in again


class BrowserView(TypedDict):
    """Settings › Setup › Browser: the choice, and what each would be."""

    choice: str  # "auto", "off", or the path of one installed browser
    using: str | None  # what jobs and chat use now ("Google Chrome", "the browser container"), or None
    installed: list[InstalledBrowser]  # on the machine Ombro runs on
    endpoint: str | None  # a browser elsewhere (the Docker container), if one is set
    problem: str | None  # why there is none now, in words
    web_mode: str  # cautious, permissive or unrestricted (ombro.settings.WEB_MODES)
    allowed_sites: list[str]  # where Ombro types and fills in forms freely, in Permissive
    signed_in_sites: list[SignedInSite]  # signed in to in Ombro's own browser profile


class SearchSettings(TypedDict):
    """web.search's own settings: the browser's search engine (a name, or another engine's address),
    the addresses of a SearXNG and of another search API, how that API is sent its key, and which
    providers have their key set (by provider name; "kagi" for Kagi's session link)."""

    engine: str
    searxng: str | None
    custom: str | None
    send_key: str
    keys: dict[str, bool]


class NativeTool(TypedDict):
    tool: str
    provider: str | None
    max_calls: int | None  # as set in tools.md
    calls: int | None  # the calls a job may make, set or not
    search: SearchSettings | None  # web.search only


class ServerRow(TypedDict):
    server: str
    command: str | None
    args: list[str]
    url: str | None
    secrets: list[str]  # the names of its secret headers or environment values; never a value
    sign_in: str | None  # a remote server's sign-in, in words; None for a local one
    signing_in: bool  # a sign-in started from the app is waiting for the browser
    problem: str | None  # why the last sign-in from the app failed


class ApiRow(TypedDict):
    """A web API: its address and what it may do. Its key by name only, and whether it is set."""

    name: str
    url: str
    about: str
    how_to: str
    access: str  # read-only, internal or external: what its changes are
    get_looks_up: bool  # whether its GET requests only look things up; a no gives them its class
    send_key: str  # bearer, header:<Name> or query:<param>
    key: str | None
    key_set: bool
    calls: int | None  # set only for an API that charges per call


class ComposioToolkit(TypedDict):
    """A service connected in the user's Composio account, such as Google Docs."""

    slug: str
    title: str  # Composio's name for it
    active: bool  # its connection works, so crews are offered its tools
    status: str  # the connection's state in Composio, in lower case: active, expired, failed…
    tools: int | None  # how many tools it has, if Composio said


class ComposioAccount(TypedDict):
    """The user's Composio account, once connected: its key by name only, and its toolkits."""

    key: str
    key_set: bool
    access: str  # internal or external: what its tools that change things count as
    problem: str | None  # why its toolkits couldn't be listed, in plain words
    toolkits: list[ComposioToolkit]
    dashboard: str  # where the user connects more services


class ToolList(TypedDict):
    native: list[NativeTool]
    servers: list[ServerRow]
    apis: list[ApiRow]
    composio: ComposioAccount | None
    sandbox: str | None  # why code.run can't work here, or None
    folders: list[str]
    browser: str | None  # the browser jobs use ("Google Chrome", or an address), or None when none is found


class ModelEntry(TypedDict):
    name: str
    model: str
    default: bool
    used_by: list[str]
    missing: bool  # its provider no longer listed it when last asked


class Connection(TypedDict):
    api: str
    label: str  # the provider's name for people: DeepSeek, Local, or its host
    endpoint: str | None
    key: str | None  # the key's name, never its value
    models: list[ModelEntry]


class ProviderPreset(TypedDict):
    label: str
    endpoint: str
    key: str  # the key's name in keys.env; "" when the provider needs none
    model: str | None  # suggested when the provider doesn't list its models


class ChatGPTPlan(TypedDict):
    """Signing in with ChatGPT, so model calls use the person's ChatGPT plan (no key)."""

    state: str  # "signed in", "plan not allowed", "not signed in"
    email: str | None
    signing_in: bool  # waiting for the browser
    problem: str | None  # why the last sign-in didn't finish
    welcome: str | None  # the first-time "You're using your ChatGPT plan", until it's been shown
    usage_url: str  # ChatGPT settings › Usage


class ModelList(TypedDict):
    connections: list[Connection]
    default: str | None
    presets: list[ProviderPreset]  # well-known providers, to fill the add form
    chatgpt: ChatGPTPlan


# -- the summary -------------------------------------------------------------------


class Counts(TypedDict):
    crews: int
    crews_ready: int
    active_jobs: int
    scheduled_jobs: int
    waiting: int
    unseen_jobs: int
    alerts: NotRequired[int]  # alerts in the Hub not yet seen; an older server has none
    ideas: NotRequired[int]  # ideas, likewise


class UnseenJob(TypedDict):
    job_id: str
    status: str | None
    brief: str
    finished_at: str | None
    waiting: int


class Summary(TypedDict):
    name: str
    version: str
    model: str | None
    outward: str
    lead: LeadView
    crews: list[CrewRow]
    red_team: NotRequired[RedTeamView]  # an older server has none
    counts: Counts
    active_ids: list[str]  # the jobs running now
    unseen: list[UnseenJob]


class SinceLast(TypedDict):
    finished: int
    waiting: int
    jobs: list[UnseenJob]


# -- the Hub ---------------------------------------------------------------------


class HubRow(TypedDict):
    """One thing in the Hub. `ref` says where it lives: a:<approval>, j:<job id> or i:<item>."""

    ref: str
    kind: str  # needs-you | done | heads-up | idea
    title: str
    body: str
    when: str  # ISO time it was raised, staged or finished
    urgency: str  # now | today | whenever
    status: str  # new | seen, or for a finished job its end (completed jobs show as new)
    source: str  # job:<id>, schedule:<name>, watch:<name>, initiative
    job_id: str  # the job it is about, if any
    approval: str  # for needs-you: the approval's long ref
    action: NotRequired[str]  # what the app offers besides Done: sign_in (with site), page (with page)
    site: NotRequired[str]
    page: NotRequired[str]  # the page a tip opens: settings/folders
    button: NotRequired[str]  # what a tip's button says


class HubItem(TypedDict):
    """One line of the app's Hub: a job, an approval, an alert or an idea. `ref` as in HubRow."""

    ref: str
    type: Literal["job", "approval", "alert", "idea"]
    state: Literal["running", "new", "completed"]
    starred: bool
    removable: bool  # it can be taken off the list; not a running job, nor an approval still to decide
    title: str
    preview: str  # its first words: a handover's summary, what an approval would send, an alert's text
    body: str  # an alert's whole text; empty for the others, which are opened for theirs
    when: str  # ISO time it started (running), finished, was asked for or was raised
    status: str
    source: str
    job_id: str
    approval: str  # an approval's long ref
    tool: str  # an approval's tool, to say what it does in words
    action: NotRequired[str]  # what an alert offers: sign_in (with site); an idea: brief, schedule, watch, calendar;
    # a tip: settings (a chat about changing one) or page (with page)
    site: NotRequired[str]
    page: NotRequired[str]  # the page a tip opens: settings/folders
    button: NotRequired[str]  # what a tip's button says


class HubPage(TypedDict):
    items: list[HubItem]  # newest first


class HubCounts(TypedDict):
    needs_you: int
    done: int
    heads_up: int
    idea: int
    total: int
    new: int  # not yet seen: approvals, unread jobs, new alerts and ideas


class UpcomingRow(TypedDict):
    key: str
    day: str  # YYYY-MM-DD
    time: str | None  # HH:MM
    text: str
    source: str  # "from chat, 14 Dec"


class WatchRow(TypedDict):
    """A watch: what it looks at, how often, its rule in the person's words, and how it's doing."""

    name: str
    title: str
    source: str  # calendar
    every: str  # "15m"
    calendars: list[str]
    folder: NotRequired[str]  # a folder watch's shared folder
    sites: NotRequired[list[str]]  # a web watch's pages
    rules_note: NotRequired[str]
    rule: str
    enabled: bool
    catch_up: bool
    problem: str | None
    looked: str | None  # when it last looked (ISO)


class WatchList(TypedDict):
    watches: list[WatchRow]
    calendars: list[dict[str, str]]  # ICS links: {"name", "title", "host"} (the rest of a link is secret)
    tokens_today: int  # what watches have used judging today
    allowance: int  # what they may use a day, by Proactivity
    upcoming: list[UpcomingRow]  # lead/upcoming.md, what hasn't passed
    not_interested: list[str]  # what Ombro shouldn't suggest ("2026-12-14: Alert: …"), newest last
    composio: bool  # Composio is connected, so its Google Calendar can be watched
    folders: list[dict[str, str]]  # the shared folders ({"name", "path"}), for a notes-folder watch


class HubView(TypedDict):
    items: list[HubRow]
    counts: HubCounts


# -- Your circle -------------------------------------------------------------------


class CircleMe(TypedDict, total=False):
    name: str
    key: str
    fingerprint: str
    id: str


class CircleMember(TypedDict):
    id: str
    name: str
    state: str  # waiting, accepted, ignored or muted
    key_changed: bool  # a later hello.md has another key: not trusted until accepted again
    fingerprint: str


class CircleFolder(TypedDict):
    name: str
    path: str
    reachable: bool
    members: list[CircleMember]
    refused: dict[str, int]  # why: how many files


class CirclePerson(TypedDict):
    id: str
    name: str
    folders: list[str]
    state: str
    about: str
    fingerprint: str
    new: int


class CircleView(TypedDict):
    me: CircleMe
    folders: list[CircleFolder]
    people: list[CirclePerson]
    new: int  # updates arrived since you last looked


class CircleUpdate(TypedDict):
    id: str
    sent: str
    text: str
    source: str | None
    muted: bool
    name: str
    # `from` (the sender's member id) is also sent; it is a Python keyword, so it is not typed here.


class CircleRoute(TypedDict):
    folders: list[str]
    to: list[str]
    also: str  # "Marketing also reaches Carl, who sees this too.", or ""


class CircleSent(TypedDict):
    id: str
    written: list[str]
    failed: dict[str, str]
