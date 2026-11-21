"""The Digest's buckets behave like the Mac's: one path decides a mail's bucket (corrections, then the user's own
categories and rules, then the catch-all), and "Wrong bucket?" reaches as far as the user says (this message, this
sender, this domain), out of and into Needs you, and is undoable. Server side; the browser half is
tests/test_browser_buckets.py and the JS source checks below."""
import re
from pathlib import Path

from .test_categories import add, api, mk, rule, setup
from .test_today import add as add_person

ROOT = Path(__file__).resolve().parents[1]


def digest(c):
    d = c.get("/m/api/digest").json()
    return {b["id"]: sorted(i["id"] for i in b["items"]) for b in d["buckets"]}, d


def test_a_custom_category_with_a_rule_receives_matching_mail_on_the_digest(site):
    c, u, mb = setup(site)
    a = add(site, u, mb, "ana@studio-norte.example", 1, "Newsletter one")
    b = add(site, u, mb, "bo@other.example", 1, "Newsletter two")
    cid = mk(site, c, "Clients")
    assert rule(site, c, cid, "from_domain", "studio-norte.example").status_code == 200
    got, d = digest(c)
    assert got[f"c{cid}"] == [a]
    assert b not in got[f"c{cid}"]
    assert [x["name"] for x in d["buckets"]][1] == "Clients"          # your own category sits above the built-in ones


def test_wrong_bucket_moves_this_sender_and_the_next_mail_from_it_lands_there(site):
    c, u, mb = setup(site)
    first_ = add(site, u, mb, "eve@sender.example", 3, "One")
    assert first_ in digest(c)[0]["newsletters"]
    r = api(site, c, f"/m/api/messages/{first_}/pile", {"pile": "money"})
    assert r.status_code == 200 and r.json()["reach"] == "sender"
    assert first_ in digest(c)[0]["money"]
    later = add(site, u, mb, "eve@sender.example", 0, "Two")
    got = digest(c)[0]
    assert later in got["money"] and later not in got["newsletters"]
    assert api(site, c, r.json()["undo"]).status_code == 200            # undo puts both back
    got = digest(c)[0]
    assert first_ in got["newsletters"] and later in got["newsletters"]


def test_wrong_bucket_can_reach_one_message_or_a_whole_domain(site):
    c, u, mb = setup(site)
    one = add(site, u, mb, "a@corp.example", 3, "A")
    two = add(site, u, mb, "a@corp.example", 2, "A2")
    three = add(site, u, mb, "b@corp.example", 1, "B")
    assert api(site, c, f"/m/api/messages/{one}/pile", {"pile": "money", "reach": "message"}).status_code == 200
    got = digest(c)[0]
    assert got["money"] == [one] and two in got["newsletters"]          # only that message
    assert api(site, c, f"/m/api/messages/{two}/pile", {"pile": "events", "reach": "domain"}).status_code == 200
    got = digest(c)[0]
    assert two in got["events"] and three in got["events"] and one in got["money"]   # the message beats the domain
    newest = add(site, u, mb, "c@corp.example", 0, "C")
    assert newest in digest(c)[0]["events"]


def test_a_message_can_be_moved_out_of_needs_you_and_into_it(site):
    c, u, mb = setup(site)
    w = add_person(site, u, mb, "person@friends.example", 2, "Can you help?")
    got, d = digest(c)
    assert w in got["needsyou"]
    r = api(site, c, f"/m/api/messages/{w}/pile", {"pile": "people"})
    assert r.status_code == 200
    got, d = digest(c)
    assert w not in got["needsyou"] and w in got["people"]               # it moves at once, no other change needed
    assert api(site, c, r.json()["undo"]).status_code == 200
    assert w in digest(c)[0]["needsyou"]
    news = add(site, u, mb, "list@letters.example", 1, "Weekly", bulk=True)
    assert news in digest(c)[0]["newsletters"]
    assert api(site, c, f"/m/api/messages/{news}/pile", {"pile": "needsyou", "reach": "message"}).status_code == 200
    got = digest(c)[0]
    assert news in got["needsyou"] and news not in got["newsletters"]


def test_corrections_cannot_cross_accounts_and_scopes_are_checked(site):
    c, u, mb = setup(site)
    m = add(site, u, mb, "x@y.example", 1, "s")
    other = site.login("other@example.com")
    assert api(site, other, f"/m/api/messages/{m}/pile", {"pile": "money", "reach": "domain"}).status_code == 404
    assert api(site, c, f"/m/api/messages/{m}/pile", {"pile": "money", "reach": "everything"}).status_code == 400


def test_corrections_list_in_settings_reads_in_words(site):
    c, u, mb = setup(site)
    m = add(site, u, mb, "x@y.example", 1, "s")
    api(site, c, f"/m/api/messages/{m}/pile", {"pile": "money", "reach": "domain"})
    api(site, c, f"/m/api/messages/{m}/pile", {"pile": "money", "reach": "message"})
    page = c.get("/settings").text
    assert "everything from @y.example" in page and "this one message" in page
    assert "#%d" % m not in page


# --- the page script (the browser test, `pytest -m browser`, runs it for real; these hold in CI without a browser) ---

JS = (ROOT / "mailroom_web/static/m/digest.js").read_text()


def test_digest_script_closes_the_picker_before_reloading_so_the_row_moves_at_once():
    body = JS[JS.index("function moveTo("):]
    body = body[:body.index("\n  }\n")]
    assert body.index("closeFixMenus()") < body.index("load()")      # an open picker would hold the new list back
    assert '{ pile: b.id, reach: reach }' in body


def test_digest_script_offers_the_macs_scopes_and_every_other_bucket_and_jumps_like_the_mac():
    assert "everything from @" in JS and "just this message" in JS and "Where does it belong?" in JS
    assert "b.id !== here" in JS and "D.buckets.slice(1)" not in JS    # Needs you is offered, the current bucket is not
    assert "function goBucket" in JS and "off[id] = false" in JS       # a hidden bucket is shown before jumping
    assert "classList.toggle(\"stuck\"" in JS and "--hdr" in JS          # the sticky bar's underline and offset
