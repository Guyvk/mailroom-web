"""Slice 57: the "Let's stay in contact" form (invariant 29). Public, token-authenticated, narrow, tenant-scoped."""
import logging
import re
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

from mailroom_web import intake
from mailroom_web.models import IntakeEntry, IntakeSetting, User
from mailroom_web.tenant import TenantScope

GOOD = {"name": "Ada Lovelace", "email": "ada@example.org", "phone": "06 12345678", "country": "NL",
        "company": "Analytical", "role": "Engineer", "note": "Met at the fair", "when": "week", "when_date": ""}


def turn_on(site, email="owner@example.com", name="Guy", intro="Nice to meet you"):
    c = site.login(email)
    r = site.post(c, "/settings/intake", {"intake_enabled": "yes", "display_name": name, "intro": intro})
    assert r.status_code == 303
    with site.factory() as db:
        user = db.scalar(select(User).where(User.email == email))
        link = TenantScope(db, user, site.settings, site.box).intake_state()["link"]
    return c, link.replace("http://testserver", "")


def entries(site):
    with site.factory() as db:
        return list(db.scalars(select(IntakeEntry).order_by(IntakeEntry.id)))


def send(site, path, **over):
    return site.client().post(path, data={**GOOD, **over})   # a guest: no cookie, no csrf token


# --- cleaning ------------------------------------------------------------------------------------------
def test_phone_is_plus_and_digits():
    p = intake.clean_phone
    assert p("06 12345678", "NL") == "+31612345678"          # national 0 dropped
    assert p("+44 20 7946 0958", "NL") == "+442079460958"     # a typed + wins over the picked country
    assert p("0044 20 7946 0958", "NL") == "+442079460958"    # so does 00
    assert p("0612345678", "IT") == "+390612345678"          # Italy keeps its 0
    assert p("", "NL") == ""
    for bad in ("abc", "12", "+0123456789", "1" * 20):
        with pytest.raises(intake.IntakeError):
            p(bad, "NL")
    with pytest.raises(intake.IntakeError):
        p("0612345678", "ZZ")


def test_catch_up_days_are_mondays_after_today_and_dates_are_bounded():
    for offset in range(14):
        today = date(2026, 11, 16) + timedelta(days=offset)
        for chip in intake.CHIPS:
            d = intake.chip_date(chip, today)
            assert d.weekday() == 0 and d > today
    assert intake.chip_date("week", date(2026, 11, 20)) == date(2026, 11, 30)
    today = date(2026, 11, 20)
    assert intake.catch_up("", "2026-11-20", today) == "2026-11-20"
    assert intake.catch_up("week", "2027-01-01", today) == "2027-01-01"            # a typed date wins
    assert intake.catch_up("", "", today) == ""
    for bad in ("2026-11-19", "2029-11-21", "tomorrow", "2026-02-30"):
        with pytest.raises(intake.IntakeError):
            intake.catch_up("", bad, today)
    with pytest.raises(intake.IntakeError):
        intake.catch_up("soon", "", today)


def test_server_cleans_and_limits(site):
    c, link = turn_on(site)
    r = send(site, link, name="  Ada\x00  ‮Lovelace " + "x" * 300, note="a\r\n\r\n\r\n\r\nb" + "y" * 2000,
             company="C" * 500, email="ADA@Example.ORG")
    assert r.status_code == 303
    e = entries(site)[0]
    assert len(e.name) == 100 and "\x00" not in e.name and "‮" not in e.name
    assert len(e.note) == 1000 and e.note.startswith("a\n\nb")
    assert len(e.company) == 100 and e.email == "ada@example.org" and e.phone == "+31612345678"


def test_refusals(site):
    c, link = turn_on(site)
    for over in ({"name": ""}, {"email": "nope", "phone": ""}, {"email": "", "phone": ""}, {"phone": "x"},
                 {"when": "", "when_date": "1999-01-01"}, {"when": "never"}):
        r = send(site, link, **over)
        assert r.status_code == 400 and 'role="alert"' in r.text, over
    assert entries(site) == []


def test_error_page_keeps_what_was_typed(site):
    c, link = turn_on(site)
    r = send(site, link, email="nope", phone="")
    assert 'value="Ada Lovelace"' in r.text and "Met at the fair" in r.text


