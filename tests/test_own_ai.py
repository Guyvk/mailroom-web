"""Slice 61: bring your own AI. Fake providers only, nothing touches the network."""
import io
import json
import logging
import re
import socket
import zipfile

import pytest
from sqlalchemy import select

from mailroom_web import ai as ai_mod, rotate
from mailroom_web.ai import AiError, ProviderHttpError
from mailroom_web.models import AiKey, Mailbox, Message, User
from mailroom_web.security import SecretBox

from .conftest import Site, SECRET, d
from .fakeimap import FakeServer, make_raw
from .test_store_less import run

ME = "me@example.com"
BODY = ("Hi, my IBAN NL91 ABNA 0417 1643 00 and account 12345678 are on file. "
        "Can you send the offer by Friday? Details https://x.example/r?ref=abc123xyz")
KEY = "sk-ant-SECRETKEYVALUE-wxyz"
OKEY = "sk-proj-OPENAIKEYVALUE-9876"


class FakeProviders:
    """http(method, url, headers, payload): both providers' /v1/models and their draft calls."""

    def __init__(self):
        self.calls, self.fail = [], None

    def __call__(self, method, url, headers, payload=None):
        self.calls.append((method, url, headers, payload))
        if self.fail is not None:
            raise self.fail
        if url.startswith("https://api.anthropic.com/v1/models"):
            assert headers["x-api-key"]
            return {"data": [{"id": "claude-sonnet-5-5"}, {"id": "claude-haiku-5"}]}
        if url == "https://api.openai.com/v1/models":
            return {"data": [{"id": "gpt-5"}, {"id": "text-embedding-3-small"}, {"id": "whisper-1"}, {"id": "gpt-5-mini"}]}
        if url == "https://api.anthropic.com/v1/messages":
            return {"content": [{"type": "text", "text": "Thanks, I will send it Friday."}]}
        if url == "https://api.openai.com/v1/chat/completions":
            return {"choices": [{"message": {"content": "Thanks, I will send it Friday."}}]}
        raise AssertionError(url)

    def drafts(self):
        return [c for c in self.calls if c[0] == "POST"]


class FakeAi:
    def __init__(self):
        self.calls = []

    def draft(self, subject, text):
        self.calls.append((subject, text))
        return "MAILROOM DRAFT"


def setup(mailroom=True, limit=100, email="a@example.com", http=None, turn_on=True):
    http = http or FakeProviders()
    mr = FakeAi() if mailroom else None
    site = Site(ai=mr, own_ai_http=http, ai_monthly_limit=limit)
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
    return site, c, mid, http, mr


def save_key(site, c, provider="anthropic", key=KEY):
    return site.post(c, "/settings/ai/key", {"provider": provider, "api_key": key})


def draft(site, c, mid):
    return site.post(c, f"/messages/{mid}/reply/ai-draft")


def row(site):
    with site.factory() as db:
        return db.scalar(select(AiKey))


def test_save_checks_the_key_with_the_provider_and_keeps_it_encrypted():
    site, c, mid, http, _ = setup()
    r = save_key(site, c)
    assert r.status_code == 303 and "ai_error" not in r.headers["location"]
    assert http.calls[0][0] == "GET" and http.calls[0][1].startswith("https://api.anthropic.com/v1/models")
    k = row(site)
    assert KEY not in k.key_enc and k.key_enc.startswith("v1:") and k.last4 == "wxyz"
    assert SecretBox(SECRET).decrypt(k.key_enc, k.user_id) == KEY
    assert json.loads(k.models_json) == ["claude-haiku-5", "claude-sonnet-5-5"] and k.model == "claude-haiku-5"
    with pytest.raises(Exception):
        SecretBox(SECRET).decrypt(k.key_enc, k.user_id + 1)             # bound to the user


def test_key_is_never_returned_only_last4_is_shown():
    site, c, mid, http, _ = setup()
    save_key(site, c)
    page = c.get("/settings").text
    assert KEY not in page and "SECRETKEYVALUE" not in page and "sk-...wxyz" in page
    assert "claude-sonnet-5-5" in page                                   # the provider's own model list
    r = save_key(site, c, key="x" * 40)
    assert "x" * 40 not in c.get(r.headers["location"]).text


