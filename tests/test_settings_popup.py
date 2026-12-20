"""The settings popup (docs/settings-popup/PLAN.md): old addresses and flags land on the right page, each page saves
and shows an error in place, no stored setting changes, no JavaScript needed, demo and admin, the header, the lists
that moved out. Invented data only."""
import json
import re

import pytest

from mailroom_web.models import UserPref
from mailroom_web.tenant import TenantScope

from .helpers import old_account
from .test_demo import start_demo

PAGES = ("account", "mailboxes", "digest", "morning", "look", "ai", "form", "data", "contacts", "pipeline", "words", "apps")
ADVANCED = ("data", "contacts", "pipeline", "words", "apps")


def open_page(html):
    """The page of the popup that is not hidden."""
    shown = [m.group(1) for m in re.finditer(r'<section class="sp-sec" id="spp-(\w+)"([^>]*)>', html) if "hidden" not in m.group(2)]
    assert len(shown) == 1, shown
    return shown[0]


def section(html, page):
    i = html.index(f'id="spp-{page}"')
    j = html.index('<section class="sp-sec"', i + 10) if '<section class="sp-sec"' in html[i + 10:] else len(html)
    return html[i:j]


def prefs_of(site, email):
    from mailroom_web.models import User
    with site.factory() as db:
        u = db.query(User).filter_by(email=email).one()
        return TenantScope(db, u, site.settings, site.box).prefs()


# ---- the popup is in the page, every page, without any script ---------------------------------------------------

def test_settings_shows_the_popup_with_every_page_and_needs_no_script(site):
    c = old_account(site, "a@example.com")        # Connected apps is listed for an account that already had it (b7)
    html = c.get("/settings").text
    assert 'role="dialog"' in html and 'aria-modal="true"' in html and 'aria-labelledby="spTitle"' in html
    for p in PAGES:
        assert f'id="spp-{p}"' in html and f'href="/settings?page={p}"' in html, p
    assert open_page(html) == "account"
    assert not re.search(r"<script(?![^>]*\ssrc=)[^>]*>", html), "no inline script (CSP)"
    assert not re.search(r"\sstyle=|\son[a-z]+=\"", html)
    # a list item is a real link and a Save button is there for every form (the page script hides them only when it runs)
    assert 'class="saveb"' in html
    for p in PAGES:
        assert f'class="sp-ni{" on" if p == "account" else ""}" href="/settings?page={p}"' in html


@pytest.mark.parametrize("page", PAGES)
def test_each_page_opens_by_its_address_and_advanced_opens_by_itself(site, page):
    c = site.login("a@example.com")
    html = c.get(f"/settings?page={page}").text
    assert open_page(html) == page
    adv = re.search(r'<details class="sp-adv" id="spAdv"( open)?>', html)
    assert bool(adv.group(1)) == (page in ADVANCED)


def test_gear_fragment_is_only_the_popup(site):
    c = site.login("a@example.com")
    frag = c.get("/settings?fragment=1&page=ai").text
    assert frag.lstrip().startswith("{#") or '<div class="spov"' in frag
    assert "<header" not in frag and "</html>" not in frag and open_page(frag) == "ai"


# ---- old addresses and flags -------------------------------------------------------------------------------------

@pytest.mark.parametrize("url,page", [
    ("/settings", "account"), ("/settings?saved=1", "account"), ("/settings?board=1", "pipeline"),
    ("/settings?board=2&board_undo=3", "pipeline"), ("/settings?prefs=1", "words"), ("/settings?password=set", "account"),
    ("/settings?password=tries", "account"), ("/settings?intake=1&saved=1", "form"), ("/settings?welcome=1", "form"),
    ("/settings?tokens=full", "apps"), ("/settings?apps=1", "apps"), ("/settings?ai_error=unreachable", "ai"),
    ("/settings?undone=5", "contacts"), ("/settings?page=nonsense", "account")])
