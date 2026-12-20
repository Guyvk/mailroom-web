"""Deep parity part 3 (CRM + pipeline), clicked in a real browser. Run with `-m browser`."""
import pytest


from .helpers import make_mailbox
from .test_browser_journeys import SIZES, chromium, live  # noqa: F401  (fixtures)
from .test_browser_m_shell import _sign_in
from .test_contacts import msg

pytestmark = pytest.mark.browser


def _mail(live):
    u, mb = make_mailbox(live, email="me@example.com", username="me@example.com")
    return u, mb


@pytest.mark.parametrize("size", ["phone", "desktop"])
def test_new_contact_face_in_the_opportunity_dialog(chromium, live, size):  # noqa: F811
    ctx = chromium.new_context(**SIZES[size])
    page = ctx.new_page()
    page.set_default_timeout(10_000)
    errors, bad = [], []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("response", lambda r: bad.append((r.status, r.url)) if r.status >= 400 else None)
    try:
        _sign_in(page, live)
        page.goto(live.url + "/m/pipeline")
        page.locator("#board .pcol").first.wait_for()
        page.locator("#newOpp").click()
        page.locator("#opp_title").fill("Spring catalogue")
        page.locator("[data-ncon]").click()                       # the other face; typed text stays
        assert page.input_value("#opp_title") == "Spring catalogue"
        assert "hand-added contact" in page.inner_text("#modal")
        page.locator("#mFoot .primary").dispatch_event("click")   # a toast may sit over it on a phone                   # neither name nor address: refused, dialog back
        assert "one is enough" in page.inner_text("#toasts")
        page.locator("#opp_ncname").wait_for()
        assert page.input_value("#opp_title") == "Spring catalogue"
        page.fill("#opp_ncname", "Nina Park")
        page.fill("#opp_ncemail", "nina@park.example")
        page.fill("#opp_nccompany", "Park Studio")
        page.locator("[data-ncoff]").click()                      # and back: nothing lost
        page.locator("[data-ncon]").click()
        assert page.input_value("#opp_ncname") == "Nina Park"
        page.locator("#mFoot .primary").dispatch_event("click")   # a toast may sit over it on a phone
        page.get_by_text("Nina Park was added to the CRM.").wait_for()
        assert page.locator(".pcard").count() == 1
        cs = ctx.request.get(live.url + "/m/api/contacts").json()["contacts"]
        nina = [c for c in cs if c.get("name") == "Nina Park"]
        assert len(nina) == 1 and nina[0]["company"] == "Park Studio"
        ps = ctx.request.get(live.url + "/m/api/pipeline").json()["projects"]
        assert [p["title"] for p in ps] == ["Spring catalogue"] and ps[0]["contact_id"] == nina[0]["id"]
        # a second try with the same address is told so, and the dialog keeps its text
        page.locator("#modal.on").wait_for(state="detached")
        page.wait_for_timeout(300)
        page.locator("#newOpp").click()
        page.locator("#opp_title").wait_for()
        page.fill("#opp_title", "Again")
        page.locator("[data-ncon]").click()
        page.fill("#opp_ncemail", "nina@park.example")
        page.locator("#mFoot .primary").dispatch_event("click")   # a toast may sit over it on a phone
        page.get_by_text("already belongs to a contact").wait_for()
        assert page.input_value("#opp_title") == "Again"
        assert not errors and not [b for b in bad if b[0] != 409], (errors, bad)
    finally:
        ctx.close()


@pytest.mark.parametrize("size", ["phone", "desktop"])
def test_pipeline_from_a_message_asks_for_a_contact_then_opens_the_dialog(chromium, live, size):  # noqa: F811
    ctx = chromium.new_context(**SIZES[size])
    page = ctx.new_page()
    page.set_default_timeout(10_000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    try:
        _sign_in(page, live)
        u, mb = _mail(live)
        known = msg(live, u, mb, "inbox", "sam@lee.example", "Sam Lee", 3, "Re: Brochure layout")
        msg(live, u, mb, "sent", "sam@lee.example", "Sam Lee", 2, "Re: Re: Brochure layout")
        stranger = msg(live, u, mb, "inbox", "who@nobody.example", "Who Else", 1, "Hello")
        from mailroom_web import worker
        worker.scan_contacts(live.factory, live.settings, live.box, {u})        # b13: the worker scans after a sync
        page.goto(live.url + f"/m/pipeline?message={stranger}")
        page.locator("#opp_ncname").wait_for()                       # one step: add them and make the opportunity
        assert page.input_value("#opp_ncname") == "Who Else" and page.input_value("#opp_ncemail") == "who@nobody.example"
        assert "Not in the CRM yet" in page.inner_text("#modal")
        page.locator("#mFoot .primary").dispatch_event("click")
        page.locator(".pcard").first.wait_for()
        assert "Who Else was added to the CRM." in page.inner_text("#toasts")
        page.goto(live.url + f"/m/pipeline?message={known}")
        page.locator("#opp_title").wait_for()
        assert page.input_value("#opp_title") == "Brochure layout"
        assert "Sam Lee" in page.input_value("#opp_who")
        assert "Open mail" in page.inner_text("#modal")
        page.locator("#mFoot .primary").dispatch_event("click")   # a toast may sit over it on a phone
        page.locator(".pcard").first.wait_for()
        page.goto(live.url + f"/m/pipeline?message={known}")        # already an opp: it opens, no second dialog
        page.locator("#panel.on").wait_for()
        assert page.locator("#opp_title").count() == 0
        ps = ctx.request.get(live.url + "/m/api/pipeline").json()["projects"]
        assert len(ps) == 2                                        # the stranger's, made in one step, and Sam's
        assert not errors
    finally:
        ctx.close()


@pytest.mark.parametrize("size", ["phone", "desktop"])
def test_card_shows_merged_in_and_undoes_the_merge(chromium, live, size):  # noqa: F811
    from mailroom_web.security import csrf_token_for
    from .test_browser_journeys import SECRET
    ctx = chromium.new_context(**SIZES[size])
    page = ctx.new_page()
    page.set_default_timeout(10_000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    try:
        _sign_in(page, live)

        def post(url, **data):
            ck = {c["name"]: c["value"] for c in ctx.cookies()}
            data["csrf_token"] = csrf_token_for(SECRET, ck["mr_csrf"])
            r = ctx.request.post(live.url + url, form=data)
            assert r.status == 200, r.text()
            return r.json()
        a = post("/m/api/contacts/new", name="Ana Keep", email="ana@keep.example")["id"]
        b = post("/m/api/contacts/new", name="Ben Gone", email="ben@gone.example")["id"]
        post(f"/m/api/contacts/{a}/merge", other_id=b)
        page.goto(live.url + f"/m/crm?open={a}")
        page.locator("#panel.on").wait_for()
        assert "merged into this card" in page.inner_text("#panel").lower() and "Ben Gone" in page.inner_text("#panel")
        page.locator('[data-act="unmerge"]').click()
        page.locator("#modal.on").wait_for()
        assert "Undo this merge?" in page.inner_text("#modal")
        page.locator("#mFoot .primary").dispatch_event("click")
        page.get_by_text("Ben Gone is a separate contact again.").wait_for()
        page.locator('[data-act="unmerge"]').wait_for(state="detached")
        assert "merged into this card" not in page.inner_text("#panel").lower()
        cs = ctx.request.get(live.url + "/m/api/contacts").json()["contacts"]
        assert sorted(c["name"] for c in cs) == ["Ana Keep", "Ben Gone"]
        assert not errors
    finally:
        ctx.close()
