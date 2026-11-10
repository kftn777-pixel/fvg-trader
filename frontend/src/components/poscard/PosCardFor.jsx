import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { PosCardPanel } from "@/components/poscard/PosCardPanel";

/** Card of the open MT5 / Bybit position of a journal trade (engine «main» or W-breakout «bo»); nothing while it is not open. */
export const PosCardFor = ({ source, refId, testId = "poscard" }) => {
  const [card, setCard] = useState(null);
  useEffect(() => {
    setCard(null);
    if (refId) api.get(`/poscard/ref/${source}/${refId}`).then((r) => setCard(r.data)).catch(() => setCard(null));
  }, [source, refId]);
  return card && !card.error ? <PosCardPanel card={card} onChange={setCard} testId={testId} /> : null;
};
