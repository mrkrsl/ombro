// The live view: the page a job or chat on a server waits on (a CAPTCHA, a step that's yours), shown
// here, since the server's browser has no window. Pictures of the page come in; your clicks, typing
// and scrolling go to it. It closes when Ombro carries on, or when you close it.

import { X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { liveSocket } from "../api/serve";
import { currentConnection, useStore } from "../store/store";

const KEYS = new Set(["Enter", "Backspace", "Tab", "Escape", "Delete", "ArrowLeft", "ArrowUp", "ArrowRight", "ArrowDown", "Home", "End"]);

export function LiveView() {
  const live = useStore((s) => s.live);
  const [src, setSrc] = useState("");
  const [state, setState] = useState<"opening" | "open" | "gone">("opening");
  const socket = useRef<WebSocket | null>(null);
  const area = useRef<HTMLDivElement | null>(null);
  const wheel = useRef<{ dy: number; at: { x: number; y: number }; timer: number | null }>({ dy: 0, at: { x: 0.5, y: 0.5 }, timer: null });

  useEffect(() => {
    const hs = currentConnection();
    if (!live || !hs) return;
    setState("opening");
    setSrc("");
    const ws = liveSocket(hs, live.key);
    socket.current = ws;
    ws.onmessage = (e) => {
      const m = JSON.parse(e.data);
      if (m.type === "frame") { setSrc(`data:image/jpeg;base64,${m.data}`); setState("open"); }
    };
    ws.onclose = () => setState("gone");
    area.current?.focus();
    return () => { ws.close(); socket.current = null; };
  }, [live]);

  if (!live) return null;
  const send = (m: Record<string, unknown>) => {
    if (socket.current?.readyState === WebSocket.OPEN) socket.current.send(JSON.stringify(m));
  };
  const at = (e: { clientX: number; clientY: number; currentTarget: Element }) => {
    const r = e.currentTarget.getBoundingClientRect();
    return { x: (e.clientX - r.left) / r.width, y: (e.clientY - r.top) / r.height };
  };
  return (
    <div className="live-view" role="dialog" aria-label="The page Ombro is waiting on">
      <div className="live-view-bar">
        <span>{live.text}</span>
        <span className="form-row tight">
          {live.done && <button className="primary" onClick={live.done}>Done</button>}
          <button className="text-button" aria-label="Close" onClick={() => (live.cancel ? live.cancel() : useStore.setState({ live: null }))}>
            <X size={16} />
          </button>
        </span>
      </div>
      <div
        className="live-view-page"
        tabIndex={0}
        ref={area}
        onKeyDown={(e) => {
          if (e.metaKey || e.ctrlKey) return;
          if (KEYS.has(e.key)) { e.preventDefault(); send({ type: "key", key: e.key }); }
          else if (e.key.length === 1) { e.preventDefault(); send({ type: "text", text: e.key }); }
        }}
        onPaste={(e) => send({ type: "text", text: e.clipboardData.getData("text") })}
      >
        {src ? (
          <img
            src={src}
            alt="The page"
            draggable={false}
            onClick={(e) => { area.current?.focus(); send({ type: "click", ...at(e) }); }}
            onWheel={(e) => {
              // Gathered up and sent a few times a second: one message per trackpad tick swamped the page.
              wheel.current.dy += e.deltaY;
              wheel.current.at = at(e);
              if (wheel.current.timer === null) {
                wheel.current.timer = window.setTimeout(() => {
                  const w = wheel.current;
                  if (w.dy) send({ type: "scroll", ...w.at, dy: w.dy });
                  w.dy = 0;
                  w.timer = null;
                }, 80);
              }
            }}
          />
        ) : (
          <p className="muted">{state === "gone" ? "The page has closed: Ombro has carried on, or the wait is over." : "Opening the page…"}</p>
        )}
      </div>
      <p className="field-hint">Click and type here as you would in the browser. Ombro carries on when it's done.</p>
    </div>
  );
}