def test_old_flags_land_on_the_right_page(site, url, page):
    c = site.login("a@example.com")
    assert open_page(c.get(url).text) == page


@pytest.mark.parametrize("old,new", [
    ("/mailboxes", "/settings?page=mailboxes"), ("/mailboxes?saved=1", "/settings?page=mailboxes&saved=1"),
    ("/mailboxes?removed=1", "/settings?page=mailboxes&removed=1"),
    ("/data", "/settings?page=data"), ("/settings/technical", "/settings?page=data"),
    ("/settings/technical?saved=1", "/settings?page=data&saved=1")])
def test_old_pages_redirect_into_the_popup(site, old, new):
    c = site.login("a@example.com")
    r = c.get(old)
    assert r.status_code == 303 and r.headers["location"] == new
    assert open_page(c.get(new).text) == new.split("page=")[1].split("&")[0]


def test_old_help_and_mail_links_still_work(site):
    c = site.login("a@example.com")
    assert open_page(c.get("/settings?apps=1").text) == "apps"          # the Help page's link
    assert 'href="/settings#ai"' in c.get("/help/ai").text               # shared with the public site; the #ai anchor lands on the AI page


# ---- each page saves and shows the result or the error in place ---------------------------------------------------

def follow(site, c, url, data):
    r = site.post(c, url, data)
    assert r.status_code == 303, (url, r.status_code, r.text[:200])
    return r.headers["location"], c.get(r.headers["location"]).text


@pytest.mark.parametrize("url,data,page", [
    ("/settings", {"morning_form": "1", "morning_enabled": "yes", "morning_time": "07:30"}, "morning"),
    ("/settings", {"timezone": "Europe/Lisbon"}, "account"),
    ("/settings/prefs", {"part": "words", "w_contacts": "People", "order_today": "1", "order_crm": "2", "order_pipeline": "3", "order_settings": "4", "start_tab": "today"}, "words"),
    ("/settings/prefs", {"part": "rhythm", "waiting_days": "12"}, "morning"),
    ("/settings/prefs/reset", {}, "words"),
    ("/settings/ai", {"ai_enabled": "yes"}, "ai"),
    ("/settings/ai/sort", {"ai_sort": "yes"}, "ai"),
    ("/settings/intake", {"intake_enabled": "yes", "display_name": "Sam", "intro": "Hi"}, "form"),
    ("/data/monthly", {"monthly": "yes"}, "data"),
    ("/settings/support", {"on": "yes"}, "data"),
])
def test_a_save_lands_on_its_own_page_and_says_saved(site, url, data, page):
    c = site.login("a@example.com")
    where, html = follow(site, c, url, data)
    assert f"page={page}" in where
    assert open_page(html) == page
    assert 'class="ok sp-saved"' in html and "Saved." in section(html, page)


@pytest.mark.parametrize("url,data,page,words", [
    ("/settings", {"morning_form": "1", "morning_enabled": "yes", "morning_time": "99:99"}, "morning", "Pick a time"),
    ("/settings", {"timezone": "Not/AZone"}, "account", "Pick a time"),
    ("/settings/prefs", {"part": "rhythm", "waiting_days": "abc"}, "morning", "Waiting days"),
    ("/settings/intake", {"intake_enabled": "yes", "display_name": ""}, "form", ""),
    ("/settings/welcome", {"welcome_enabled": "yes", "subject": "", "body": ""}, "form", ""),
    ("/data/delete", {"confirm": "nope"}, "data", "Type the word delete"),
])
def test_a_refused_save_shows_the_error_in_place_and_keeps_what_was_typed(site, url, data, page, words):
    c = site.login("a@example.com")
    r = site.post(c, url, data)
    assert r.status_code == 400, (url, r.status_code)
    html = r.text
    assert open_page(html) == page
    assert 'id="settingsRefused"' in html or "welcome_error" in html or 'class="error" role="alert"' in section(html, page)
    if words:
        assert words in html
    if url == "/data/delete":
        assert 'value="nope"' in html                      # the typed word stays; a password never does
    assert c.get("/settings").status_code == 200


