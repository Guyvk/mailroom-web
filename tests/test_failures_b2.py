"""b2: a refused Settings save shows the page again with the message on top and what was typed still there."""
import json
import re


def _typed(html):
    m = re.search(r'data-typed="([^"]*)"', html)
    import html as h
    return json.loads(h.unescape(m.group(1))) if m else None


def _open_page(html, page):
    """The settings popup draws every page; the open one is the section without `hidden`."""
    m = re.search(r'<section class="sp-sec" id="spp-%s"[^>]*>' % page, html)
    return bool(m) and " hidden" not in m.group(0)


def test_refused_intake_save_shows_settings_with_message_and_typed_values(site):
    c = site.login("owner@example.com")
    r = site.post(c, "/settings/intake", {"intake_enabled": "yes", "display_name": "", "intro": "Hello there"})
    assert r.status_code == 400
    assert r.headers["content-type"].startswith("text/html")
    assert 'id="view-settings"' in r.text and _open_page(r.text, "form")
    assert 'id="settingsRefused"' in r.text and '{"detail"' not in r.text
    typed = _typed(r.text)
    assert typed["intro"] == ["Hello there"] and "csrf_token" not in typed
    assert r.text.index("settingsRefused") < r.text.index('id="intake_enabled"')       # the message is on top


def test_refused_morning_save_and_board_save(site):
    c = site.login("owner@example.com")
    r = site.post(c, "/settings", {"morning_enabled": "yes", "morning_time": "nonsense", "timezone": "Nowhere/Land"})
    assert r.status_code == 400 and "Pick a time like 08:00" in r.text and _open_page(r.text, "morning")
    assert _typed(r.text)["morning_time"] == ["nonsense"]
    r = site.post(c, "/settings/boards", {"name": ""})
    assert r.status_code in (400, 409) and r.headers["content-type"].startswith("text/html")
    assert 'id="settingsRefused"' in r.text and _open_page(r.text, "pipeline")


def test_typed_secrets_are_not_echoed(site):
    c = site.login("owner@example.com")
    r = site.post(c, "/settings/ai/key", {"provider": "anthropic", "api_key": "sk-secret-value-1234"})
    assert "sk-secret-value-1234" not in r.text


def test_json_callers_keep_json_answers(site):
    c = site.login("owner@example.com")
    r = c.post("/settings/intake", data={"intake_enabled": "yes", "display_name": "", "csrf_token": site.csrf(c)},
               headers={"X-CSRF-Token": site.csrf(c)})
    assert r.status_code == 400 and r.json()["detail"]
    r = c.post("/m/api/boards", data={"name": "", "csrf_token": site.csrf(c)}, headers={"X-CSRF-Token": site.csrf(c)})
    assert r.headers["content-type"].startswith("application/json")
    r = c.post("/api/v1/sync/push", json={})
    assert r.status_code == 401 and r.headers["content-type"].startswith("application/json")


def test_mistyped_delete_shows_the_page_again_and_deletes_nothing(site):
    c = site.login("owner@example.com")
    r = site.post(c, "/data/delete", {"confirm": "delet"})
    assert r.status_code == 400 and r.headers["content-type"].startswith("text/html")
    assert "Type the word delete to confirm." in r.text and 'value="delet"' in r.text and '{"detail"' not in r.text
    assert c.get("/settings").status_code == 200       # still signed in, account still there