def test_a_bad_key_is_not_stored_and_the_error_is_fixed_wording():
    http = FakeProviders()
    http.fail = ProviderHttpError(401)
    site, c, mid, _, _ = setup(http=http)
    r = save_key(site, c)
    assert "ai_error" in r.headers["location"] and row(site) is None
    page = c.get(r.headers["location"]).text
    assert "did not accept your API key" in page and KEY not in page
    http.fail = RuntimeError(f"boom {KEY}")
    r = save_key(site, c)
    assert KEY not in c.get(r.headers["location"]).text and KEY not in r.headers["location"]
    for junk in ("short", "has space in it 123456789", "line\nbreak-123456789012345"):
        assert "ai_error" in save_key(site, c, key=junk).headers["location"]
    assert "ai_error" in save_key(site, c, provider="evil.example").headers["location"]


def test_model_must_come_from_the_fetched_list():
    site, c, mid, http, _ = setup()
    save_key(site, c)
    r = site.post(c, "/settings/ai/model", {"model": "gpt-made-up"})
    assert "ai_error" in r.headers["location"] and row(site).model == "claude-haiku-5"
    site.post(c, "/settings/ai/model", {"model": "claude-sonnet-5-5"})
    assert row(site).model == "claude-sonnet-5-5"
    with site.factory() as db:                                            # a stale/hand-edited model is refused at use
        db.query(AiKey).update({"model": "not-in-list"})
        db.commit()
    http.calls.clear()
    assert "Pick a model" in draft(site, c, mid).text and not http.drafts()


def test_openai_models_are_filtered_and_drafts_use_chat_completions():
    site, c, mid, http, _ = setup()
    save_key(site, c, "openai", OKEY)
    assert json.loads(row(site).models_json) == ["gpt-5", "gpt-5-mini"]
    http.calls.clear()
    r = draft(site, c, mid)
    assert "Thanks, I will send it Friday." in r.text
    (m, url, headers, payload), = http.drafts()
    assert url == "https://api.openai.com/v1/chat/completions" and headers["authorization"] == f"Bearer {OKEY}"
    assert payload["model"] == "gpt-5-mini" and payload["max_completion_tokens"] >= 4000 and payload["messages"][0]["role"] == "system"


def test_anthropic_draft_uses_messages_api_with_own_key_and_not_mailroom_s():
    site, c, mid, http, mr = setup()
    save_key(site, c)
    http.calls.clear()
    assert "Thanks, I will send it Friday." in draft(site, c, mid).text
    (m, url, headers, payload), = http.drafts()
    assert url == "https://api.anthropic.com/v1/messages" and headers["x-api-key"] == KEY
    assert mr.calls == []


def test_redaction_and_newest_message_only_still_apply_with_own_key():
    site, c, mid, http, _ = setup()
    save_key(site, c)
    http.calls.clear()
    draft(site, c, mid)
    sent = json.dumps(http.drafts()[0][3])
    for secret in ("NL91", "0417", "12345678", "abc123xyz"):
        assert secret not in sent
    assert "Friday" in sent


def test_looks_private_fails_closed_with_own_key():
    http = FakeProviders()
    site = Site(ai=None, own_ai_http=http)
    c = site.login("a@example.com")
    site.add_mailbox(c)
    srv = FakeServer()
    srv.add("INBOX", 1, make_raw("pat@x.org", ME, "Login", "My password is hunter2, please log in.", d(1), "p9@x"), d(1))
    site.imap = srv
    with site.factory() as db:
        mb = db.scalars(select(Mailbox)).first().id
    run(site, mb, srv)
    with site.factory() as db:
        mid = db.scalar(select(Message.id))
    site.post(c, "/settings/ai", {"ai_enabled": "yes"})
    save_key(site, c)
    http.calls.clear()
    assert "will not send it to an AI" in draft(site, c, mid).text
    assert not http.drafts()


def test_still_off_until_switched_on_even_with_a_key():
    site, c, mid, http, _ = setup(turn_on=False)
    save_key(site, c)
    http.calls.clear()
    assert "switched off" in draft(site, c, mid).text and not http.drafts()
    assert "Draft a reply" not in c.get(f"/messages/{mid}/reply").text


def test_own_key_works_without_mailroom_s_key_and_has_no_cap():
    site, c, mid, http, _ = setup(mailroom=False, limit=1)
    assert "not available" in draft(site, c, mid).text
    save_key(site, c)
    assert "Draft a reply" in c.get(f"/messages/{mid}/reply").text
    for _ in range(3):
        assert "Thanks, I will send it Friday." in draft(site, c, mid).text
    with site.factory() as db:
        assert db.scalar(select(User)).ai_count == 0                      # nothing counted
    assert "no monthly limit" in c.get(f"/messages/{mid}/reply").text


