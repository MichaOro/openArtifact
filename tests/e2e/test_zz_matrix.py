import itertools, json, os, re
import pytest
from playwright.sync_api import Page, Route
from tests.e2e.conftest import base_url, base_data_dir  # noqa

READERS = {
    "personal": "/api/settings/personal",
    "limits": "/api/settings/run-limits",
    "assistant": "/api/settings/assistant",
    "handbook": "/api/settings/handbook",
    "storage": "/api/settings/storage",
}
OUT = os.environ["MATRIX_OUT"]
PAIRS = [(a, b) for a, b in itertools.permutations(READERS, 2)]  # ordered: a fails first, b second
ORDERS = ["AB", "BA"]


def bar(page):
    el = page.locator("[data-alert]")
    if el.evaluate("e => e.hidden"):
        return "-"
    t = el.locator("[data-alert-text]").inner_text()
    return t[:28]


@pytest.mark.e2e
@pytest.mark.parametrize("a,b", PAIRS)
@pytest.mark.parametrize("MID", ORDERS)
@pytest.mark.parametrize("FINAL", ORDERS)
def test_matrix(page: Page, base_url, a, b, MID, FINAL):
    held = {k: [] for k in READERS}

    def handler(key):
        def h(route: Route):
            held[key].append(route)
        return h

    for k, path in READERS.items():
        page.route(re.compile(r".*" + re.escape(path) + r"(\?.*)?$"), handler(k))

    def settle():
        page.wait_for_timeout(250)

    def release(key, ok):
        for _ in range(100):
            if held[key]:
                break
            page.wait_for_timeout(50)
        else:
            return False
        r = held[key].pop(0)
        if ok:
            r.continue_()
        else:
            r.fulfill(status=500, json={"detail": "x"})
        settle()
        return True

    log = {}
    page.goto(f"{base_url}/settings/personal#storage")
    others = [k for k in READERS if k not in (a, b)]
    for k in others:
        release(k, True)
    log["start"] = bar(page)
    release(a, False)
    log["A_fail"] = bar(page)
    release(b, False)
    log["B_fail"] = bar(page)
    def retry_round(outcomes, order, label):
        """Retry; each reader answers by outcomes[key] (ok bool), in `order`; others ok."""
        page.locator("[data-alert-retry]").click() if page.locator("[data-alert-retry]").is_visible() else log.__setitem__(label + "_noretry", True)
        settle()
        seq = [k for k in others] + ([a, b] if order == "AB" else [b, a])
        for k in seq:
            ok = outcomes.get(k, True)
            for _ in range(20):  # a reader the page does not re-read (develop's storage) is not waited for long
                if held[k]:
                    break
                page.wait_for_timeout(50)
            while held[k]:
                release(k, ok)
            if k in (a, b):
                log[f"{label}:{k}={'ok' if ok else 'fail'}"] = bar(page)
        for k in READERS:
            while held[k]:
                release(k, True)

    retry_round({b: False}, MID, "mid")  # a recovers while b still fails
    retry_round({}, FINAL, "final")  # both recover
    log["end_after_settle"] = bar(page)
    with open(OUT, "a") as f:
        f.write(json.dumps({"a": a, "b": b, "mid": MID, "final": FINAL, **log}) + "\n")
