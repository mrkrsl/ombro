// A model as people read it: the model's own name, not the name Ombro keeps its connection under.

import type { ModelList } from "../api/types";

export function modelLabel(model: string | null | undefined, models: ModelList | null): string {
  if (!model) return "";
  const all = models?.connections.flatMap((c) => c.models) ?? [];
  const named = all.find((m) => m.name === model);
  if (named) return named.model;
  const def = all.find((m) => m.default);
  if (model === "default") return def ? def.model : "The default";
  if (model === "cheap") return def ? `${def.model} (helpers)` : "The helpers' model";
  return model;
}

/** Every model you can choose, each with its provider's label: the one list Settings › Setup
 * and the crew member page both show, as "anthropic/claude-opus-5.5 (OpenRouter)". The value
 * kept is `name`, which is unique across providers, so two providers' Claudes stay apart. */
export function modelChoices(models: ModelList | null | undefined) {
  return models?.connections.flatMap((c) => c.models.map((m) => ({ ...m, label: c.label }))) ?? [];
}

export function choiceText(m: { model: string; label: string; missing?: boolean }): string {
  return `${m.model} (${m.label})${m.missing ? ", no longer offered" : ""}`;
}

/** The provider that no longer offers the model someone uses, or null when all is well. */
export function goneFrom(model: string | null | undefined, models: ModelList | null | undefined): string | null {
  const m = modelChoices(models).find((x) => (model === "default" ? x.default : x.name === model));
  return m?.missing ? m.label : null;
}
