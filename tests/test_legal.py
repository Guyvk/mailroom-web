import pytest

PAGES = {"/privacy": "Privacy", "/terms": "Terms", "/subprocessors": "Sub-processors",
         "/dpa": "Data processing agreement"}


@pytest.mark.parametrize("path,title", PAGES.items())
def test_each_legal_page_is_public_and_marked_as_a_draft(site, path, title):
    r = site.client().get(path)                       # no sign-in needed
    assert r.status_code == 200 and title in r.text
    assert "Draft, not yet reviewed" in r.text
    assert "<script" not in r.text.replace('<script src="/static/', "")      # no inline scripts


def test_privacy_matches_what_the_app_really_does(site):
    t = site.client().get("/privacy").text
    for phrase in ("200 characters", "Never the full text", "12 months", "changes nothing in it",
                   "30 days", "AI drafts", "Names, email addresses", "hash", "unless you switch it off",
                   "technically the operator can see"):
        assert phrase in t
    assert "download everything" not in t and "you asked for" not in t


def test_subprocessors_lists_the_four_kinds_and_anthropic_terms(site):
    t = site.client().get("/subprocessors").text
    for phrase in ("Server host (Switzerland, Infomaniak)", "Transactional mail service", "Stripe", "merchant of record", "Anthropic",
                   "does not train", "30 days", "not limited to the EU"):
        assert phrase in t


def test_terms_hold_the_promised_points(site):
    t = site.client().get("/terms").text
    for phrase in ("press Send", "limited to the price you paid", "5 mailboxes", "12 months", "100 AI drafts",
                   "90 days", "final export"):
        assert phrase in t


def test_footer_links_are_on_every_page_and_signed_in_users_see_the_pages(site):
    c = site.login("a@example.com")
    assert "/privacy" in c.get("/").text and c.get("/terms").status_code == 200
    assert "/dpa" in site.client().get("/login").text


def test_legal_pages_are_get_only(site):
    assert site.client().post("/privacy", data={}).status_code in (403, 405)


def test_numbers_in_the_legal_text_follow_the_settings():
    from .conftest import Site
    site = Site(ai_monthly_limit=7, mailbox_limit=3, backup_days=45, retention_days=730)
    c = site.client()
    assert "3 mailboxes" in c.get("/terms").text and "7 AI drafts" in c.get("/terms").text
    assert "24 months" in c.get("/terms").text and "45 days" in c.get("/privacy").text
    assert "45 days" in c.get("/dpa").text


def test_a_card_number_in_the_subject_stops_the_ai_too():
    import pytest as _p
    from mailroom_web.ai import AiError, build_request
    with _p.raises(AiError):
        build_request("Re: card 4111 1111 1111 1111", "hello there")
