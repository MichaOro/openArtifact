/* A help document as the application describes it (a setting's `help_doc`, graph/help_docs.py), read defensively: what the overlay draws is
 * the sections that have something to show. Pure (no DOM), so it is tested without a browser. */

/**
 * @param {unknown} raw `{title, sections: [{id, heading, text, example?, groups?: [{id, label, modules}]}]}`
 * @returns {{title: string, sections: {id: string, heading: string, text: string, example: string|null, groups: {id: string, label: string, modules: string[]}[]}[]}}
 */
export function readDoc(raw) {
  const doc = raw !== null && typeof raw === "object" ? /** @type {Record<string, any>} */ (raw) : {};
  const sections = (Array.isArray(doc.sections) ? doc.sections : [])
    .map((section) => ({
      id: String(section?.id ?? ""),
      heading: String(section?.heading ?? ""),
      text: String(section?.text ?? ""),
      example: typeof section?.example === "string" && section.example.trim() ? section.example : null,
      groups: (Array.isArray(section?.groups) ? section.groups : [])
        .map((group) => ({
          id: String(group?.id ?? ""),
          label: String(group?.label ?? ""),
          modules: (Array.isArray(group?.modules) ? group.modules : []).map(String),
        }))
        .filter((group) => group.modules.length > 0),
    }))
    .filter((section) => section.heading && (section.text.trim() || section.example || section.groups.length > 0));
  return { title: String(doc.title ?? ""), sections };
}

/** Every module name the groups of a document list, in the order shown (the overlay and its test count the same list). */
export function listedModules(doc) {
  return doc.sections.flatMap((section) => section.groups.flatMap((group) => group.modules));
}