# --- the page and the link ---------------------------------------------------------------------------
def test_off_until_switched_on_and_page_shows_only_name_and_intro(site):
    c = site.login("owner@example.com")
    page = c.get("/settings?page=form").text
    assert "stay in contact" in page and 'id="intake_enabled" name="intake_enabled" value="yes"' in page and 'id="intake_enabled" name="intake_enabled" value="yes" checked' not in page
    with site.factory() as db:
        assert db.scalar(select(IntakeSetting)) is None
    c2, link = turn_on(site)
    assert re.fullmatch(r"/hi/[A-Za-z0-9_-]{22,}", link)
    r = site.client().get(link)
    assert r.status_code == 200
    assert "Guy" in r.text and "Nice to meet you" in r.text and "noindex" in r.text
    assert "owner@example.com" not in r.text and 'class="tabs"' not in r.text
    assert r.headers["x-robots-tag"].startswith("noindex")
    # switching it off closes the link, same plain 404 as a made-up one
    site.post(c2, "/settings/intake", {"intake_enabled": "no", "display_name": "Guy", "intro": ""})
    assert site.client().get(link).status_code == 404
    assert send(site, link).status_code == 404 and entries(site) == []
    assert site.client().get("/hi/" + "a" * 32).status_code == 404


def test_switching_on_needs_the_name_people_will_see(site):
    c = site.login("owner@example.com")
    r = site.post(c, "/settings/intake", {"intake_enabled": "yes", "display_name": " ", "intro": ""})
    assert r.status_code == 400
    with site.factory() as db:
        assert db.scalar(select(IntakeSetting.enabled)) in (None, False)


def test_regenerate_kills_the_old_link_and_the_token_is_not_stored_in_clear(site):
    c, old = turn_on(site)
    assert site.post(c, "/settings/intake/regenerate").status_code == 303
    page = c.get("/settings").text
    new = re.search(r"/hi/[A-Za-z0-9_-]{22,}", page).group(0)
    assert new != old and site.client().get(old).status_code == 404 and site.client().get(new).status_code == 200
    with site.factory() as db:
        row = db.scalar(select(IntakeSetting))
        assert old.rsplit("/", 1)[1] not in (row.token_hash + row.token_enc)
        assert new.rsplit("/", 1)[1] not in (row.token_hash + row.token_enc)
    assert "<svg" in page and "stroke=" in page and "style=" not in page.split("<svg")[1].split("</svg>")[0]   # server-side QR


def test_qr_is_for_the_link(site):
    svg = intake.qr_svg("http://testserver/hi/abc")
    assert svg.startswith("<svg") and "style=" not in svg and "script" not in svg


def test_thank_you_screen(site):
    c, link = turn_on(site)
    r = send(site, link)
    assert r.status_code == 303 and r.headers["location"] == link + "/thanks"
    t = site.client().get(link + "/thanks")
    assert t.status_code == 200 and "Thanks — you're added." in t.text and 'id="done" class="card done" aria-live' in t.text


# --- guards -----------------------------------------------------------------------------------------
def test_honeypot_stores_nothing_and_looks_like_success(site):
    c, link = turn_on(site)
    r = send(site, link, hp_check_field="http://spam.example")
    assert r.status_code == 303 and entries(site) == []


def test_flood_guard_30_per_10_minutes(site):
    c, link = turn_on(site)
    with site.factory() as db:
        user = db.scalar(select(User))
        scope = TenantScope(db, user, site.settings, site.box)
        now = datetime.now(timezone.utc)
        clean = intake.clean_entry(GOOD, now.date())
        assert [scope.add_intake_entry(clean, now) for _ in range(31)].count("ok") == 30
        assert scope.add_intake_entry(clean, now) == "flood"
        assert scope.add_intake_entry(clean, now + timedelta(minutes=11)) == "ok"      # the window moves on
        assert db.scalar(select(func.count()).select_from(IntakeEntry)) == 31


def test_500_uncollected_cap(site):
    c, link = turn_on(site)
    with site.factory() as db:
        user = db.scalar(select(User))
        scope = TenantScope(db, user, site.settings, site.box)
        base = datetime(2026, 1, 1, tzinfo=timezone.utc)
        clean = intake.clean_entry(GOOD, base.date())
        for i in range(500):
            assert scope.add_intake_entry(clean, base + timedelta(minutes=11 * i)) == "ok"
        assert scope.add_intake_entry(clean, base + timedelta(days=30)) == "full"
        assert scope.intake_state()["waiting"] == 500
    assert send(site, link).status_code in (303, 429)


def test_the_cap_answers_429_on_the_page(site):
    c, link = turn_on(site)
    with site.factory() as db:
        user = db.scalar(select(User))
        scope = TenantScope(db, user, site.settings, site.box)
        now = datetime.now(timezone.utc)
        clean = intake.clean_entry(GOOD, now.date())
        for _ in range(30):
            scope.add_intake_entry(clean, now - timedelta(minutes=1))
    r = send(site, link)
    assert r.status_code == 429 and "try again" in r.text.lower()
    assert len(entries(site)) == 30


