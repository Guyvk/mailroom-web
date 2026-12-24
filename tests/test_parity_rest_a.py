"""Deep parity, sub-area A (opened message + replying): what the Mac's opened message and reply box do.

Server pieces are tested through the API; the page script is asserted on its source (style of tests/test_parity_a.py),
and one real-browser walk (`pytest -m browser`) clicks it through at phone width."""
import json
import pathlib
import re

import pytest
from sqlalchemy import select

from mailroom_web import sender
from mailroom_web.models import Contact, Outbox, Project, ProjectThread

from .test_replies import outbox, seed

ROOT = pathlib.Path(__file__).resolve().parents[1] / "mailroom_web"
JS = (ROOT / "static/m/digest.js").read_text()


# ---- links in a reply: [words](url) becomes "words <url>", nobody receives the bracket syntax ----

def test_render_plain_is_the_macs():
    assert sender.render_plain("Grab a slot [here](https://x.example/a b).") == "Grab a slot here <https://x.example/a%20b>."
    assert sender.render_plain("see [me](mailto:a@b.c)") == "see me <mailto:a@b.c>"
    assert sender.render_plain("call [me](tel:123)") == "call me (tel:123)"
    assert sender.render_plain("empty [x]()") == "empty x"
    assert sender.render_plain("no links [at all]") == "no links [at all]"


def test_review_and_send_carry_the_rendered_text_and_the_typed_text_is_never_stored(site):
    c, _, mid = seed(site)
    typed = "Book a [slot](https://cal.example/me) please"
    j = site.post(c, f"/m/api/messages/{mid}/reply/review", {"body": typed}).json()
    assert j["ok"] and j["body"] == "Book a slot <https://cal.example/me> please"
    s = site.post(c, f"/m/api/messages/{mid}/reply/send", {"body": typed, "confirm": "yes"}).json()
    assert s["ok"]
    (row,) = outbox(site)
    assert row.body_text == "Book a slot <https://cal.example/me> please" and "](" not in row.body_text


# ---- the opened message: To/Cc line, CRM block, why it is filed here, name for the sign-off ----

def test_opened_message_answers_with_recipients_account_filed_reason(site):
    c, _, mid = seed(site)
    j = c.get(f"/m/api/messages/{mid}").json()
    assert [p["email"] for p in j["recipients"]["to"]] == ["me@example.com", "pal@x.org"]
    assert [p["email"] for p in j["recipients"]["cc"]] == ["boss@x.org"]
    assert j["account_address"] == "me@example.com" and j["email"] == "friend@x.org"
    assert j["filed"]["reason"] and j["crm"] is None and j["opp"] is None and j["signoff"] == ""


def test_opened_message_has_the_senders_crm_block_and_the_opp_state(site):
    c, _, mid = seed(site)
    with site.factory() as db:
        from mailroom_web.models import ContactEmail, User
        uid = db.scalar(select(User.id))
        ct = Contact(user_id=uid, name="Friend Name", email="friend@x.org", org_name="Studio", job_title="Editor",
                     notes="Met at the fair", kind="person")
        db.add(ct)
        db.flush()
        db.add(ContactEmail(user_id=uid, contact_id=ct.id, email="friend@x.org"))
        db.commit()
    j = c.get(f"/m/api/messages/{mid}").json()
    assert j["crm"]["name"] == "Friend Name" and j["crm"]["company"] == "Studio" and j["crm"]["role"] == "Editor"
    assert j["crm"]["note"] == "Met at the fair"
    pid = re.search(r"(\d+)$", site.post(c, f"/m/api/messages/{mid}/track").json()["url"]).group(1)
    j = c.get(f"/m/api/messages/{mid}").json()
    assert j["opp"]["id"] == int(pid) and j["opp_url"].endswith(pid)


def test_opened_message_is_still_a_404_for_someone_else(site):
    c, _, mid = seed(site)
    other = site.login("b@example.com")
    assert other.get(f"/m/api/messages/{mid}").status_code == 404


def test_sign_off_carries_the_name_the_user_chose_for_lets_stay_in_contact(site):
    c, _, mid = seed(site)
    with site.factory() as db:
        from mailroom_web.models import IntakeSetting, User
        db.add(IntakeSetting(user_id=db.scalar(select(User.id)), token_hash="h" * 64, display_name="Alex"))
        db.commit()
    assert c.get(f"/m/api/messages/{mid}").json()["signoff"] == "Alex"


# ---- the page script ----

def test_page_script_has_the_macs_reply_box_behaviours():
    for part in ("Replace what you have written?", "Replace it", "Keep it",          # never overwrite typed words silently
                 "Draft discarded", "askLink", "Add a link", 'e.key !== "k"', "insertLink",
                 "mailroom.sendattempts.v1", "checkStrandedSends", "This reply may not have been sent",
                 "This reply was not sent", "Show the text", "Pulled back. Your reply is in the box again.",
                 '"Too late"', "filed here because", "crmblock", "rcpt"):
        assert part in JS, part
    assert ".innerHTML" not in JS
    # a refusal or a network failure is a sticky notice with the words kept, like the Mac
    assert JS.count("sticky: true") >= 3


# ---- one real walk ----

pytestmark_browser = pytest.mark.browser