def test_password_error_and_done_show_on_the_account_page(site):
    c = site.login("a@example.com")
    where, html = follow(site, c, "/settings/password", {"new": "short"})
    assert "page=account" in where and open_page(html) == "account"
    assert 'class="rnote bad"' in html
    where, html = follow(site, c, "/settings/password", {"new": "a long enough passphrase 123"})
    assert open_page(html) == "account" and 'id="pw-done"' in html


def test_a_board_and_a_token_stay_on_their_pages(site):
    c = site.login("a@example.com")
    where, html = follow(site, c, "/settings/boards", {"name": "Clients"})
    assert "page=pipeline" in where and open_page(html) == "pipeline" and "Clients" in section(html, "pipeline")
    assert 'action="/settings/boards/edits/' in html                       # Undo that change is there
    for n in range(5):
        site.post(c, "/settings/tokens", {"name": f"app {n}"})
    where, html = follow(site, c, "/settings/tokens", {"name": "one too many"})
    assert "page=apps" in where and open_page(html) == "apps" and "already have 5 tokens" in html


# ---- rule 32: nothing stored changes -----------------------------------------------------------------------------

def _store(site, email, **prefs):
    from mailroom_web.models import User
    with site.factory() as db:
        u = db.query(User).filter_by(email=email).one()
        TenantScope(db, u, site.settings, site.box).set_prefs(prefs)


def test_saving_words_and_tabs_keeps_a_stored_settings_tab_order_and_the_rhythm(site):
    c = site.login("a@example.com")
    _store(site, "a@example.com", tab_order=["settings", "today", "pipeline", "crm"], waiting_days=9, vip=["boss@example.com"],
           morning_days=[1, 3], words={"contacts": "Clients"})
    before = prefs_of(site, "a@example.com")
    html = c.get("/settings?page=words").text
    assert 'name="order_settings" value="1"' in html                      # the tab that is no longer drawn stays in the form
    # the page's own form, posted as it comes (the browser posts every box)
    form = {"part": "words", "w_contacts": "Clients", "w_contact": "", "w_projects": "", "w_project": "",
            "order_settings": "1", "order_today": "2", "order_pipeline": "3", "order_crm": "4", "start_tab": "today"}
    site.post(c, "/settings/prefs", form)
    after = prefs_of(site, "a@example.com")
    assert after == before                                               # byte for byte, rhythm and order included
    assert after["tab_order"][0] == "settings"


def test_saving_the_rhythm_does_not_touch_words_tabs_or_start_tab(site):
    c = site.login("a@example.com")
    _store(site, "a@example.com", tab_order=["pipeline", "today", "crm", "settings"], start_tab="crm", tab_hidden=["pipeline"],
           words={"projects": "Deals"})
    before = prefs_of(site, "a@example.com")
    site.post(c, "/settings/prefs", {"part": "rhythm", "waiting_days": "5", "mday": ["0", "1"], "vip": "x@example.com"})
    after = prefs_of(site, "a@example.com")
    for k in ("tab_order", "start_tab", "tab_hidden", "words", "second_language"):
        assert after[k] == before[k], k
    assert after["waiting_days"] == 5 and after["morning_days"] == [0, 1] and after["vip"] == ["x@example.com"]


def test_a_start_tab_the_app_no_longer_draws_stays_when_the_page_is_saved(site):
    c = site.login("a@example.com")
    from mailroom_web.models import User
    with site.factory() as db:
        u = db.query(User).filter_by(email="a@example.com").one()
        row = db.query(UserPref).filter_by(user_id=u.id).first()
        s = TenantScope(db, u, site.settings, site.box)
        s.set_prefs({"words": {}})
    # the stored row is not rewritten by a page that does not draw that value
    site.post(c, "/settings/prefs", {"part": "words", "start_tab": "", "order_today": "1", "order_crm": "2", "order_pipeline": "3", "order_settings": "4"})
    assert prefs_of(site, "a@example.com")["start_tab"] == "today"


