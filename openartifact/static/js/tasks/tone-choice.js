/* The colour of a status value or of a label in the settings (ADR-097 / ADR-098 addenda): the tone select with the predefined tones and "Custom colour",
 * and, while that is chosen, the shared colour field (`components/colour-field.js`: hex text and the browser's picker). Both panes use this one piece.
 *
 *   const { select, colour } = toneChoice({ tone, hex, selectClass, selectLabel, colourLabel, save });   // colour is null unless the tone is custom
 *
 * `save(changes)` gets what to send: `{tone}` for a predefined tone, `{tone: "custom", hex}` for Custom (it starts with a colour to change), `{hex}` for a
 * colour typed or picked. The hex is saved when the field is left (or the picker closes) and only while it is a colour: the field itself says how a colour
 * is written. */
import { ColourField } from "../components/colour-field.js";
import { normaliseHex } from "../components/colour-model.js";
import { CUSTOM, TONES } from "./card-marks.js";
import { t } from "../i18n.js";

/** What Custom starts with: a colour to change, never an empty field. */
export const START_HEX = "#2E7D32";

/**
 * @param {{tone: string, hex?: string | null, selectClass: string, selectLabel: string, colourLabel?: string, save: (changes: object) => void}} options
 * @returns {{select: HTMLSelectElement, colour: HTMLElement | null}}
 */
export function toneChoice({ tone, hex = null, selectClass, selectLabel, colourLabel = t("cards_rules.param.hex"), save }) {
  const select = Object.assign(document.createElement("select"), { className: `field__control ${selectClass}` });
  select.setAttribute("aria-label", selectLabel);
  for (const value of [...TONES, CUSTOM]) select.append(Object.assign(new Option(t(`cards_rules.tone.${value}`), value), { selected: value === tone }));
  select.addEventListener("change", () => save(select.value === CUSTOM ? { tone: CUSTOM, hex: hex || START_HEX } : { tone: select.value }));
  if (tone !== CUSTOM) return { select, colour: null };
  const field = new ColourField({ value: hex ?? "", label: colourLabel, hideLabel: true, hint: t("cards_rules.param.hex_hint") });
  const saveHex = () => {
    const own = normaliseHex(field.value);
    if (own && own !== hex) save({ hex: own });
  };
  field.text.addEventListener("change", saveHex);
  field.picker.addEventListener("change", saveHex);
  return { select, colour: field.element };
}