def test_mailroom_s_ai_keeps_its_cap_and_choosing_it_stops_own_use():
    site, c, mid, http, mr = setup(limit=1)
    save_key(site, c)
    site.post(c, "/settings/ai", {"ai_enabled": "yes", "ai_source": "mailroom"})
    http.calls.clear()
    assert "MAILROOM DRAFT" in draft(site, c, mid).text and not http.drafts()
    assert "used all 1 AI drafts" in draft(site, c, mid).text
    site.post(c, "/settings/ai", {"ai_enabled": "yes", "ai_source": "own"})
    assert "Thanks, I will send it Friday." in draft(site, c, mid).text
    assert row(site).key_enc                                              # kept while not in use


def test_provider_error_says_their_key_failed_and_never_falls_back():
    site, c, mid, http, mr = setup()
    save_key(site, c)
    http.fail = ProviderHttpError(401)
    t = draft(site, c, mid).text
    assert "did not accept your API key" in t and "did not use its own AI instead" in t
    assert mr.calls == []
    http.fail = RuntimeError(f"down {KEY}")
    t = draft(site, c, mid).text
    assert "could not write a draft with your key" in t and KEY not in t and mr.calls == []
    with site.factory() as db:
        assert db.scalar(select(User)).ai_count == 0


def test_choosing_own_without_a_key_is_refused():
    site, c, mid, http, _ = setup()
    r = site.post(c, "/settings/ai", {"ai_enabled": "yes", "ai_source": "own"})
    assert "ai_error" in r.headers["location"] and row(site) is None


def test_test_button_asks_the_provider_again_and_remove_deletes_the_key():
    site, c, mid, http, _ = setup()
    save_key(site, c)
    http.calls.clear()
    r = site.post(c, "/settings/ai/test")
    assert "ai_error" not in r.headers["location"] and http.calls[0][0] == "GET"
    http.fail = ProviderHttpError(401)
    assert "did not accept" in c.get(site.post(c, "/settings/ai/test").headers["location"]).text
    site.post(c, "/settings/ai/key/remove")
    assert row(site) is None


def test_fixed_hosts_no_user_url_and_private_addresses_refused(monkeypatch):
    assert {v["host"] for v in ai_mod.PROVIDERS.values()} == {"api.anthropic.com", "api.openai.com"}
    http = ai_mod.default_transport(allow_private=False)
    for url in ("https://evil.example/v1/models", "http://api.openai.com/v1/models",
                "https://api.openai.com@evil.example/v1/models", "https://127.0.0.1/v1/models"):
        with pytest.raises(ValueError):
            http("GET", url, {}, None)
    opened = []
    monkeypatch.setattr("urllib.request.OpenerDirector.open", lambda *a, **k: opened.append(a))
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("127.0.0.1", 0))])
    with pytest.raises(Exception) as e:
        http("GET", "https://api.openai.com/v1/models", {}, None)
    assert "private network" in str(e.value) and not opened
    # a form field cannot choose the address
    site, c, mid, fake, _ = setup()
    save_key(site, c)
    r = site.post(c, "/settings/ai/key", {"provider": "openai", "api_key": OKEY, "base_url": "https://evil.example"})
    assert all("evil.example" not in call[1] for call in fake.calls)


def test_logs_never_hold_the_key_or_the_message(caplog):
    http = FakeProviders()
    site, c, mid, http, _ = setup(http=http)
    caplog.set_level(logging.DEBUG)
    save_key(site, c)
    draft(site, c, mid)
    http.fail = RuntimeError(f"boom {KEY}")
    draft(site, c, mid)
    save_key(site, c)
    c.get("/settings")
    text = "\n".join(r.getMessage() for r in caplog.records)
    for s in (KEY, "SECRETKEYVALUE", "12345678", "Friday", "Thanks, I will", "pat@x.org"):
        assert s not in text


def test_another_users_key_is_not_usable_and_not_visible():
    site, ca, mid, http, _ = setup()
    save_key(site, ca)
    cb = site.login("b@example.com")
    assert "wxyz" not in cb.get("/settings").text
    http.calls.clear()
    assert site.post(cb, "/settings/ai/test").status_code == 404
    assert site.post(cb, "/settings/ai/model", {"model": "claude-haiku-5"}).status_code == 404
    site.post(cb, "/settings/ai/key/remove")                              # removes only B's own (nothing)
    assert row(site) is not None and not http.calls
    assert cb.post(f"/messages/{mid}/reply/ai-draft", data={"csrf_token": site.csrf(cb)}).status_code == 404
    with site.factory() as db:                                            # a key row moved to another user cannot be opened
        k = db.scalar(select(AiKey))
        owner = k.user_id
        with pytest.raises(Exception):
            SecretBox(SECRET).decrypt(k.key_enc, owner + 1)