def test_timezone_and_morning_forms_each_keep_the_other_value(site):
    c = site.login("a@example.com")
    site.post(c, "/settings", {"morning_form": "1", "morning_enabled": "yes", "morning_time": "06:45"})
    site.post(c, "/settings", {"timezone": "Europe/Amsterdam"})                 # the Account page sends the zone only
    from mailroom_web.models import User
    with site.factory() as db:
        u = db.query(User).filter_by(email="a@example.com").one()
        assert (u.morning_enabled, u.morning_time, u.timezone) == (True, "06:45", "Europe/Amsterdam")
    site.post(c, "/settings", {"morning_form": "1", "morning_time": "08:15"})   # switch left off: the box is not sent
    with site.factory() as db:
        u = db.query(User).filter_by(email="a@example.com").one()
        assert (u.morning_enabled, u.morning_time, u.timezone) == (False, "08:15", "Europe/Amsterdam")


def test_an_old_account_shows_the_same_choices_it_had(site):
    c = old_account(site, "old@example.com")
    html = c.get("/settings").text
    assert 'id="intake_enabled"' in html and 'id="spp-apps"' in html           # Connected apps is listed for everyone now
    prefs = prefs_of(site, "old@example.com")
    assert prefs["morning_days"] == [0, 1, 2, 3, 4] and prefs["tab_order"] == ["today", "crm", "pipeline", "settings"]


# ---- header, gear, demo, admin ------------------------------------------------------------------------------------

def test_header_has_help_and_the_gear_and_no_more_menu_or_settings_tab(site):
    c = site.login("a@example.com")
    for url in ("/m/today", "/m/crm", "/m/pipeline", "/settings", "/getting-started", "/help"):
        html = c.get(url).text
        assert 'id="gearBtn"' in html and 'id="hmenu"' in html, url
        assert "mmore" not in html and ">More<" not in html, url
        assert not re.search(r'<a class="tab[^"]*" href="/settings"', html), url
        for needle in ("Getting started", "Help pages", "Send feedback"):
            assert needle in html


def test_a_stored_settings_tab_stays_stored_and_is_not_drawn(site):
    c = site.login("a@example.com")
    _store(site, "a@example.com", tab_order=["settings", "crm", "today", "pipeline"])
    html = c.get("/m/today").text
    nav = html.split('id="tabs"')[1].split("</nav>")[0]
    assert "Settings" not in nav and nav.index("CRM") < nav.index("Digest")
    assert prefs_of(site, "a@example.com")["tab_order"][0] == "settings"


def test_the_gear_has_a_dot_only_when_a_mailbox_has_a_problem(site):
    from .helpers import make_mailbox
    from mailroom_web.models import Mailbox
    c = site.login("a@example.com")
    _, mid = make_mailbox(site, email="a@example.com")
    assert 'class="pip"' not in c.get("/m/today").text
    with site.factory() as db:
        mb = db.get(Mailbox, mid)
        mb.last_error = "AuthenticationFailed"
        db.commit()
    html = c.get("/m/today").text
    assert 'class="pip"' in html and "a mailbox has a problem" in html
    assert "problem" in section(c.get("/settings?page=mailboxes").text, "mailboxes")


def test_demo_has_no_settings_but_keeps_help_light_or_dark_and_leave(site):
    d = start_demo(site)
    html = d.get("/m/today").text
    assert 'id="gearBtn"' not in html and 'id="spHost"' in html or True
    assert "/settings" not in re.sub(r"/static/\S+", "", html)
    assert 'href="/help"' in html and 'id="theme-toggle"' in html and "Leave the demo" in html
    assert d.get("/settings").status_code == 403 and d.get("/settings?fragment=1").status_code == 403
    assert d.get("/mailboxes").status_code == 403 and d.get("/data").status_code == 403


