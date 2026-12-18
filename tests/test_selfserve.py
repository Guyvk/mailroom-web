"""Slice 16: from the sales page to a working Today screen with no step by Guy."""
import re

import pytest
from sqlalchemy import select

from mailroom_web.models import Message, User, utcnow
from mailroom_web import sync as sync_mod  # noqa: F401

from .conftest import Site
from .test_payment import SECRET, post, payload, paywalled


def welcome_mails(site):
    return [m for m in site.mailer.outbox if m["subject"].startswith("Welcome to Mailroom")]


def test_the_whole_path_from_checkout_to_today():
    site = paywalled()
    # 1. the provider reports a paid order: the stranger gets a sign-in mail by itself
    assert post(site, payload("checkout_completed_paid.json")).json() == {"status": "paid"}
    (mail,) = welcome_mails(site)
    assert mail["to"] == "buyer@example.com"
    token = re.search(r"token=([\w-]+)", mail["body"]).group(1)
    assert "next=%2Fmailboxes%2Fnew" in mail["body"]
    # 2. the link opens, then lands on Connect (a POST spends it)
    c = site.client()
    assert c.get(f"/auth/verify?token={token}&next=%2Fmailboxes%2Fnew").status_code == 200
    r = site.post(c, "/auth/verify", {"token": token, "next": "/mailboxes/new"})
    assert r.status_code == 303 and r.headers["location"] == "/mailboxes/new"
    # 3. unlocked: the Connect page opens (no paywall redirect)
    assert c.get("/mailboxes/new").status_code == 200
    # 4. connect a mailbox, land on Today
    r = site.add_mailbox(c)
    assert r.status_code == 303 and r.headers["location"].startswith("/?connected")
    page = c.get(r.headers["location"])
    assert page.status_code == 200 and "Today" in page.text
    # the same order delivered again sends no second mail
    post(site, payload("checkout_completed_paid.json"))
    assert len(welcome_mails(site)) == 1


def test_first_sign_in_without_a_next_goes_to_connect_and_later_ones_to_today():
    site = Site()
    c = site.login("new@example.com")
    r = c.get("/login")
    r = site.post(site.client(), "/login", {"email": "new@example.com"})
    token = re.search(r"token=([\w-]+)", site.mailer.outbox[-1]["body"]).group(1)
    c2 = site.client()
    r = site.post(c2, "/auth/verify", {"token": token})
    assert r.headers["location"] == "/start?first=1"          # slice 47: pick a starter (or skip) first
    site.add_mailbox(c2)
    c3 = site.client()
    site.post(c3, "/login", {"email": "new@example.com"})
    token = re.search(r"token=([\w-]+)", site.mailer.outbox[-1]["body"]).group(1)
    assert site.post(c3, "/auth/verify", {"token": token}).headers["location"] == "/"


def test_unpaid_replay_refund_and_bad_orders_send_no_welcome():
    site = paywalled()
    post(site, payload("checkout_completed_underpaid.json"))
    post(site, payload("checkout_completed_test_mode.json"))
    post(site, payload("charge_refunded.json"))
    assert welcome_mails(site) == []


def test_a_failed_welcome_mail_does_not_lose_the_order():
    site = paywalled()

    def boom(*a, **k):
        raise OSError("smtp down")
    site.mailer.send = boom
    assert post(site, payload("checkout_completed_paid.json")).json() == {"status": "paid"}


@pytest.mark.parametrize("path", ["/help", "/help/connect/gmail", "/help/connect/icloud",
                                  "/help/connect/yahoo", "/help/connect/fastmail",
                                  "/help/connect/other", "/help/connect/microsoft",
                                  "/help/connect-errors", "/help/why-waiting", "/help/export",
                                  "/help/delete", "/help/limits"])
def test_help_pages_are_public_and_plain(path):
    site = Site()
    page = site.client().get(path)
    assert page.status_code == 200 and "<h1>" in page.text


def test_help_is_readable_while_locked_and_unknown_pages_are_404():
    site = paywalled()
    c = site.login("locked@example.com")
    assert c.get("/help/why-waiting").status_code == 200
    assert c.get("/help/nope").status_code == 404
    assert c.get("/help/connect/nope").status_code == 404
    assert c.get("/").status_code == 303          # the paywall still holds elsewhere