@pytest.mark.browser
def test_browser_open_reply_link_undo_and_stranded_send(tmp_path):
    from .test_browser_journeys import ME, SIZES, Live, chromium as _c  # noqa: F401
    from .test_browser_m_shell import _sign_in
    import playwright.sync_api as pw
    live = Live(tmp_path)
    try:
        with pw.sync_playwright() as p:
            try:
                b = p.chromium.launch(args=["--no-sandbox"])
            except Exception:
                b = p.chromium.launch(args=["--no-sandbox"], executable_path="/opt/pw-browsers/chromium")
            ctx = b.new_context(**SIZES["phone"])
            page = ctx.new_page()
            page.set_default_timeout(8000)
            bad = []
            page.on("pageerror", lambda e: bad.append(str(e)))
            _sign_in(page, live)
            page.goto(live.url + "/mailboxes/new?other=1")
            page.get_by_label("Your email address").fill(ME)
            page.get_by_role("button", name="Continue").click()
            page.get_by_label(re.compile("^Incoming server")).wait_for()
            page.get_by_label(re.compile("^Incoming server")).fill("imap.example.com")
            page.get_by_label("Password").fill("app-pass-for-tests")
            page.get_by_label(re.compile("^Outgoing server")).fill("smtp.example.com")
            page.get_by_role("button", name="Connect", exact=True).click()
            page.wait_for_url("**/?connected=1")
            live.fill_mailbox()
            live.work()
            page.goto(live.url + "/m/today")
            m = page.locator(".msg").first
            m.locator(".row").click()
            page.wait_for_selector(".msg.expanded .reply")
            assert "filed here because" in m.locator(".meta").inner_text()
            assert m.locator(".rcpt .you").count() == 1                      # your own address reads "you"
            ta = m.locator("textarea.rtext")
            m.get_by_role("button", name="Acknowledge").click()
            ta.fill("see the page now")
            m.get_by_role("button", name="Not now").click()                   # typed words: it asks first
            assert "Replace what you have written?" in page.locator("#modal").inner_text()
            page.get_by_role("button", name="Keep it").click()
            assert ta.input_value() == "see the page now"
            ta.evaluate("t => { t.focus(); t.setSelectionRange(8, 12) }")
            page.keyboard.press("Control+k")
            page.fill("#modal input.mlink", "example.com/x")
            page.keyboard.press("Enter")
            assert ta.input_value() == "see the [page](https://example.com/x) now"
            m.get_by_role("button", name="Send", exact=True).click()
            page.get_by_text("Send this reply?").wait_for()
            assert "see the page <https://example.com/x> now" in page.locator("#modal").inner_text()
            # in the dialog, by its whole name: the Getting started card's "Yes, send it" (the morning mail) is on the page too
            page.locator("#modal").get_by_role("button", name="Send it", exact=True).click()
            page.get_by_role("button", name="Undo send").click()
            page.get_by_text("Pulled back. Your reply is in the box again.").wait_for()
            page.wait_for_selector(".msg.expanded textarea.rtext")
            assert page.locator(".msg.expanded textarea.rtext").input_value() == "see the [page](https://example.com/x) now"
            page.evaluate("() => localStorage.setItem('mailroom.sendattempts.v1', JSON.stringify("
                          "[{id:'a1', rowId:1, to:'x@y.z', subject:'S', cc:[], text:'my words', at:new Date().toISOString()}]))")
            page.reload()
            page.get_by_text("This reply may not have been sent").wait_for()
            page.get_by_role("button", name="Show the text").click()
            assert "my words" in page.locator("#modal").inner_text()
            assert not bad, bad
            b.close()
    finally:
        live.stop()


@pytest.mark.browser
@pytest.mark.parametrize("lost", ["dropped", "gateway"])
def test_browser_a_lost_answer_is_never_called_not_sent(tmp_path, lost):
    """The server took the reply; only its answer got lost (connection dropped, or a proxy's 502). The page cannot
    know, so it must not say "Not sent": the person would send it again."""
    from .test_browser_journeys import ME, SIZES, Live
    from .test_browser_m_shell import _sign_in
    import playwright.sync_api as pw
    live = Live(tmp_path)
    try:
        with pw.sync_playwright() as p:
            try:
                b = p.chromium.launch(args=["--no-sandbox"])
            except Exception:
                b = p.chromium.launch(args=["--no-sandbox"], executable_path="/opt/pw-browsers/chromium")
            page = b.new_context(**SIZES["phone"]).new_page()
            page.set_default_timeout(8000)
            _sign_in(page, live)
            page.goto(live.url + "/mailboxes/new?other=1")
            page.get_by_label("Your email address").fill(ME)
            page.get_by_role("button", name="Continue").click()
            page.get_by_label(re.compile("^Incoming server")).fill("imap.example.com")
            page.get_by_label("Password").fill("app-pass-for-tests")
            page.get_by_label(re.compile("^Outgoing server")).fill("smtp.example.com")
            page.get_by_role("button", name="Connect", exact=True).click()
            page.wait_for_url("**/?connected=1")
            live.fill_mailbox()
            live.work()
            page.goto(live.url + "/m/today")
            m = page.locator(".msg").first
            m.locator(".row").click()
            m.locator("textarea.rtext").fill("Yes, Friday works.")

            def take_it_but_lose_the_answer(route):
                assert route.fetch().status == 200                      # the server has queued it
                if lost == "dropped":
                    route.abort()
                else:
                    route.fulfill(status=502, content_type="text/html", body="<h1>Bad gateway</h1>")

            page.route("**/reply/send", take_it_but_lose_the_answer)
            m.get_by_role("button", name="Send", exact=True).click()
            page.locator("#modal").get_by_role("button", name="Send it", exact=True).click()
            page.get_by_text("This reply may not have been sent").wait_for()
            assert page.get_by_text("Not sent", exact=True).count() == 0
            assert m.locator("textarea.rtext").input_value() == "Yes, Friday works."
            page.reload()
            page.get_by_text("This reply may not have been sent").wait_for()      # and still so after a reload
            assert page.get_by_text("This reply was not sent").count() == 0
            b.close()
        with live.factory() as db:
            from mailroom_web.models import Outbox
            assert len(db.scalars(select(Outbox)).all()) == 1
    finally:
        live.stop()
