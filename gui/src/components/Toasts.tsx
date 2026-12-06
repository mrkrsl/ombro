// Toasts: notices across the top of the page, under the title bar, stacked, each a shade lighter
// down the stack. A dot says what kind (orange, or red for a problem), or a turning ring that
// something is under way (reconnecting); the words stay on one line (the whole of them on hover);
// then the notice's actions, and its cross. The store decides what each
// one is (timed, dismissable, both, or persistent); this only shows them.

import { X } from "lucide-react";
import { useStore } from "../store/store";

export function Toasts() {
  const toasts = useStore((s) => s.toasts);
  const dismiss = useStore((s) => s.dismissToast);
  return (
    <div className="toasts" aria-live="polite">
      {toasts.map((t) => (
        <div key={t.id} className={`toast ${t.tone}`} role={t.tone === "error" ? "alert" : "status"}>
          <div className="column">
            {t.busy ? (
              <span className="toast-ring" aria-hidden="true" />
            ) : (
              <span className={t.tone === "error" ? "alert-dot red" : "alert-dot"} aria-hidden="true" />
            )}
            <span className="toast-text" title={t.text}>
              {t.text.replace(/\s*\n+\s*/g, " · ")}
            </span>
            {t.action && (
              <button className="toast-action" onClick={t.action.run}>
                {t.action.label}
              </button>
            )}
            {t.also && (
              <button className="toast-action" onClick={t.also.run}>
                {t.also.label}
              </button>
            )}
            {t.dismissable && (
              <button className="toast-close" aria-label="Dismiss" onClick={() => dismiss(t.id)}>
                <X size={20} />
              </button>
            )}
          </div>
        </div>
      ))}
    </div>
  );
}

/** Over the whole window while the app restarts to switch where Ombro runs. */
export function Restarting() {
  return (
    <div className="restarting" role="status">
      Restarting…
    </div>
  );
}
