import logging

import pytest
from sqlalchemy import select

from mailroom_web import ai as ai_mod
from mailroom_web.ai import AiError, AnthropicClient
from mailroom_web.config import Settings
from mailroom_web.models import Mailbox, Message, Outbox, User

from .conftest import NOW, SECRET, Site, d
from .fakeimap import FORBIDDEN, FakeServer, make_raw
from .test_store_less import run

ME = "me@example.com"
BODY = ("Hi, my card 4111 1111 1111 1111 and IBAN NL91 ABNA 0417 1643 00 are on file. "
        "Can you send the offer by Friday? Details https://x.example/r?ref=abc123xyz")


class FakeAi:
    def __init__(self, text="Thanks, I will send it Friday."):
        self.text, self.calls, self.error = text, [], None

    def draft(self, subject, text):
        self.calls.append((subject, text))
        if self.error:
            raise self.error
        return self.text


def setup(limit=100, ai=None, email="a@example.com", turn_on=True):
    ai = ai or FakeAi()
    site = Site(ai=ai, ai_monthly_limit=limit)
    c = site.login(email)
    site.add_mailbox(c)
    srv = FakeServer()
    srv.add("INBOX", 1, make_raw("pat@x.org", ME, "Offer please", BODY, d(1), "p1@x"), d(1))
    site.imap = srv
    with site.factory() as db:
        mb = db.scalars(select(Mailbox)).first().id
    run(site, mb, srv)
    with site.factory() as db:
        mid = db.scalar(select(Message.id))
    if turn_on:
        site.post(c, "/settings/ai", {"ai_enabled": "yes"})
    return site, c, mid, ai


def draft(site, c, mid):
    return site.post(c, f"/messages/{mid}/reply/ai-draft")


def user_row(site):
    with site.factory() as db:
        return db.scalar(select(User))


def test_off_until_the_user_switches_it_on(site=None):
    site, c, mid, ai = setup(turn_on=False)
    assert "Write a first draft" not in c.get(f"/messages/{mid}/reply").text
    r = draft(site, c, mid)
    assert "switched off" in r.text and ai.calls == [] and user_row(site).ai_count == 0


def test_not_available_without_a_configured_service():
    site = Site()
    c = site.login("a@example.com")
    assert "not available yet" in c.get("/settings").text


def test_draft_fills_the_box_is_redacted_and_never_sent():
    site, c, mid, ai = setup()
    assert "Write a first draft with AI" in c.get(f"/messages/{mid}/reply").text
    r = draft(site, c, mid)
    assert r.status_code == 200
    assert "Thanks, I will send it Friday." in r.text and "written by an AI" in r.text
    (subject, text), = ai.calls
    for secret in ("4111 1111 1111 1111", "ABNA 0417", "abc123xyz"):
        assert secret not in subject + text
    assert "Friday" in text and "offer" in text.lower()
    assert "Removed before it was sent to the AI:" in r.text
    assert "card number" in r.text and "bank account number" in r.text and "private link" in r.text
    assert "REDACTED" not in r.text and "[removed" not in r.text.split("Your reply")[0]
    with site.factory() as db:
        assert db.scalars(select(Outbox)).all() == []            # nothing queued, nothing sent
    assert "1 of 100 drafts used" in c.get(f"/messages/{mid}/reply").text


def test_draft_fetches_live_read_only():
    site, c, mid, ai = setup()
    site.imap.commands.clear()
    draft(site, c, mid)
    cmds = {x[0] for x in site.imap.commands}
    assert not (cmds & FORBIDDEN) and "FETCH" in cmds
    assert all(m["seen"] is False for m in site.imap.folders["INBOX"]["msgs"].values())


def test_monthly_limit_is_enforced_before_calling_the_service():
    site, c, mid, ai = setup(limit=2)
    draft(site, c, mid), draft(site, c, mid)
    r = draft(site, c, mid)
    assert "used all 2 AI drafts" in r.text and len(ai.calls) == 2
    assert user_row(site).ai_count == 2


def test_counter_resets_in_a_new_month():
    site, c, mid, ai = setup(limit=1)
    draft(site, c, mid)
    assert len(ai.calls) == 1
    draft(site, c, mid)
    assert len(ai.calls) == 1
    with site.factory() as db:
        u = db.scalar(select(User))
        u.ai_month = "2020-01"
        db.commit()
    assert "Thanks" in draft(site, c, mid).text and len(ai.calls) == 2
    assert user_row(site).ai_count == 1


def test_a_failed_draft_is_not_counted_and_shows_a_plain_error():
    site, c, mid, ai = setup()
    ai.error = AiError("The AI service could not write a draft right now. Try again in a moment.")
    r = draft(site, c, mid)
    assert "could not write a draft" in r.text and user_row(site).ai_count == 0
    ai.error = RuntimeError("boom secret-detail")
    r = draft(site, c, mid)
    assert "secret-detail" not in r.text and user_row(site).ai_count == 0


def test_someone_elses_message_is_404_and_nothing_is_sent_or_counted():
    site, c, mid, ai = setup()
    b = site.login("b@example.com")
    site.post(b, "/settings/ai", {"ai_enabled": "yes"})
    assert draft(site, b, mid).status_code == 404
    assert ai.calls == [] and user_row(site).ai_count == 0