def test_demo_accounts_cannot_set_a_key():
    site = Site(ai=FakeAi(), own_ai_http=FakeProviders(), demo_enabled=True)
    c = site.client()
    c.get("/demo")
    assert site.post(c, "/demo/start").status_code in (302, 303)
    for url, data in (("/settings/ai/key", {"provider": "anthropic", "api_key": KEY}), ("/settings/ai/model", {"model": "x"}),
                      ("/settings/ai/test", {}), ("/settings/ai/key/remove", {}), ("/settings/ai", {"ai_source": "own"})):
        assert site.post(c, url, data).status_code == 403
    assert c.get("/settings").status_code == 403
    with site.factory() as db:
        assert db.scalar(select(AiKey)) is None


def test_rotation_reencrypts_the_own_key_all_or_nothing(tmp_path):
    db_file = tmp_path / "r.db"
    url = f"sqlite:///{db_file}"
    http = FakeProviders()
    site = Site(ai=None, own_ai_http=http, database_url=url)
    c = site.login("a@example.com")
    save_key(site, c)
    new_key = "a-brand-new-secret-key-0123456789"
    assert rotate.rotate(url, site.settings.secret_key, new_key, check_only=True)["unreadable"] == 0
    # wrong old key: nothing changes
    before = row(site).key_enc
    assert rotate.rotate(url, "not-the-old-key-at-all-xxxxxxxx", new_key)["unreadable"] >= 1
    assert row(site).key_enc == before
    rotate.rotate(url, site.settings.secret_key, new_key)
    k = row(site)
    assert k.key_enc != before and SecretBox(new_key).decrypt(k.key_enc, k.user_id) == KEY
    with pytest.raises(Exception):
        SecretBox(site.settings.secret_key).decrypt(k.key_enc, k.user_id)


def test_rotation_stops_if_only_the_own_key_is_unreadable(tmp_path):
    db_file = tmp_path / "r2.db"
    url = f"sqlite:///{db_file}"
    site = Site(ai=None, own_ai_http=FakeProviders(), database_url=url)
    c = site.login("a@example.com")
    save_key(site, c)
    site.add_mailbox(c)
    with site.factory() as db:
        db.query(AiKey).update({"key_enc": "v1:garbage"})
        db.commit()
    mb_before = None
    with site.factory() as db:
        mb_before = db.scalar(select(Mailbox)).password_enc
    out = rotate.rotate(url, site.settings.secret_key, "a-brand-new-secret-key-0123456789")
    assert out["unreadable"] == 1 and out["changed"] == 0
    with site.factory() as db:
        assert db.scalar(select(Mailbox)).password_enc == mb_before


def test_export_never_holds_the_key():
    site, c, mid, http, _ = setup()
    save_key(site, c)
    z = zipfile.ZipFile(io.BytesIO(c.get("/data/export.zip").content))
    everything = b"".join(z.read(n) for n in z.namelist()).decode()
    for s in (KEY, "SECRETKEYVALUE", "wxyz", row(site).key_enc):
        assert s not in everything


def test_delete_everything_removes_the_key():
    site, c, mid, http, _ = setup()
    save_key(site, c)
    site.login("b@example.com")
    cb = site.client()
    assert row(site) is not None
    r = site.post(c, "/data/delete", {"confirm": "Delete"})
    assert r.status_code == 200
    with site.factory() as db:
        assert db.scalar(select(AiKey)) is None


def test_privacy_and_subprocessors_say_own_provider_is_the_users_choice():
    site = Site()
    t = site.client().get("/subprocessors").text
    assert "My own AI" in t and "not a sub-processor" in t
    p = site.client().get("/privacy").text
    assert "Your own AI" in t or "Your own AI" in p
    assert "never fall back" in p


def test_post_routes_need_csrf():
    site = Site(ai=None, own_ai_http=FakeProviders())
    c = site.login("a@example.com")
    for url in ("/settings/ai/key", "/settings/ai/model", "/settings/ai/test", "/settings/ai/key/remove"):
        assert c.post(url, data={}).status_code == 403


