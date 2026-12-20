/* A chip of the cards whose text is a value outside the card: `window.__probe.chip` (null: no chip). */
export default function () {
  return () => (window.__probe?.chip ? { text: window.__probe.chip } : null);
}
