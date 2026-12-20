/* What leaves the browser when the sign-in ends (ADR-194 5.4). Two functions: `wipeLocal` empties this tab (every session key of the
 * registry, no preference; the tombstone keeps a late write from filling it again), `wipeAll` does that and goes to the sign-in. The
 * login page, the logout form and the page-restore guard do the same in theme.js, which runs before any module. There is no other tab
 * to tell yet: the channel between tabs is a later change, and the pages that stay open learn of the end of the session by their next
 * request or by the check below. */

/** Removes every session key of this tab and refuses later writes. No preference is touched. `reason` names the caller for the reader of
 * the code; it is not logged and not sent anywhere. */
export function wipeLocal(reason) {
  window.OpenArtifact?.storage.wipe(); // the registry of theme.js; a page without it (a test) has nothing stored
}

/** The sign-in, with the path (not the query: it can hold what was searched for) to come back to. */
export function signInUrl() {
  return `/login?next=${encodeURIComponent(window.location.pathname)}`;
}

/** Wipes this tab and goes to the sign-in; the page is replaced, so Back does not return to it. */
export function wipeAll(reason, target = signInUrl()) {
  wipeLocal();
  window.location.replace(target);
}

let asking = null;

/** Asks the server whether the session is still good (`GET /api/session`: 204, or 401; it never renews the session) and, on a 401, runs
 * wipeAll. Asked when the event stream closes and when the tab becomes visible again. One question at a time. A network error is not an
 * answer: the page stays as it is. This is itself the 401 path, so it uses fetch directly. Resolves to "expired" (401: the page is being
 * wiped and left), "good" (204) or "unknown" (any other answer, or none). */
export function checkSession() {
  asking ??= fetch("/api/session", { cache: "no-store", credentials: "same-origin" })
    .then((response) => {
      if (response.status === 401 && window.location.pathname !== "/login") wipeAll("session-check");
      return response.status === 401 ? "expired" : response.status === 204 ? "good" : "unknown";
    })
    .catch(() => "unknown")
    .finally(() => {
      asking = null;
    });
  return asking;
}
