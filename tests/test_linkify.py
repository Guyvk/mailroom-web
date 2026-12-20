import re
from mailroom_web.linkify import linkify


def test_http_and_https_become_safe_links():
    out = str(linkify("See https://a.example/x?y=1&z=2, and http://b.example."))
    assert '<a href="https://a.example/x?y=1&amp;z=2" target="_blank" rel="noopener noreferrer">https://a.example/x?y=1&amp;z=2</a>,' in out
    assert 'href="http://b.example"' in out and out.endswith("</a>.")


def test_other_schemes_and_markup_stay_text():
    out = str(linkify('javascript:alert(1) <script>x</script> data:text/html,hi mailto:a@b.c "https://ok.example"'))
    assert "<script>" not in out and "&lt;script&gt;" in out
    assert 'href="javascript' not in out and 'href="data' not in out and 'href="mailto' not in out
    assert out.count("<a ") == 1


def test_parenthesis_kept_when_part_of_the_address():
    assert 'href="https://w.example/a_(b)"' in str(linkify("https://w.example/a_(b)"))
    assert 'href="https://w.example/a"' in str(linkify("(see https://w.example/a)"))


def test_message_pages_show_links_and_the_clock_time(site):
    from .fakeimap import FakeServer, make_raw
    from .conftest import d
    from .test_store_less import run
    from sqlalchemy import select
    from mailroom_web.models import Mailbox, Message
    c = site.login("a@example.com")
    site.add_mailbox(c)
    srv = FakeServer()
    srv.add("INBOX", 1, make_raw("pat@x.org", "me@example.com", "Photo",
                                 "Look: https://p.example/a.jpg and javascript:alert(1) <b>no</b>", d(5), "p1@x"), d(5))
    site.imap = srv
    with site.factory() as db:
        mb = db.scalars(select(Mailbox).order_by(Mailbox.id.desc())).first().id
    run(site, mb, srv)
    with site.factory() as db:
        mid = db.scalar(select(Message.id).where(Message.mailbox_id == mb))
    for path in (f"/messages/{mid}",):
        r = c.get(path)
        assert r.status_code == 200, path
        assert '<a href="https://p.example/a.jpg" target="_blank" rel="noopener noreferrer">' in r.text
        assert 'href="javascript' not in r.text and "&lt;b&gt;no&lt;/b&gt;" in r.text
        assert re.search(r"days ago, \w{3} \d{1,2} \w{3} 2026, \d\d:\d\d", r.text), path