def test_per_ip_rate_limit(site):
    c, link = turn_on(site)
    codes = [send(site, link, name=f"P{i}").status_code for i in range(intake.IP_MAX + 3)]
    assert codes[:intake.IP_MAX] == [303] * intake.IP_MAX and codes[-1] == 429
    assert len(entries(site)) == intake.IP_MAX


def test_guessing_links_is_rate_limited(site):
    codes = [site.client().get("/hi/" + "b" * 32).status_code for _ in range(intake.IP_BAD_MAX + 2)]
    assert codes[0] == 404 and codes[-1] == 429


def test_big_body_refused_unread(site):
    c, link = turn_on(site)
    r = site.client().post(link, data={**GOOD, "note": "z" * 30000})
    assert r.status_code == 413 and entries(site) == []


def test_post_needs_no_cookie_but_other_posts_still_do(site):
    c, link = turn_on(site)
    assert send(site, link).status_code == 303                       # no csrf cookie or token needed
    assert site.client().post("/settings/intake", data={"intake_enabled": "yes"}).status_code == 403
    assert site.client().post("/settings/intake/regenerate").status_code == 403


# --- tenant isolation, demo, data ------------------------------------------------------------------
def test_entries_go_to_the_link_owner_only(site):
    ca, la = turn_on(site, "a@example.com", "Alice")
    cb, lb = turn_on(site, "b@example.com", "Bob")
    send(site, la, name="For Alice")
    send(site, lb, name="For Bob")
    with site.factory() as db:
        ua, ub = (db.scalar(select(User).where(User.email == e)) for e in ("a@example.com", "b@example.com"))
        assert [e["name"] for e in TenantScope(db, ua, site.settings, site.box).intake_entries_json()] == ["For Alice"]
        assert [e["name"] for e in TenantScope(db, ub, site.settings, site.box).intake_entries_json()] == ["For Bob"]
    assert site.client().get(la).status_code == 200 and "Alice" in site.client().get(la).text
    assert "Bob" not in site.client().get(la).text


def test_settings_show_only_a_count_and_each_user_has_their_own_link(site):
    ca, la = turn_on(site, "a@example.com", "Alice")
    cb, lb = turn_on(site, "b@example.com", "Bob")
    assert la != lb
    send(site, la)
    assert "1 waiting" in ca.get("/settings").text and "0 waiting" in cb.get("/settings").text
    assert lb not in ca.get("/settings").text


def test_demo_accounts_get_403_and_their_link_is_dead(site):
    from .test_demo import start_demo
    c = start_demo(site)
    assert c.get("/settings").status_code == 403
    assert site.post(c, "/settings/intake", {"intake_enabled": "yes", "display_name": "x"}).status_code == 403
    with site.factory() as db:
        demo = db.scalar(select(User).where(User.is_demo.is_(True)))
        from mailroom_web.models import IntakeSetting as S
        from mailroom_web.security import hash_token
        db.add(S(user_id=demo.id, enabled=True, token_hash=hash_token("d" * 32), display_name="Demo"))
        db.commit()
    assert site.client().get("/hi/" + "d" * 32).status_code == 404


def test_export_and_delete_everything_include_entries(site):
    import io, zipfile
    c, link = turn_on(site)
    send(site, link)
    with site.factory() as db:
        user = db.scalar(select(User))
        scope = TenantScope(db, user, site.settings, site.box)
        from mailroom_web import export
        z = zipfile.ZipFile(io.BytesIO(export.make_zip(scope.export_data())))
        text = "".join(z.read(n).decode() for n in z.namelist())
        assert "Ada Lovelace" in z.read("intake.csv").decode() and link.rsplit("/", 1)[1] not in text
    with site.factory() as db:
        user = db.scalar(select(User))
        TenantScope(db, user, site.settings, site.box).delete_everything()
        assert db.scalar(select(IntakeEntry)) is None and db.scalar(select(IntakeSetting)) is None


def test_no_content_in_logs(site, caplog):
    c, link = turn_on(site)
    with caplog.at_level(logging.DEBUG):
        send(site, link, name="Zebediah Quux", email="zeb@example.net", note="secret-note-xyz")
        send(site, link, name="Zebediah Quux", email="bad")
    assert "Zebediah" not in caplog.text and "zeb@example.net" not in caplog.text and "secret-note-xyz" not in caplog.text


def test_intake_modules_import_no_mail_code_and_log_nothing():
    import pathlib
    for name in ("intake.py", "intakescope.py"):
        src = (pathlib.Path(intake.__file__).parent / name).read_text()
        assert not re.search(r"imap|smtp|sender|logging|log\.", src, re.I), name


