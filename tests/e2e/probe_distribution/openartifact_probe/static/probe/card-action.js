/* A button of the cards whose label is a value outside the card: `window.__probe.label` (null: no button). */
export default function () {
  return () => (window.__probe?.label ? { icon: "tag", label: window.__probe.label, run: () => {} } : null);
}
