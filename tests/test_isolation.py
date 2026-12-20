import pathlib
import re
from datetime import timedelta

from sqlalchemy import select

from mailroom_web.models import Mailbox, Message, utcnow
from .helpers import first, first_id, rows, the  # noqa: F401


def seed(site, email, username):
    c = site.login(email)
    site.add_mailbox(c, username=username, label=f"box-{username}")
    with site.factory() as db:
        mb = the(db, Mailbox, username=username)
        db.add(Message(user_id=mb.user_id, mailbox_id=mb.id, direction="inbox", uid=1,
                       from_addr="friend@x.org", subject=f"secret-subject-{username}",
                       date=utcnow() - timedelta(days=1), thread_id="t1"))
        db.commit()
        return c, mb.id, mb.user_id


def test_user_b_cannot_touch_user_a_mailboxes_by_guessing_ids(site):
    ca, a_id, _ = seed(site, "a@example.com", "a@a.org")
    cb, b_id, _ = seed(site, "b@example.com", "b@b.org")
    assert a_id != b_id

    assert cb.get(f"/mailboxes/{a_id}/edit").status_code == 404
    form = dict(label="hacked", imap_host="evil.org", imap_port="993",
                username="evil", password="evil", smtp_host="", smtp_port="587")
    assert site.post(cb, f"/mailboxes/{a_id}", form).status_code == 404
    assert site.post(cb, f"/mailboxes/{a_id}/delete").status_code == 404
    assert site.post(cb, f"/mailboxes/{a_id}/sync").status_code == 404
    site.tested.clear()
    r = site.post(cb, "/mailboxes/test", dict(mailbox_id=str(a_id), imap_host="evil.org",
                                               username="evil", password=""))
    assert r.status_code == 404 and site.tested == []     # never decrypted A's password

    with site.factory() as db:
        a = db.get(Mailbox, a_id)
        assert a is not None and a.label == "box-a@a.org" and a.imap_host == "imap.example.com"
        a.sync_requested = False; db.commit()
    site.post(cb, f"/mailboxes/{a_id}/sync")
    with site.factory() as db:
        assert db.get(Mailbox, a_id).sync_requested is False


def test_lists_and_digest_show_only_own_data(site):
    ca, *_ = seed(site, "a@example.com", "a@a.org")
    cb, *_ = seed(site, "b@example.com", "b@b.org")
    page = cb.get("/settings?page=mailboxes").text
    assert "box-b@b.org" in page and "box-a@a.org" not in page
    pile = cb.get("/").text                      # a person's mail waiting on you (20 Dec 2026: Needs you, not People)
    assert "secret-subject-b@b.org" in pile and "secret-subject-a@a.org" not in pile
    assert "secret-subject-a@a.org" not in cb.get("/").text


def test_deleting_a_mailbox_only_deletes_own_messages(site):
    ca, a_id, _ = seed(site, "a@example.com", "a@a.org")
    cb, b_id, _ = seed(site, "b@example.com", "b@b.org")
    site.post(cb, f"/mailboxes/{b_id}/delete")
    with site.factory() as db:
        subjects = [m.subject for m in db.scalars(select(Message))]
    assert subjects == ["secret-subject-a@a.org"]


def test_password_encrypted_for_one_owner_only(site):
    seed(site, "a@example.com", "a@a.org")
    _, _, b_user = seed(site, "b@example.com", "b@b.org")
    import pytest
    from mailroom_web.security import DecryptError
    with site.factory() as db:
        a = the(db, Mailbox, username="a@a.org")
        with pytest.raises(DecryptError):
            site.box.decrypt(a.password_enc, b_user)


def test_routes_do_not_query_customer_tables_directly():
    """Customer data goes through TenantScope; app.py must not bypass it."""
    src = pathlib.Path(__file__).parent.parent / "mailroom_web" / "app.py"
    text = src.read_text()
    assert not re.search(r"select\(|\.query\(|\bMailbox\b|\bMessage\b", text)
