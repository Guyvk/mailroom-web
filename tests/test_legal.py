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
                   "30 days", "AI drafts", "download everything"):
        assert phrase in t


def test_subprocessors_lists_the_four_kinds_and_anthropic_terms(site):
    t = site.client().get("/subprocessors").text
    for phrase in ("Server host (EU)", "Transactional mail service", "Payment provider", "Anthropic",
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
