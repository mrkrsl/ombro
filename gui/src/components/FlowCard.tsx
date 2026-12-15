// A card in the conversation: something Ombro offers you, with its buttons on it. A title, a line
// under it, and the ways to answer along the foot; a cross when it can simply be put away.

import type { ReactNode } from "react";
import { X } from "lucide-react";
import { hubItem } from "../store/hub";
import { useStore } from "../store/store";
import { Badge } from "./HubFrame";

export function FlowCard({ title, badge, children, foot, onClose }: {
  title: string;
  badge?: ReactNode;
  children?: ReactNode;
  foot: ReactNode;
  onClose?: () => void;
}) {
  return (
    <section className="flow-card" aria-label={title}>
      <div className="flow-card-body">
        {badge}
        <div className="flow-card-words">
          <h3>{title}</h3>
          {children && <div className="flow-card-about">{children}</div>}
        </div>
        {onClose && (
          <button className="flow-card-close" aria-label="Close this card" title="Close this card" onClick={onClose}>
            <X size={20} />
          </button>
        )}
      </div>
      <div className="flow-card-foot">{foot}</div>
    </section>
  );
}

/** The next task Ombro suggests after a job from this chat: an idea, in the Hub too. Closing the card
 * leaves it there; taken up, here or from the Hub, the card says so. */
export function IdeaCard({ idea, title, why }: { idea: string; title: string; why: string }) {
  const { hub, closeCard, takeUp, show, openItem } = useStore();
  const item = hubItem(hub, idea);
  const taken = item?.status === "done";
  return (
    <FlowCard
      title={title}
      badge={<Badge type="idea" />}
      onClose={() => closeCard(idea)}
      foot={
        taken ? (
          <span className="muted">Taken up</span>
        ) : (
          <>
            <button className="primary" onClick={() => void takeUp(idea, true)}>
              Brief it
            </button>
            <button className="secondary" onClick={() => (item ? openItem(item) : show("ideas"))}>
              View in Hub
            </button>
          </>
        )
      }
    >
      {why}
    </FlowCard>
  );
}