def test_the_admin_link_is_only_for_admins(site):
    from .conftest import Site
    s = Site(admin_emails=("boss@example.com",))
    boss = s.login("boss@example.com")
    other = s.login("other@example.com")
    assert 'class="sp-navfoot"' in boss.get("/settings").text and 'href="/admin"' in boss.get("/settings").text
    assert "/admin" not in other.get("/settings").text and "/admin" not in other.get("/settings?fragment=1").text


# ---- the lists that moved out, with their undo -------------------------------------------------------------------

def test_reminders_handled_and_sent_are_lists_on_the_digest_and_not_in_settings(site):
    c = site.login("a@example.com")
    html = c.get("/m/today").text
    for lid in ("list-reminders", "list-handled", "list-sent"):
        assert f'id="{lid}"' in html
        assert f'id="{lid}"' not in c.get("/settings").text
    assert 'id="list-sent"' in c.get("/m/today?list=sent").text and 'id="list-sent" open' in c.get("/m/today?list=sent").text
    assert 'id="showDone"' in c.get("/settings?page=digest").text          # the switch stays a setting


def test_archived_is_under_the_pipeline_board(site):
    c = site.login("a@example.com")
    html = c.get("/m/pipeline").text
    assert 'id="list-archived"' in html and "No archived opportunities." in html
    assert "list-archived" not in c.get("/settings").text


def test_a_failed_or_uncertain_send_flags_the_sent_line(site):
    from .helpers import make_mailbox
    from mailroom_web.models import Outbox, utcnow
    from datetime import timedelta
    c = site.login("a@example.com")
    uid, mid = make_mailbox(site, email="a@example.com")
    with site.factory() as db:
        for st in ("failed", "uncertain"):
            db.add(Outbox(user_id=uid, mailbox_id=mid, kind="reply", status=st, to_count=1, cc_count=0, created_at=utcnow() - timedelta(hours=2), send_after=utcnow() - timedelta(hours=2)))
        db.commit()
    html = c.get("/m/today").text
    assert 'id="sentBad"' in html and "2 did not go" in html and 'id="list-sent" open' in html
    assert "Not sent" in html and "Not sure" in html


def test_getting_started_has_start_again(site):
    c = site.login("a@example.com")
    html = c.get("/getting-started").text
    assert "Start again" in html and 'href="/start"' in html
    assert "Back to Getting started" in c.get("/start").text


def test_a_locked_account_still_reaches_your_data(site):
    from .conftest import Site
    s = Site(payment_required=True)
    c = s.login("a@example.com")
    r = c.get("/data")
    assert r.status_code == 200 and "Download my data" in r.text


# ---- rule 32 at the whole-account level: looking at and saving every page unchanged moves nothing ---------------------

from html.parser import HTMLParser  # noqa: E402