def test_ai_error_is_a_fixed_code_and_no_free_text_is_reflected():
    site, c, mid, http, _ = setup()
    r = save_key(site, c, key="x" * 3)
    assert r.headers["location"] == "/settings?page=ai&ai_error=bad_key"
    assert "does not look like an API key" in c.get("/settings?page=ai&ai_error=bad_key").text
    evil = c.get("/settings?page=ai&ai_error=%3Cb%3EPay+us+now%3C%2Fb%3E").text
    assert "Pay us now" not in evil and 'role="alert"' not in evil.split('id="spMain"')[1].split("My own AI")[0].split("Which AI")[0]
    http.fail = ProviderHttpError(429)
    assert save_key(site, c).headers["location"] == "/settings?page=ai&ai_error=rate"
    http.fail = ProviderHttpError(401)
    assert save_key(site, c).headers["location"] == "/settings?page=ai&ai_error=key_rejected"


def test_label_shows_the_real_monthly_limit_even_with_own_key():
    site, c, mid, http, _ = setup(limit=77)
    save_key(site, c)
    page = c.get("/settings").text
    assert "Mailroom's AI (77 drafts a month" in page and "(0 drafts" not in page
    assert "written this month" not in page


def test_key_checks_and_own_drafts_are_rate_limited_per_user():
    site, c, mid, http, _ = setup()
    for _ in range(10):
        assert "ai_error" not in save_key(site, c).headers["location"]
    n = len(http.calls)
    assert save_key(site, c).headers["location"] == "/settings?page=ai&ai_error=slow_down"
    assert site.post(c, "/settings/ai/test").headers["location"] == "/settings?page=ai&ai_error=slow_down"
    assert len(http.calls) == n                                           # no provider call when throttled
    cb = site.login("b@example.com")
    assert "ai_error" not in save_key(site, cb).headers["location"]       # per user
    site2, c2, mid2, http2, _ = setup()
    save_key(site2, c2)
    http2.calls.clear()
    texts = [draft(site2, c2, mid2).text for _ in range(22)]
    assert len(http2.drafts()) == 20 and "Too many tries" in texts[-1]


def test_invalid_source_applies_nothing():
    site, c, mid, http, _ = setup(turn_on=False)
    r = site.post(c, "/settings/ai", {"ai_enabled": "yes", "ai_source": "own"})
    assert r.headers["location"] == "/settings?page=ai&ai_error=no_key"
    with site.factory() as db:
        assert db.scalar(select(User)).ai_enabled is False


def test_default_model_is_a_preferred_one_or_the_user_must_pick():
    assert ai_mod.default_model("anthropic", ["claude-opus-9", "claude-haiku-5-20270101", "claude-haiku-5-20260101"]) == "claude-haiku-5-20270101"
    assert ai_mod.default_model("anthropic", ["claude-a", "claude-b"]) == ""
    site, c, mid, http, _ = setup()
    orig = http.__call__
    def odd(method, url, headers, payload=None):
        if url.startswith("https://api.anthropic.com/v1/models"):
            return {"data": [{"id": "claude-aaa"}, {"id": "claude-zzz"}]}
        return orig(method, url, headers, payload)
    site2, c2, mid2, _, _ = setup(http=odd)
    save_key(site2, c2)
    assert row(site2).model == ""
    assert "Pick a model" in draft(site2, c2, mid2).text
    assert "Pick a model" in c2.get("/settings").text
    site2.post(c2, "/settings/ai/test")
    assert row(site2).model == ""                                         # Test never picks alphabetical-first


def test_openai_list_drops_pro_and_other_non_chat_ids_and_long_ids():
    class P(FakeProviders):
        def __call__(self, method, url, headers, payload=None):
            if url == "https://api.openai.com/v1/models":
                return {"data": [{"id": i} for i in ("gpt-5", "gpt-5-pro", "o3-deep-research", "gpt-4o-audio-preview",
                                                     "gpt-5-codex", "gpt-4o-mini", "gpt-" + "x" * 120)]}
            return super().__call__(method, url, headers, payload)
    site, c, mid, http, _ = setup(http=P())
    save_key(site, c, "openai", OKEY)
    assert json.loads(row(site).models_json) == ["gpt-4o-mini", "gpt-5"]
    assert row(site).model == "gpt-4o-mini"
    p = ai_mod.OpenAIProvider("k", "gpt-4o-mini", http=http)._chat_payload("x")
    assert p["max_completion_tokens"] == 700
    assert ai_mod.OpenAIProvider("k", "o3", http=http)._chat_payload("x")["max_completion_tokens"] >= 4000
