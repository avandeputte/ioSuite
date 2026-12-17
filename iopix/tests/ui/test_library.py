"""A library of one's own in the browser: the Family / Mine switch of the top bar, what its owner manages there,
offering a photo to the family and a parent's answer, and where an admin sees the libraries."""
import shutil
import urllib.request
from pathlib import Path

import pytest

from helpers import clear_accounts, make_admin, need_tool

need_tool("playwright", module_level=True)

from ui.conftest import UI_DB, _eventually, _get, _wait_flags  # noqa: E402

MINE = {"X-Library": "mine"}


@pytest.fixture
def own_libraries(server):
    """The libraries the test's accounts opened are taken out of the server again, with their folders."""
    yield
    clear_accounts(UI_DB)  # with no account left the server is open: anyone manages it
    for one in _get(server, "/api/libraries")["libraries"]:
        urllib.request.urlopen(urllib.request.Request(server + f"/api/libraries/{one['owner']}", method="DELETE"), timeout=10).read()
        shutil.rmtree(one["path"], ignore_errors=True)


def _mine(page):
    page.locator("#libswitch button", has_text="Mine").click()
    page.wait_for_function("document.body.classList.contains('mine')", timeout=15000)
    _wait_flags(page)


def test_a_library_of_ones_own_in_the_browser(page, server, browser, lib, own_libraries):
    family = len(_get(server, "/api/photos")["id"])
    make_admin(page, "alex", "correct horse")
    assert page.request.post(server + "/api/suite-admin/users", data={"name": "vi", "password": "vi-password", "roles": {"iopix": "viewer"}}).ok
    ctx = browser.new_context(viewport={"width": 1280, "height": 900}, bypass_csp=True)
    vi = ctx.new_page()
    errors = []
    vi.on("pageerror", lambda e: errors.append(str(e)))
    try:
        assert vi.request.post(server + "/api/auth/login", data={"name": "vi", "password": "vi-password"}).ok
        vi.goto(server + "/#/photos"); _wait_flags(vi)
        # the family's library, as a viewer: the switch is there, nothing to manage
        assert vi.locator("#libswitch button.on").inner_text().strip() == "Family"
        assert not vi.locator("#nav .navmanage").is_visible()
        # their own: empty, theirs to manage; Tools stays the admins'
        _mine(vi)
        assert vi.locator("#libswitch button.on").inner_text().strip() == "Mine"
        vi.wait_for_selector(".empty:has-text('Your own library is empty.')", timeout=10000)
        assert vi.locator("#nav .navmanage a[data-v=import]").is_visible() and vi.locator("#nav .navmanage a[data-v=trash]").is_visible()
        assert not vi.locator("#nav a[data-v=tools]").is_visible()
        # a photo of their own: on their pages, not on the family's
        src = next(p for p in sorted(Path(lib["root"]).rglob("*.jpg")))
        r = vi.request.post(server + "/api/import", headers=MINE, multipart={"pattern": "{yyyy}", "files": {"name": "own.jpg", "mimeType": "image/jpeg", "buffer": src.read_bytes() + b"\0"}})
        assert r.ok, r.text()
        own = r.json()["added"][0]["id"]
        assert _eventually(lambda: vi.request.get(server + "/api/photos", headers=MINE).json()["id"] == [own], 20)
        vi.goto(server + "/#/photos"); vi.reload(); _wait_flags(vi)
        vi.wait_for_selector("#grid .tile", timeout=15000)
        assert vi.evaluate("import('/static/js/grid.js').then((g) => g.G.data.count)") == 1, "the page asks for the library the switch shows"
        assert own not in vi.request.get(server + "/api/photos").json()["id"]
        # a link copied here says which library it is of: a new tab (the family's, as every new tab) opens it in Mine
        link = vi.evaluate("(id) => import('/static/js/core.js').then((c) => c.linkTo(new URL('#/photos?p=' + id, document.baseURI).href))", own)
        assert link.endswith(f"#/photos?p={own}&lib=mine")
        tab = ctx.new_page()
        tab.goto(link)
        tab.wait_for_function("document.body.classList.contains('mine')", timeout=15000)
        tab.wait_for_selector("#lightbox:not([hidden])", timeout=15000)
        assert tab.evaluate("location.hash") == f"#/photos?p={own}", "the mark is read once and taken off the address"
        assert tab.evaluate("import('/static/js/lightbox.js').then((l) => l.LB.src.id[l.LB.i])") == own
        tab.close()
        # offered to the family: a viewer may not give
        vi.evaluate("(id) => Promise.all([import('/static/js/grid.js'), import('/static/js/actions.js')]).then(([g, a]) => { g.G.sel.add(id); a.updateSelBar(); })", own)
        vi.locator("#selbar button[title='Offer to the family']").click()
        vi.locator(".modal button", has_text="Copy").click()
        vi.wait_for_selector("#toast:has-text('offered to the family')", timeout=10000)
        vi.wait_for_selector("#nav a[data-v=offers]:visible .nb:text-is('1')", timeout=30000)
        # a parent answers it
        page.goto(server + "/#/offers")
        page.wait_for_selector(".cards.offers .card", timeout=15000)
        assert page.locator(".cards.offers .card").count() == 1 and "vi offers a copy" in page.locator(".cards.offers .card").inner_text()
        page.locator(".cards.offers .cv").click()
        page.wait_for_function("(() => { const i = document.querySelector('.modal img.offerbig'); return i && i.complete && i.naturalWidth > 0; })()", timeout=15000)  # the photo, shown while its offer waits
        page.keyboard.press("Escape")
        page.locator(".cards.offers button", has_text="Accept").click()
        page.wait_for_selector(".empty:has-text('No photo is waiting')", timeout=15000)
        assert _eventually(lambda: len(_as_admin(page, server)) == family + 1, 20), "the family's library has it now"
        # its owner sees the answer and clears it
        vi.goto(server + "/#/offers")
        vi.wait_for_selector(".hrow:has-text('In the family’s library')", timeout=15000)
        assert "accepted by alex" in vi.locator(".hrow").inner_text()
        vi.locator(".hrow button", has_text="Clear").click()
        vi.wait_for_selector(".empty:has-text('You have not offered')", timeout=10000)
        # the admin sees whose library is where and how large, never what is in it
        page.goto(server + "/#/settings/library")
        page.wait_for_selector("b:text-is('vi')", timeout=15000)
        assert page.locator("input[aria-label='Where the library of vi is on the server']").input_value().endswith("/vi")
        assert page.request.get(server + f"/api/photo/{own}").status == 404 and page.request.get(server + f"/thumb/{own}").status == 404
        # signing out leaves the library of one's own: the tab is back on the family's
        vi.locator("#usermenu button").click()
        vi.locator(".facemenu .fmi", has_text="Sign out").click()
        vi.wait_for_function("!document.body.classList.contains('mine') && sessionStorage.getItem('iopix.library') === null", timeout=15000)
        assert not errors, "uncaught JS errors: " + "; ".join(errors)[:500]
    finally:
        ctx.close()


def _as_admin(page, server) -> list:
    return page.request.get(server + "/api/photos").json()["id"]