# --- review fixes ----------------------------------------------------------------------------------
def test_phone_unicode_and_country_code_zero():
    p = intake.clean_phone
    assert p("+31 (0)6 12345678", "NL") == "+31612345678"
    assert p("0031 (0) 6 12345678", "NL") == "+31612345678"
    assert p("+31 ( 0 )6 12345678", "NL") == "+31612345678"
    assert p("+31 (0 )6 12345678", "NL") == "+31612345678"
    assert p("\uff0b31 6 12345678", "NL") == "+31612345678"                      # full-width plus counts as a typed +
    assert p("\uff10\uff16\uff11\uff12\uff13\uff14\uff15\uff16\uff17\uff18", "NL") == "+31612345678"   # full-width digits
    for arabic in ("\u0660\u0666\u0662\u0665\u0660\u0668\u0664\u0660\u0661\u0667", "06 \u0662\u0665\u0660\u0668\u0664\u0660\u0661\u0667"):
        with pytest.raises(intake.IntakeError):                                 # never silently dropped digits
            p(arabic, "NL")


def test_exemption_is_only_for_post_to_the_exact_link_route(site):
    c, link = turn_on(site)
    assert intake.POST_RE.fullmatch(link) and not intake.POST_RE.fullmatch(link + "/thanks")
    for resp in (site.client().post(link + "/thanks", data=GOOD), site.client().post(link + "/x", data=GOOD),
                 site.client().put(link, data=GOOD)):
        assert resp.status_code in (403, 404, 405)
    assert entries(site) == []


def test_a_file_part_in_the_form_does_not_500_or_get_stored(site):
    c, link = turn_on(site)
    r = site.client().post(link, files={"name": ("n.txt", b"file bytes"), "note": ("n.txt", b"x")},
                           data={"email": "a@example.org"})
    assert r.status_code == 400 and entries(site) == []                          # name is empty: a file is no text
    r = site.client().post(link, files={"company": ("c.txt", b"file bytes")}, data=GOOD)
    assert r.status_code == 303 and entries(site)[0].company == ""


def test_error_page_keeps_the_whole_note(site):
    c, link = turn_on(site)
    r = send(site, link, email="nope", phone="", note="n" * 1000)
    assert "n" * 1000 in r.text


def test_off_then_on_mints_a_fresh_link(site):
    c, old = turn_on(site)
    site.post(c, "/settings/intake", {"intake_enabled": "no", "display_name": "Guy", "intro": ""})
    site.post(c, "/settings/intake", {"intake_enabled": "yes", "display_name": "Guy", "intro": ""})
    new = re.search(r"/hi/[A-Za-z0-9_-]{22,}", c.get("/settings").text).group(0)
    assert new != old and site.client().get(old).status_code == 404 and site.client().get(new).status_code == 200


def test_unreadable_link_shows_make_a_new_link_not_a_500(site):
    c, link = turn_on(site)
    with site.factory() as db:
        row = db.scalar(select(IntakeSetting))
        row.token_enc = site.box.encrypt("x", row.user_id + 999)                  # wrong owner: cannot be decrypted
        db.commit()
    r = c.get("/settings?page=form")
    assert r.status_code == 200 and "Make a new link" in r.text and "<svg" not in r.text.split('id="spp-form"')[1].split("</div>")[0]
    assert site.post(c, "/settings/intake/regenerate").status_code == 303
    assert "/hi/" in c.get("/settings?page=form").text


def test_key_rotation_reencrypts_the_intake_link(tmp_path):
    from mailroom_web import rotate
    from mailroom_web.security import SecretBox
    from .conftest import Site
    db_file = tmp_path / "r.db"
    url = f"sqlite:///{db_file}"
    site = Site(database_url=url)
    c, link = turn_on(site)
    token = link.rsplit("/", 1)[1]
    new_key = "a-brand-new-secret-key-0123456789"
    assert rotate.rotate(url, site.settings.secret_key, "x" * 5 + new_key, check_only=True)["unreadable"] == 0
    rotate.rotate(url, site.settings.secret_key, new_key)
    with site.factory() as db:
        row = db.scalar(select(IntakeSetting))
        assert SecretBox(new_key).decrypt(row.token_enc, row.user_id) == token
    assert site.client().get(link).status_code == 200                              # the hash is key-independent
    # an unreadable link makes the whole pass change nothing
    with site.factory() as db:
        row = db.scalar(select(IntakeSetting))
        before = row.token_enc
    out = rotate.rotate(url, "not-the-old-key-at-all-xxxxxxxx", "another-new-secret-key-0123456789ab")
    assert out["unreadable"] >= 1 and out["changed"] == 0
    with site.factory() as db:
        assert db.scalar(select(IntakeSetting.token_enc)) == before
