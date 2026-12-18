// Under a model choice, when its provider no longer offers the model chosen.

import type { ModelList } from "../api/types";
import { goneFrom } from "../store/models";

export function ModelGone({ model, models }: { model: string; models: ModelList | null | undefined }) {
  const from = goneFrom(model, models);
  return from ? (
    <span className="field-hint problem-inline" role="status">
      No longer offered by {from}. Choose another model.
    </span>
  ) : null;
}
