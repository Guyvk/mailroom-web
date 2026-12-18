"""Simple start (builder 'onboarding'): a2, a3, a1, a16, a15, a14, a5, a13. Invented data only."""
from sqlalchemy import select

from mailroom_web import providers
from mailroom_web.models import Mailbox, User


# --- a2: the form opens for the address you signed in with -------------------------------

def test_a2_signed_in_address_opens_its_form_at_once(site):
    for email, marker in [("nora.test@gmail.com", "imap.gmail.com"), ("nora.test@googlemail.com", "imap.gmail.com"),
                          ("nora.test@icloud.com", "imap.mail.me.com"), ("nora.test@me.com", "imap.mail.me.com"),
                          ("nora.test@yahoo.com", "imap.mail.yahoo.com")]:
        c = site.login(email)
        page = c.get("/mailboxes/new").text
        assert f'value="{email}"' in page and marker in page, email
        assert "Your email address" not in page and "Connect a different address" in page


def test_a2_microsoft_form_only_when_the_microsoft_key_is_set(site):
    c = site.login("nora.test@outlook.com")
    page = c.get("/mailboxes/new").text            # no Microsoft key here: the list, as before
    assert "Your email address" in page and "Or pick your provider" in page

    class FakeMs:
        pass
    from tests.conftest import Site
    s2 = Site(ms=FakeMs())
    c2 = s2.login("nora.test@hotmail.com")
    page2 = c2.get("/mailboxes/new").text
    assert "Sign in with Microsoft" in page2 and "Your email address" not in page2


def test_a2_different_address_link_shows_the_old_page_and_later_mailboxes_are_untouched(site):
    c = site.login("nora.test@gmail.com")
    other = c.get("/mailboxes/new?other=1").text
    assert "Your email address" in other and "Or pick your provider" in other
    site.add_mailbox(c)
    again = c.get("/mailboxes/new").text            # a second mailbox: the chooser, not a repeat of the sign-in address
    assert "Your email address" in again


def test_a2_demo_and_unknown_domains(site):
    c = site.login("nora.test@studio-vale.example")
    page = c.get("/mailboxes/new").text              # own domain: today's form, address filled in
    assert 'value="nora.test@studio-vale.example"' in page and 'name="imap_host"' in page


# --- a3: boxes first, one button, short note below Connect --------------------------------

def test_a3_gmail_form_order_boxes_then_howto_then_button_then_note(site):
    c = site.login("nora.test@gmail.com")
    page = c.get("/mailboxes/new/gmail").text
    i = lambda s: page.index(s)   # noqa: E731
    assert i('name="username"') < i('name="password"') < i('id="mailbox-save"') < i(providers.SHORT_NOTE[:30])
    assert page.index("Open Google") < i('name="password"')          # the how-to and button sit right above the password box
    assert page.count("Open Google") == 1
    assert "https://myaccount.google.com/apppasswords" in page
    assert len(providers.PROVIDERS["gmail"].quick) == 3
    assert "opens your whole mailbox" in page                        # the full note stays, under "More help"


def test_a3_other_provider_keeps_its_old_form(site):
    c = site.login("nora.test@studio-vale.example")
    page = c.get("/mailboxes/new/other").text
    assert 'class="quick"' not in page and "<ol" in page