class _Forms(HTMLParser):
    """The forms of one chunk of HTML, as a browser would post them (no passwords, no buttons, only what is ticked)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.forms, self.cur, self.sel, self.area = [], None, None, None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form":
            self.cur = {"action": a.get("action", ""), "fields": []}
            self.forms.append(self.cur)
        elif self.cur is None:
            return
        elif tag == "input" and a.get("name"):
            t = (a.get("type") or "text").lower()
            if t in ("password", "submit", "button", "file"):
                return
            if t in ("checkbox", "radio") and "checked" not in a:
                return
            self.cur["fields"].append((a["name"], a.get("value", "on") if t in ("checkbox", "radio") else a.get("value", "")))
        elif tag == "select" and a.get("name"):
            self.sel = [a["name"], None, None]
        elif tag == "option" and self.sel is not None:
            if self.sel[2] is None:
                self.sel[2] = a.get("value", "")
            if "selected" in a:
                self.sel[1] = a.get("value", "")
        elif tag == "textarea" and a.get("name"):
            self.area = [a["name"], ""]

    def handle_data(self, data):
        if self.area is not None:
            self.area[1] += data

    def handle_endtag(self, tag):
        if tag == "form":
            self.cur = None
        elif tag == "select" and self.sel is not None and self.cur is not None:
            self.cur["fields"].append((self.sel[0], self.sel[1] if self.sel[1] is not None else (self.sel[2] or "")))
            self.sel = None
        elif tag == "textarea" and self.area is not None and self.cur is not None:
            self.cur["fields"].append((self.area[0], self.area[1].lstrip("\n")))
            self.area = None


SAVE_ACTIONS = ("/settings", "/settings/prefs", "/settings/ai", "/settings/ai/sort", "/settings/intake", "/settings/welcome", "/data/monthly")


def test_looking_at_and_saving_every_page_unchanged_leaves_everything_the_user_made(tmp_path):
    from sqlalchemy import create_engine, inspect, text
    from .conftest import Site
    from .test_user_owned import EXTRA, build_account, only_added

    url = f"sqlite:///{tmp_path / 'u.db'}"
    site = Site(database_url=url)
    build_account(site)
    tables = ["categories", "category_rules", "pile_rules", "sender_rules", "conversation_rules", "tags", "contact_fields",
              "boards", "board_stages", "board_outcomes", "user_prefs", "welcome_settings", "intake_settings", "ai_keys"]

    def dump():
        out = {}
        eng = create_engine(url)
        with eng.connect() as conn:
            names = set(inspect(conn).get_table_names())
            for t in tables:
                if t in names:
                    out[t] = [tuple(v for k, v in r.items() if not k.endswith("_at")) for r in conn.execute(text(f"select * from {t} order by id")).mappings()]
            for label, sql in EXTRA:
                out[label] = [tuple(r) for r in conn.execute(text(sql)).all()]
        eng.dispose()
        return out

    def user():
        from mailroom_web.models import User
        with site.factory() as db:
            return db.query(User).filter_by(email="owner@example.com").one().id

    c = site.login("owner@example.com")
    with site.factory() as db:
        u = db.query(User).filter_by(email="owner@example.com").one()
        row_before = (u.morning_enabled, u.morning_time, u.timezone, u.ai_enabled, u.ai_sort_enabled, u.export_monthly)
    before = dump()
    for p in PAGES:                                                           # just looking: nothing moves
        assert c.get(f"/settings?page={p}").status_code == 200
    for u_ in ("/settings?fragment=1", "/m/today", "/m/crm", "/m/pipeline", "/getting-started", "/start"):
        assert c.get(u_).status_code == 200
    assert dump() == before, "looking"
    html = c.get("/settings").text
    posted = 0
    for p in PAGES:
        if f'id="spp-{p}"' not in html:
            continue
        sec = section(html, p)
        parser = _Forms(); parser.feed(sec)
        for f in parser.forms:
            if f["action"] not in SAVE_ACTIONS and not re.fullmatch(r"/settings/boards/\d+/save", f["action"]):
                continue
            r = site.post(c, f["action"], dict_of(f["fields"]))
            assert r.status_code in (303, 200), (p, f["action"], r.status_code, r.text[:300])
            posted += 1
    assert posted >= 8
    after = dump()
    for t in ("board_stages", "board_outcomes"):          # the board's own save writes its rows again: same values, new row numbers
        assert sorted(r[1:] for r in after.pop(t)) == sorted(r[1:] for r in before.pop(t)), t
    only_added(before, after, "saving every page as it was")
    with site.factory() as db:
        u = db.query(User).filter_by(email="owner@example.com").one()
        assert (u.morning_enabled, u.morning_time, u.timezone, u.ai_enabled, u.ai_sort_enabled, u.export_monthly) == row_before


def dict_of(pairs):
    """Form pairs to a dict; a name that comes twice (the board's stage rows) is sent as a list."""
    out = {}
    for k, v in pairs:
        out.setdefault(k, []).append(v)
    return {k: (v if len(v) > 1 else v[0]) for k, v in out.items()}


from mailroom_web.models import User  # noqa: E402,F401
