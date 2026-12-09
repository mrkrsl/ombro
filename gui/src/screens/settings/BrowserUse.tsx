// Settings › Browser use: how Ombro uses the web. Which browser it uses and Ombro's reach there (the
// web mode), the sites it's signed in to as you (Ombro's own browser profile), and the sites where
// it types and fills in forms freely in Permissive mode (allowed sites). The longer help for each
// sits behind an "i".

import { useEffect, useState } from "react";
import type { BrowserView } from "../../api/types";
import { useStore } from "../../store/store";
import { Field, Info, Item, Problem, Saved, useAction, useView } from "./common";
import { bringOver, bringOverBrowsers, chooseBrowser } from "../../platform";
import { inTauri } from "../../api/serve";

/** The web modes: value, name, and what it means, in a line. */
export const WEB_MODES: [string, string, string][] = [
  ["cautious", "Cautious", "Ombro reads and looks around and types a little. A form with your details or anything that commits you waits for your approval."],
  ["permissive", "Permissive", "Ombro does the work. On your allowed sites, it types at length and fills in forms. The final press to submit is yours."],
  ["unrestricted", "Unrestricted", "Ombro does whatever the job needs, posting and paying included, without asking. A page that tricks Ombro could act as you."],
];

/** "2026-12-06" → "6 Dec 2026". */
function day(d: string): string {
  const t = new Date(`${d}T12:00:00`);
  return Number.isNaN(t.getTime()) ? d : t.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

export function BrowserUse() {
  const { run, problem } = useAction();
  const browser = useView<BrowserView>("/browser");
  const remote = useStore((s) => s.remote);
  const [other, setOther] = useState<string | null>(null); // "Other…": the path being typed
  const [checking, setChecking] = useState(false);
  const [confirming, setConfirming] = useState(false); // Unrestricted, before it's confirmed
  const [address, setAddress] = useState(""); // a site to sign in to
  const [signing, setSigning] = useState<string | null>(null); // the site being signed in to, in the live view
  const [mine, setMine] = useState<string[]>([]); // browsers on this computer to bring sign-ins over from
  const [from, setFrom] = useState("");
  const [bringing, setBringing] = useState(false);
  const [opening, setOpening] = useState<string | null>(null); // a sign-in being opened: it takes a few seconds
  useEffect(() => {
    void bringOverBrowsers().then((list) => { setMine(list); setFrom((f) => f || list[0] || ""); });
  }, []);
  const [told, setTold] = useState("");
  const [sites, setSites] = useState<string | null>(null); // allowed sites being edited, one a line
  const [removing, setRemoving] = useState<string | null>(null); // a signed-in site, asked before it goes
  const [saved, setSaved] = useState<Record<string, number>>({});
  const mark = (k: string) => setSaved((s) => ({ ...s, [k]: Date.now() }));
  const b = browser.data;
  if (!b) return <Problem text={browser.problem} />;

  const put = async (body: Record<string, unknown>, what: string) => {
    const v = await run((api) => api.put<BrowserView>("/browser", body));
    if (v) { browser.set(v); mark(what); }
    return v;
  };
  const listed = ["auto", "off", ...b.installed.map((x) => x.path)];
  const chosenOther = !listed.includes(b.choice); // a path given with Other…
  const name = b.using ?? "your browser";
  const here = b.signed_in_sites.filter((s) => !s.browser || s.browser === b.using);
  const elsewhere = b.signed_in_sites.filter((s) => s.browser && s.browser !== b.using);

  type Kept = BrowserView & { signed_in: { site: string; signed_in: boolean } };
  const kept = (r: Kept | null | undefined, how: string) => {
    if (!r) return;
    browser.set(r);
    setAddress("");
    setTold(r.signed_in.signed_in
      ? `Signed in to ${r.signed_in.site}${how}. Jobs whose brief names it can use it.`
      : `No sign-in was kept for ${r.signed_in.site}: sign in before pressing Done.`);
  };
  // Signing in: on this computer a real window of the browser, where a password manager can work; on
  // a server, which has no screen, its hidden browser shown here in the live view. Done keeps the
  // sign-in; Cancel, or closing the view, keeps nothing.
  const finish = async (site: string, cancel: boolean) => {
    useStore.setState({ live: null });
    setSigning(null);
    const v = await run((api) => api.post<Kept>(`/browser/sign-in/${encodeURIComponent(site)}/done`, cancel ? { cancel: true } : {}));
    if (!cancel) kept(v, "");
    else if (v) browser.set(v);
  };
  const signIn = async (site: string) => {
    setTold("");
    setOpening(site);
    let r: { site: string; live?: string; window?: boolean } | null | undefined;
    try {
      r = await run((api) => api.post<{ site: string; live?: string; window?: boolean }>("/browser/sign-in", { url: site }));
    } finally {
      setOpening(null);
    }
    if (!r) return;
    setSigning(r.site);
    if (!r.live) return; // a real window: Done and Cancel are on this page
    useStore.setState({
      live: {
        key: r.live,
        text: `Sign in to ${r.site} here as usual, then press Done.`,
        done: () => void finish(r.site, false),
        cancel: () => void finish(r.site, true),
      },
    });
  };
  // Bringing over: the site's sign-in from the user's own browser on this computer, sent to Ombro.
  const bring = async (site: string) => {
    setTold("");
    setBringing(true);
    try {
      const got = await bringOver(site, from);
      if (!got.cookies.length) {
        setTold(`${from} has no sign-in for ${got.site}: sign in to it there first, or use Sign in….`);
        return;
      }
      const r = await run((api) => api.post<Kept>(`/browser/sites/${encodeURIComponent(got.site)}/sign-in`, { cookies: got.cookies }));
      kept(r, ` (brought over from ${from}${remote ? ", and sent to the server" : ""})`);
    } catch (e) {
      setTold(`Nothing was brought over: ${String((e as Error)?.message ?? e)}`);
    } finally {
      setBringing(false);
    }
  };

  return (
    <div className="web-page">
      <h1 className="page-title">How Ombro uses the web</h1>
      <p className="lede">
        Ombro uses the web for you, with a browser on {remote ? "the server" : "your machine"}, in its own profile
        that doesn't interfere with your regular browsing. Set up Ombro's browser use here and add sites that
        require you to sign in below.
      </p>
      <section className="settings-section">
        <h2>Browser</h2>
        <div className="field">
          <span className="form-row tight">
            <select
              aria-label="Browser"
              value={other !== null ? "other" : b.choice}
              onChange={async (e) => {
                if (e.target.value === "other") { setOther(chosenOther ? b.choice : ""); return; }
                if (await put({ choice: e.target.value }, "browser")) setOther(null);
              }}
            >
              <option value="auto">Automatic{b.choice === "auto" && b.using ? ` (${b.using})` : ""}</option>
              {b.installed.map((x) => (
                <option key={x.path} value={x.path}>
                  {x.name}
                  {x.name === "Google Chrome" ? " (Recommended)" : ""}
                </option>
              ))}
              {chosenOther && <option value={b.choice}>{b.using ?? b.choice}</option>}
              <option value="other">Other…</option>
              <option value="off">Don't use a browser</option>
            </select>
            <Info label="About the browser">
              <p>
                Ombro uses a separate instance of {name}, in a window of its own that you can watch, and a new, empty
                profile for each job, signed in only to the sites its brief names. Your everyday {name} is never
                touched.
              </p>
            </Info>
            <Saved when={saved.browser ?? 0} />
          </span>
          {b.problem && <span className="field-hint">{b.problem}</span>}
        </div>
        {other !== null && (
          <Field
            label={remote ? "Path of the browser on the server" : "Path of the browser"}
            hint={
              (remote ? "Jobs run on the server, so the browser must be installed there. " : "") +
              "Any browser built on Chromium works (Opera, Arc, Thorium…); Firefox and Safari don't. Ombro starts it once to check."
            }
          >
            <span className="form-row">
              <input
                className="text-input"
                aria-label="Browser path"
                value={other}
                placeholder={remote ? "/usr/bin/vivaldi" : "/Applications/Helium.app"}
                onChange={(e) => setOther(e.target.value)}
              />
              {!remote && inTauri && (
                <button className="secondary" onClick={async () => { const p = await chooseBrowser(); if (p) setOther(p); }}>
                  Choose…
                </button>
              )}
              <button
                className="primary"
                disabled={!other.trim() || checking}
                onClick={async () => {
                  setChecking(true);
                  try { if (await put({ choice: other.trim() }, "browser")) setOther(null); } finally { setChecking(false); }
                }}
              >
                {checking ? "Checking…" : "Use this browser"}
              </button>
              <button className="secondary" onClick={() => setOther(null)}>Cancel</button>
            </span>
          </Field>
        )}

        <div className="heading-row">
          <h2>Ombro's reach</h2>
          <Info label="About Ombro's reach">
            <p>
              In every mode CAPTCHAs are left for you and Ombro tells you when it needs you. It waits for you for up
              to 30 minutes. Pages can't reach this computer or your network.
            </p>
          </Info>
        </div>
        <div className="web-modes" role="radiogroup" aria-label="Ombro's reach">
          {WEB_MODES.map(([v, label, what]) => (
            <label key={v}>
              <span className="web-mode-name">
                <input
                  type="radio"
                  name="web_mode"
                  checked={(confirming ? "unrestricted" : b.web_mode) === v}
                  onChange={() => {
                    if (v === "unrestricted") { setConfirming(true); return; }
                    setConfirming(false);
                    void put({ web_mode: v }, "mode");
                  }}
                />
                <span>
                  <strong>{label}</strong>
                  {v === "permissive" && <span className="web-mode-default">(default)</span>}
                </span>
              </span>
              <span className="web-mode-what">{what}</span>
            </label>
          ))}
        </div>
        <Saved when={saved.mode ?? 0} />
        {confirming && b.web_mode !== "unrestricted" && (
          <div className="remove-ask" role="alert">
            <p>
              With Unrestricted, Ombro posts, sends, pays and fills in card and password fields without asking you,
              on any site. If a page tricks it, it could act as you. You can watch it in the browser, and the report
              says everything it did.
            </p>
            <span className="form-row tight">
              <button className="primary" onClick={async () => { if (await put({ web_mode: "unrestricted", confirm: true }, "mode")) setConfirming(false); }}>
                Turn on Unrestricted
              </button>
              <button className="secondary" onClick={() => setConfirming(false)}>Cancel</button>
            </span>
          </div>
        )}
      </section>

      <section className="settings-section">
        <h2>Signed-in sites</h2>
        <p className="lede">
          Sites that need you to be signed in can be added here. When you add one, we'll pop open a browser. Ombro
          never sees your credentials.
        </p>
        <p className="lede">
          If you're already signed in in your regular browser, you may be able to bring the credentials directly
          over.
        </p>
        <div className="rows">
          {here.length === 0 && elsewhere.length === 0 && <p className="muted">No sites yet.</p>}
          {here.map((s) => (
            <div className="row-block" key={s.site}>
              <Item
                name={s.site}
                details={[s.added && `Added ${day(s.added)}`, s.used ? `Last used ${day(s.used)}` : "Not yet used"]}
                actions={
                  removing === s.site ? (
                    <span className="confirm" role="group" aria-label={`Delete ${s.site}?`}>
                      <span>Delete its sign-in?</span>
                      <button
                        className="text-button strong"
                        onClick={async () => {
                          const v = await run((api) => api.del<BrowserView>(`/browser/sites/${encodeURIComponent(s.site)}`));
                          if (v) browser.set(v);
                          setRemoving(null);
                        }}
                      >
                        Yes
                      </button>
                      <button className="text-button" onClick={() => setRemoving(null)}>No</button>
                    </span>
                  ) : (
                    <>
                      <button className="text-button" disabled={!!signing || !!opening} onClick={() => void signIn(s.site)}>
                        Sign in again
                      </button>
                      <button className="text-button strong" onClick={() => setRemoving(s.site)}>Delete</button>
                    </>
                  )
                }
              />
            </div>
          ))}
          {elsewhere.map((s) => (
            <div className="row-block" key={`${s.site}-${s.browser}`}>
              <Item
                name={s.site}
                details={[`Signed in with ${s.browser}: sign in again to use it with ${name}`]}
                actions={
                  <button className="text-button strong" disabled={!!signing || !!opening} onClick={() => void signIn(s.site)}>
                    Sign in again
                  </button>
                }
              />
            </div>
          ))}
        </div>
        {signing && remote ? (
          <p className="field-hint">{signing} is open in the page over this window: sign in there, then press Done.</p>
        ) : signing ? (
          <div className="remove-ask" role="status">
            <p>
              A window of {name} is open at {signing}, on Ombro's own profile. Sign in there as usual, then press
              Done.
            </p>
            <span className="form-row tight">
              <button className="primary" onClick={() => void finish(signing, false)}>Done</button>
              <button className="secondary" onClick={() => void finish(signing, true)}>Cancel</button>
            </span>
          </div>
        ) : (
          <div className="add-site">
            <Field label="Add a site">
              <input className="text-input" aria-label="Site to sign in to" value={address} placeholder="example.com" onChange={(e) => setAddress(e.target.value)} />
            </Field>
            <button className="primary" disabled={!address.trim() || !!opening} onClick={() => void signIn(address.trim())}>
              {opening ? "Opening…" : "Sign in"}
            </button>
            {mine.length > 0 && (
              <div className="alternative">
                <span className="alternative-line" aria-hidden="true" />
                <div>
                  <p>
                    Alternatively, if you're already signed in in your regular browser, you may be able to bring the
                    credentials directly over.
                  </p>
                  <span className="form-row tight">
                    <button className="secondary" disabled={!address.trim() || bringing || !from} onClick={() => void bring(address.trim())}>
                      {bringing ? "Bringing over…" : "Bring credentials over"}
                    </button>
                    <select aria-label="Your browser" value={from} onChange={(e) => setFrom(e.target.value)}>
                      {mine.map((m) => (
                        <option key={m} value={m}>
                          from {m}
                        </option>
                      ))}
                    </select>
                  </span>
                </div>
              </div>
            )}
          </div>
        )}
        {told && <p className="field-hint">{told}</p>}
      </section>

      <section className="settings-section">
        <h2>Permissive mode allowed sites</h2>
        <p className="lede">
          In Permissive mode, Ombro will type at length and fill in forms with your details on any of the sites
          below. When a chat asks if you want to access a site, it gets listed here. Sites you sign-in to above also
          get added here.
        </p>
        <p className="lede">
          In Cautious mode, Ombro asks on every site, and in Unrestricted mode it will go ahead and work on any.
        </p>
        <Field label="Add one site per line">
          <textarea
            aria-label="Allowed sites"
            className="text-area"
            rows={6}
            value={sites ?? b.allowed_sites.join("\n")}
            placeholder={"example.com\nexample.org"}
            onChange={(e) => setSites(e.target.value)}
          />
        </Field>
        <span className="form-row tight">
          <button
            className="primary"
            disabled={sites === null}
            onClick={async () => { if (await put({ allowed_sites: sites ?? "" }, "sites")) setSites(null); }}
          >
            Save
          </button>
          <Saved when={saved.sites ?? 0} />
        </span>
      </section>
      <Problem text={problem} />
    </div>
  );
}