def test_help_limits_state_the_real_numbers():
    site = Site(mailbox_limit=3, ai_monthly_limit=7)
    text = site.client().get("/help/limits").text
    assert "3 mailboxes" in text and "7 AI drafts" in text and "12 months" in text


def card(html):
    """The page body only; the base layout's "Signed in as" line is not part of the contact text."""
    return html.split("<h1>Write to us</h1>", 1)[1]


def test_contact_sends_one_mail_to_support_and_nothing_back():
    site = Site(support_email="help@example.test")
    c = site.login("asker@example.com")
    n = len(site.mailer.outbox)
    r = site.post(c, "/help/contact", {"message": "My Gmail will not connect"})
    assert r.status_code == 200 and "Thank you" in r.text
    assert "asker@example.com" not in card(r.text) and "answers by email from help@example.test" in r.text
    sent = site.mailer.outbox[n:]
    assert len(sent) == 1 and sent[0]["to"] == "help@example.test"
    assert "will not connect" in sent[0]["body"] and sent[0]["headers"]["Reply-To"] == "asker@example.com"


def test_contact_default_address_needs_sign_in_and_has_limits():
    site = Site()
    assert site.settings.support_email == "support@mailroom.studio"
    page = site.login("shown@example.com")
    t = page.get("/help/contact").text
    assert "shown@example.com" not in card(t) and "We answer from support@mailroom.studio." in t
    t = site.post(page, "/help/contact", {"message": "hi"}).text
    assert "shown@example.com" not in card(t) and "from support@mailroom.studio." in t
    assert site.client().get("/help/contact").status_code == 303
    c = site.login("a@example.com")
    assert site.post(c, "/help/contact", {"message": "  "}).status_code == 400
    assert site.post(c, "/help/contact", {"message": "x" * 5001}).status_code == 400
    n = len(site.mailer.outbox)
    codes = [site.post(c, "/help/contact", {"message": "hi"}).status_code for _ in range(7)]
    assert codes == [200] * 5 + [429] * 2 and len(site.mailer.outbox) == n + 5


def test_contact_works_while_locked_and_logs_no_content(caplog):
    import logging
    site = paywalled(support_email="help@example.test")
    c = site.login("locked@example.com")
    with caplog.at_level(logging.DEBUG):
        r = site.post(c, "/help/contact", {"message": "secret-sentence-xyz"})
    assert r.status_code == 200
    assert "secret-sentence-xyz" not in caplog.text and "locked@example.com" not in caplog.text


def test_limits_have_plain_messages_at_the_limit():
    site = Site(mailbox_limit=1)
    c = site.login("a@example.com")
    assert site.add_mailbox(c).status_code == 303
    r = site.add_mailbox(c, label="Two", username="two@example.com")
    assert r.status_code == 400 and "up to 1 mailboxes" in r.text


def test_contact_page_is_csrf_protected():
    site = Site()
    c = site.login("a@example.com")
    assert c.post("/help/contact", data={"message": "hi"}).status_code == 403


def test_welcome_goes_to_the_account_that_started_the_checkout():
    import json
    site = paywalled()
    c = site.login("owner@example.com")
    uid = c.get("/unlock").text and None
    with site.factory() as db:
        uid = db.scalar(select(User.id).where(User.email == "owner@example.com"))
    post(site, payload("checkout_completed_paid.json", client_reference_id=str(uid)))
    (mail,) = welcome_mails(site)
    assert mail["to"] == "owner@example.com"


def test_failed_support_mail_does_not_use_up_the_limit():
    site = Site()
    c = site.login("a@example.com")
    ok = site.mailer.send

    def boom(*a, **k):
        raise OSError("down")
    site.mailer.send = boom
    for _ in range(6):
        assert site.post(c, "/help/contact", {"message": "hi"}).status_code == 503
    site.mailer.send = ok
    assert site.post(c, "/help/contact", {"message": "hi"}).status_code == 200