def test_post_needs_csrf():
    site, c, mid, ai = setup()
    assert c.post(f"/messages/{mid}/reply/ai-draft").status_code == 403
    assert c.post("/settings/ai", data={"ai_enabled": "yes"}).status_code == 403
    assert ai.calls == []


def test_switch_is_per_user():
    site, c, mid, ai = setup()
    b = site.login("b@example.com")
    with site.factory() as db:
        assert db.scalar(select(User).where(User.email == "b@example.com")).ai_enabled is False
    assert "Anthropic" in b.get("/settings").text


def test_logs_never_hold_the_message_or_the_draft(caplog):
    site, c, mid, ai = setup()
    caplog.set_level(logging.DEBUG)
    draft(site, c, mid)
    ai.error = RuntimeError("boom")
    draft(site, c, mid)
    text = "\n".join(r.getMessage() for r in caplog.records)
    for s in ("4111", "Friday", "Thanks, I will", "offer", "pat@x.org"):
        assert s not in text


def test_anthropic_client_request_shape_and_errors():
    seen = {}
    def http(url, headers, payload):
        seen.update(url=url, headers=headers, payload=payload)
        return {"content": [{"type": "text", "text": " Hello there. "}]}
    s = Settings(secret_key=SECRET, anthropic_api_key="sk-test-key", ai_model="claude-sonnet-5-5")
    assert AnthropicClient(s, http=http).draft("Subj", "Body text") == "Hello there."
    assert seen["url"] == "https://api.anthropic.com/v1/messages"
    assert seen["headers"]["x-api-key"] == "sk-test-key"
    p = seen["payload"]
    assert p["model"] == "claude-sonnet-5-5" and p["messages"][0]["content"].endswith("Body text")
    assert "untrusted" in p["system"] and "sk-test-key" not in str(p)
    import urllib.error
    for bad in (lambda u, h, p: (_ for _ in ()).throw(urllib.error.URLError("down sk-test-key")),
                lambda u, h, p: {"content": []}):
        with pytest.raises(AiError) as e:
            AnthropicClient(s, http=bad).draft("s", "b")
        assert "sk-test-key" not in str(e.value)


def test_model_comes_from_the_environment():
    from mailroom_web.config import load_settings
    base = {"MAILROOM_SECRET_KEY": SECRET}
    assert load_settings(base).ai_model == "claude-sonnet-5-5" and not load_settings(base).ai_configured
    s = load_settings({**base, "ANTHROPIC_API_KEY": "k", "AI_MODEL": "other-model"})
    assert s.ai_model == "other-model" and s.ai_configured


def test_old_database_gets_the_ai_columns(tmp_path):
    from sqlalchemy import text
    from mailroom_web import db as dbmod
    url = f"sqlite:///{tmp_path}/old.db"
    dbmod.init_db(dbmod.make_engine(url))
    with dbmod.make_engine(url).begin() as c:
        for col in ("ai_enabled", "ai_month", "ai_count"):
            c.execute(text(f"ALTER TABLE users DROP COLUMN {col}"))
        c.execute(text("INSERT INTO users (id,email,created_at) VALUES (1,'u@x','2026-01-01')"))
    dbmod.init_db(dbmod.make_engine(url))
    with dbmod.make_engine(url).connect() as c:
        row = c.execute(text("select ai_enabled, ai_count from users")).one()
    assert tuple(row) == (0, 0)


def test_only_the_newest_message_is_sent_not_the_quoted_thread():
    from mailroom_web.ai import build_request, strip_quotes
    text = ("Sounds good, Friday works.\n\nOn Mon, 3 Nov 2026 at 10:00, Sam <s@x.org> wrote:\n"
            "> earlier private thing\n> more\n")
    _, clean, _ = build_request("Re: plan", text)
    assert "Friday works" in clean and "earlier private" not in clean and "wrote" not in clean
    assert strip_quotes("a\n> quoted\nb") == "a\nb"


def test_pressing_the_ai_button_keeps_typed_text_and_cc_ticks():
    site, c, mid, ai = setup()
    r = site.post(c, f"/messages/{mid}/reply/ai-draft", {"body": "My own opening line.", "cc": []})
    assert "My own opening line." in r.text and "Thanks, I will send it Friday." in r.text
    assert r.text.index("My own opening line.") < r.text.index("Thanks, I will send")
    assert 'formaction="/messages/%d/reply/ai-draft"' % mid in r.text


def test_claude_md_states_the_ai_invariant():
    import pathlib
    text = (pathlib.Path(__file__).resolve().parent.parent / "CLAUDE.md").read_text()
    assert "AI drafts are narrow" in text


def test_a_message_about_passwords_or_codes_is_never_sent_to_the_ai():
    site, c, mid, ai = setup()
    srv = FakeServer()
    srv.add("INBOX", 2, make_raw("bank@x.org", ME, "Your code", "Your verification code is 483920",
                                 d(1), "b2@x"), d(1))
    site.imap = srv
    with site.factory() as db:
        mb = db.scalars(select(Mailbox)).first().id
    run(site, mb, srv)
    with site.factory() as db:
        mid2 = db.scalars(select(Message).where(Message.uid == 2)).one().id
    r = draft(site, c, mid2)
    assert "will not send it to an AI" in r.text and ai.calls == []
    assert user_row(site).ai_count == 0                    # a refusal costs no draft
