"""Slice 30: the browser editor for mailroom.studio (site/edit/) and the build's side of it."""
import hashlib
import http.cookiejar
import json
import os
import pathlib
import re
import shutil
import socket
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
DOCS = ROOT / "docs/site"
sys.path.insert(0, str(DOCS))
import siteedit  # noqa: E402

PHP = shutil.which("php")
needs_php = pytest.mark.skipif(PHP is None, reason="php-cli is not installed (apt install php-cli php-gd): editor PHP tests skipped")

PAGE_IDS = {"index": "index.html", "privacy": "privacy/index.html",
            "who-have-i-not-replied-to": "who-have-i-not-replied-to/index.html",
            "email-follow-up-reminders": "email-follow-up-reminders/index.html",
            "multiple-inboxes-one-view": "multiple-inboxes-one-view/index.html",
            "email-for-freelancers": "email-for-freelancers/index.html",
            "simple-crm-for-freelancers": "simple-crm-for-freelancers/index.html"}


# ---------- the build keeps marks and applies live edits ----------

def test_every_editable_page_is_marked_with_unique_stable_keys():
    for page, rel in PAGE_IDS.items():
        html = (SITE / rel).read_text()
        keys = re.findall(r'data-e="([^"]+)"', html)
        assert keys, page
        assert len(keys) == len(set(keys)), page
        assert all(re.fullmatch(re.escape(page) + r"-\d+", k) for k in keys), page
        assert keys == [f"{page}-{i}" for i in range(1, len(keys) + 1)], "keys count up in page order"
    assert "data-e" not in (SITE / "404.html").read_text()


def test_headings_paragraphs_faq_and_buttons_are_editable_but_scripts_and_forms_are_not():
    home = (SITE / "index.html").read_text()
    assert re.search(r'<h1 data-e="index-\d+">', home)
    assert re.search(r'<summary data-e="index-\d+">', home)          # FAQ question
    assert re.search(r'<details><summary data-e="index-\d+">.*?</summary><p data-e="index-\d+">', home)   # and answer
    assert re.search(r'<a data-e="index-\d+" class="btn"', home)
    for bad in ('<script type="application/ld+json" data-e', "<input data-e", "<form data-e", "<select data-e", "<label data-e"):
        assert bad not in home


def test_build_is_stable_so_a_rebuild_keeps_the_marks(tmp_path):
    before = (SITE / "index.html").read_text()
    subprocess.run([sys.executable, str(DOCS / "build.py")], check=True, capture_output=True)
    assert (SITE / "index.html").read_text() == before


def test_live_edits_are_applied_over_the_built_text(tmp_path):
    html = '<main><h1 data-e="index-1">Old</h1><a data-e="index-2" class="btn" href="/#join">Go</a><p data-e="index-3">Same</p></main>'
    (tmp_path / "index.json").write_text(json.dumps({
        "index-1": "New <em>title</em>", "@attrs": {"index-2": {"href": "https://app.mailroom.studio/demo"}}}))
    out = siteedit.apply_live_edits(html, "index", str(tmp_path))
    assert '<h1 data-e="index-1">New <em>title</em></h1>' in out
    assert 'href="https://app.mailroom.studio/demo"' in out and "/#join" not in out
    assert '<p data-e="index-3">Same</p>' in out


def test_live_edits_cannot_reach_other_parts_or_unsafe_attributes(tmp_path):
    html = '<main><h1 data-e="index-1">A</h1><p data-e="index-2" onclick="x">B</p></main>'
    (tmp_path / "index.json").write_text(json.dumps({
        "privacy-1": "other page", "index-99": "missing", "index-2": 5,
        "@attrs": {"index-1": {"onclick": "evil()", "href": "/x/"}}}))
    warnings = []
    out = siteedit.apply_live_edits(html, "index", str(tmp_path), warn=warnings.append)
    assert "other page" not in out and "onclick=\"evil" not in out
    assert any("index-99" in w or "index-1" in w for w in warnings)


def test_live_edits_that_no_longer_fit_are_reported_not_applied(tmp_path):
    (tmp_path / "index.json").write_text(json.dumps({"index-5": "x"}))
    warnings = []
    html = '<h1 data-e="index-1">A</h1>'
    assert siteedit.apply_live_edits(html, "index", str(tmp_path), warn=warnings.append) == html
    assert warnings and "index-5" in warnings[0]


def test_broken_live_edit_file_is_ignored(tmp_path):
    (tmp_path / "index.json").write_text("{nope")
    html = '<h1 data-e="index-1">A</h1>'
    assert siteedit.apply_live_edits(html, "index", str(tmp_path), warn=lambda m: None) == html


def test_build_applies_docs_site_live_edits_folder(tmp_path):
    """build.py reads docs/site/live-edits/<page>.json: prove it on a copy of the repo's build files."""
    work = tmp_path / "docs/site"
    work.mkdir(parents=True)
    for f in ("build.py", "siteedit.py", "upload-list.txt"):
        shutil.copy(DOCS / f, work / f)
    legal = tmp_path / "mailroom_web/templates/legal"          # the one source of the privacy page (slice 66)
    legal.mkdir(parents=True)
    shutil.copy(DOCS.parent.parent / "mailroom_web/templates/legal/privacy_text.html", legal / "privacy_text.html")
    shutil.copy(DOCS / "ai_text.html", work / "ai_text.html")    # the one source of the AI page (slice 65), as copied
    (work / "live-edits").mkdir()
    (work / "live-edits/privacy.json").write_text(json.dumps({"privacy-3": "Edited by Guy in the browser"}))
    subprocess.run([sys.executable, str(work / "build.py")], check=True, capture_output=True)
    built = (tmp_path / "site/privacy/index.html").read_text()
    assert "Edited by Guy in the browser" in built
    assert 'data-e="privacy-3"' in built
    assert "Edited by Guy" not in (SITE / "privacy/index.html").read_text()


def test_robots_blocks_the_editor_and_the_upload_list_never_has_private_files():
    assert "Disallow: /edit/" in (SITE / "robots.txt").read_text()
    listed = (DOCS / "upload-list.txt").read_text().split()
    for must in ("edit/index.php", "edit/lib.php", "edit/api.php", "edit/page.php", "edit/editor.js", "edit/editor.css", "edit/.htaccess"):
        assert must in listed, must
    assert not any(f.startswith(("private/", "edit/data/")) or "setup-code" in f or f.startswith("edit/tests") for f in listed)
    assert not any(f.startswith("backup-coming-soon") for f in listed)
    assert "edit" not in (SITE / "sitemap.xml").read_text()


def test_pull_edits_script_is_safe():
    sh = (DOCS / "pull-edits.sh").read_text()
    assert "--tlsv1.2" in sh and "--tls-max 1.2" in sh and ".ftp-mailroom" in sh
    assert "live-edits" in sh and "private/edits" in sh
    assert "curl" in sh and "-k " not in sh and "--insecure" not in sh
    assert subprocess.run(["bash", "-n", str(DOCS / "pull-edits.sh")]).returncode == 0
    assert (DOCS / "EDITING.md").is_file()


# ---------- PHP: lint, unit tests ----------

@needs_php
def test_php_lint():
    for f in (SITE / "edit").glob("*.php"):
        r = subprocess.run([PHP, "-l", str(f)], capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr


@needs_php
def test_php_unit_tests():
    r = subprocess.run([PHP, str(ROOT / "tests/php/unit.php")], capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.strip() == "ok", r.stdout + r.stderr


# ---------- PHP: the real editor over HTTP (php -S on a copy of the site) ----------

def png(w, h):
    raw = b"".join(b"\x00" + bytes([40, 120, 220]) * w for _ in range(h))
    def chunk(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


class Client:
    def __init__(self, base):
        self.base = base
        self.jar = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar), NoRedirect)

    def req(self, path, data=None, headers=None, method=None):
        r = urllib.request.Request(self.base + path, data=data, headers=headers or {}, method=method)
        try:
            resp = self.op.open(r, timeout=20)
        except urllib.error.HTTPError as e:
            resp = e
        return resp.status if hasattr(resp, "status") else resp.code, resp.read().decode("utf-8", "replace"), resp.headers

    def form(self, path, **fields):
        return self.req(path, urllib.parse.urlencode(fields).encode(), {"Content-Type": "application/x-www-form-urlencoded"})

    def csrf(self):
        _, body, _ = self.req("/edit/")
        return re.search(r'name="csrf" value="([0-9a-f]+)"', body).group(1)

    def api(self, action, payload, csrf=None):
        h = {"Content-Type": "application/json"}
        if csrf:
            h["X-CSRF"] = csrf
        s, body, _ = self.req(f"/edit/api.php?action={action}", json.dumps(payload).encode(), h)
        return s, json.loads(body)

    def upload(self, action, filename, content, csrf, ctype="image/png"):
        b = "XBOUNDARYX"
        body = (f'--{b}\r\nContent-Disposition: form-data; name="image"; filename="{filename}"\r\nContent-Type: {ctype}\r\n\r\n').encode() + content + f"\r\n--{b}--\r\n".encode()
        s, out, _ = self.req(f"/edit/api.php?action={action}", body, {"Content-Type": f"multipart/form-data; boundary={b}", "X-CSRF": csrf})
        return s, json.loads(out)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


@pytest.fixture()
def editor(tmp_path):
    if PHP is None:
        pytest.skip("php-cli is not installed")
    public = tmp_path / "public_html"
    shutil.copytree(SITE, public, ignore=shutil.ignore_patterns("backup-coming-soon"))
    (tmp_path / "private").mkdir()
    (public / "edit/setup-code.php").write_text("<?php\nreturn '%s';\n" % hashlib.sha256(b"SETUP-123").hexdigest())
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    proc = subprocess.Popen([PHP, "-S", f"127.0.0.1:{port}", "-t", str(public)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(50):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            break
        except OSError:
            time.sleep(0.1)
    c = Client(f"http://127.0.0.1:{port}")
    c.public, c.private = public, tmp_path / "private"
    yield c
    proc.terminate()
    proc.wait(5)


def set_up(c, password="a long password 1"):
    t = c.csrf()
    s, body, _ = c.form("/edit/", csrf=t, action="setup", code="SETUP-123", password=password, password2=password)
    assert s == 302, body
    return c.csrf()


@needs_php
def test_setup_code_is_needed_and_spent_and_password_hash_is_outside_the_site(editor):
    c = editor
    t = c.csrf()
    s, body, _ = c.form("/edit/", csrf=t, action="setup", code="WRONG", password="a long password 1", password2="a long password 1")
    assert s == 200 and "not right" in body
    s, body, _ = c.form("/edit/", csrf=t, action="setup", code="SETUP-123", password="short", password2="short")
    assert "at least 10" in body
    set_up(c)
    assert not (c.public / "edit/setup-code.php").exists(), "the setup code is spent"
    cfg = (c.private / "site-editor/config.php").read_text()
    assert "a long password" not in cfg and "$2y$" in cfg
    assert not (c.public / "edit/data").exists()
    # the code no longer works for anyone
    other = Client(c.base)
    s, body, _ = other.form("/edit/", csrf=other.csrf(), action="setup", code="SETUP-123", password="another long one", password2="another long one")
    assert "Welcome" not in body and s == 200


@needs_php
def test_five_wrong_passwords_lock_login_for_a_while_even_for_the_right_one(editor):
    c = editor
    set_up(c)
    other = Client(c.base)
    t = other.csrf()
    for _ in range(5):
        s, body, _ = other.form("/edit/", csrf=t, action="login", password="nope nope nope")
        assert "Wrong password" in body
    s, body, _ = other.form("/edit/", csrf=t, action="login", password="a long password 1")
    assert s == 200 and "Too many wrong passwords" in body


@needs_php
def test_every_post_needs_the_csrf_token(editor):
    c = editor
    t = set_up(c)
    s, body, _ = c.form("/edit/", action="logout")                     # no token
    assert s == 403
    s, body, _ = c.form("/edit/", csrf="0" * 64, action="logout")      # wrong token
    assert s == 403
    s, _ = c.api("save", {"page": "index", "version": "x", "texts": {}})  # no header token
    assert s == 403
    s, _ = c.api("save", {"page": "index", "version": "x", "texts": {}}, csrf="1" * 64)
    assert s == 403
    s, body, _ = c.form("/edit/", csrf=t, action="logout")
    assert s == 302


@needs_php
def test_editor_needs_login_and_is_not_indexable(editor):
    c = editor
    set_up(c)
    anon = Client(c.base)
    s, body, h = anon.req("/edit/page.php?p=index")
    assert s == 302                                                     # sent to the login
    s, body = anon.api("save", {"page": "index"})
    assert s == 401
    s, body, h = c.req("/edit/page.php?p=index")
    assert s == 200 and "noindex" in h.get("X-Robots-Tag", "") and 'data-e="index-1"' in body and "SITE_EDITOR" in body
    assert re.findall(r'<meta name="robots" content="([^"]*)">', body) == ["noindex"], "the editor view carries only noindex"
    s, body, h = anon.req("/edit/")
    assert 'content="noindex' in body


@needs_php
def test_session_lasts_eight_hours(editor):
    c = editor
    set_up(c)
    cookie = next(x for x in c.jar if x.name == "site_editor")
    assert cookie.expires is None                                       # a browser-session cookie, server expiry 8 h
    lib = (SITE / "edit/lib.php").read_text()
    assert "SESSION_SECONDS = 8 * 3600" in lib and "LOCKOUT_TRIES = 5" in lib and "LOCKOUT_SECONDS = 900" in lib
    assert any("httponly" in str(x).lower() or x.has_nonstandard_attr("HttpOnly") for x in c.jar)


@needs_php
def test_save_changes_only_the_marked_part_keeps_a_backup_and_leaves_a_copy_for_the_build(editor):
    c = editor
    t = set_up(c)
    page = "who-have-i-not-replied-to"
    file = c.public / PAGE_IDS[page]
    before = file.read_text()
    version = hashlib.md5(before.encode()).hexdigest()
    h1 = re.search(r'<h1 data-e="(' + page + r'-\d+)">', before).group(1)
    s, out = c.api("save", {"page": page, "version": version, "texts": {
        h1: "Who is <b>waiting</b><script>alert(1)</script>?", page + "-9999": "nothing", "index-1": "nothing"}}, t)
    assert s == 200 and out["ok"], out
    after = file.read_text()
    assert f'<h1 data-e="{h1}">Who is <b>waiting</b>?</h1>' in after
    assert "alert(1)" not in after
    # nothing outside that heading changed
    assert before.replace(re.search(r'<h1 data-e="%s">.*?</h1>' % h1, before).group(0), "") == after.replace(re.search(r'<h1 data-e="%s">.*?</h1>' % h1, after).group(0), "")
    # a copy of the old page is in History, outside the site
    assert list((c.private / "site-editor/backups").glob(page + "--*.html"))
    # the build's copy
    edits = json.loads((c.private / "edits" / f"{page}.json").read_text())
    assert edits[h1] == "Who is <b>waiting</b>?" and set(edits) == {h1, "@base"} and set(edits["@base"]) == {h1}
    # and a rebuild with that copy keeps the edit
    rebuilt = siteedit.apply_live_edits(siteedit.mark(before.replace(' data-e="%s"' % h1, "").replace(re.sub(r'data-e="[^"]+" ?', '', ""), ""), page), page, str(tmp_dir(c, edits, page)))
    assert "Who is <b>waiting</b>?" in rebuilt
    # old page version is refused (changed somewhere else)
    s, out = c.api("save", {"page": page, "version": version, "texts": {h1: "again"}}, t)
    assert s == 409
    # path tricks and unknown pages never reach a file
    for bad in ("../index", "index.html", "../../etc/passwd", "nope"):
        s, out = c.api("save", {"page": bad, "version": "x"}, t)
        assert s == 400, bad
    s, body, _ = c.req("/edit/page.php?p=../../etc/passwd")
    assert s == 404


def tmp_dir(c, edits, page):
    d = c.private / "live"
    d.mkdir(exist_ok=True)
    (d / f"{page}.json").write_text(json.dumps(edits))
    return d


@needs_php
def test_history_restore_brings_back_any_version_and_keeps_the_replaced_one(editor):
    c = editor
    t = set_up(c)
    file = c.public / "index.html"
    original = file.read_text()
    key = re.search(r'<h1 data-e="(index-\d+)">', original).group(1)
    v1 = hashlib.md5(original.encode()).hexdigest()
    s, out = c.api("save", {"page": "index", "version": v1, "texts": {key: "First edit"}}, t)
    s, out = c.api("save", {"page": "index", "version": out["version"], "texts": {key: "Second edit"}}, t)
    names = sorted(p.name for p in (c.private / "site-editor/backups").glob("index--*.html"))
    assert len(names) == 2
    oldest = names[0]
    assert "First edit" not in (c.private / "site-editor/backups" / oldest).read_text()
    s, body, _ = c.form("/edit/", csrf=t, action="restore", backup=oldest)
    assert "Restored" in body
    assert file.read_text() == original
    assert len(list((c.private / "site-editor/backups").glob("index--*.html"))) == 3
    s, body, _ = c.form("/edit/", csrf=t, action="restore", backup="../../../etc/passwd")
    assert "not found" in body
    s, body, _ = c.form("/edit/", csrf=t, action="restore", backup="index--2026-01-01--00-00-00.html")
    assert "not found" in body


@needs_php
def test_picture_uploads_are_checked_and_redrawn_and_only_swap_in_from_the_upload_folder(editor):
    c = editor
    t = set_up(c)
    s, out = c.upload("upload", "x.php", b"<?php echo 1;", t, "image/png")
    assert s == 400
    s, out = c.upload("upload", "x.png", b"GIF89a-not-really", t)
    assert s == 400
    s, out = c.upload("upload", "big.png", png(2600, 100), t)
    assert s == 200 and re.fullmatch(r"/img/uploads/[a-z0-9-]+\.png", out["src"])
    saved = c.public / out["src"].lstrip("/")
    assert saved.is_file()
    w, h = struct.unpack(">II", saved.read_bytes()[16:24])
    assert w == 2000, "web-sized"
    # unauthenticated upload is refused
    anon = Client(c.base)
    s, out = anon.upload("upload", "a.png", png(10, 10), "0" * 64)
    assert s == 401


@needs_php
def test_share_picture_is_cropped_to_1200_by_630_and_too_small_is_refused(editor):
    c = editor
    t = set_up(c)
    old = (c.public / "og.png").read_bytes()
    s, out = c.upload("share", "a.png", png(300, 100), t)
    assert s == 400 and (c.public / "og.png").read_bytes() == old
    s, out = c.upload("share", "a.png", png(1600, 1600), t)
    assert s == 200
    w, h = struct.unpack(">II", (c.public / "og.png").read_bytes()[16:24])
    assert (w, h) == (1200, 630)
    assert (c.private / "site-editor/og-previous.png").read_bytes() == old


def test_a_live_edit_never_lands_on_another_part_when_the_page_structure_moves(tmp_path):
    original = '<main><p data-e="index-1">Intro</p><p data-e="index-2">First</p></main>'
    fp = siteedit.fingerprint(original, "index-2")
    (tmp_path / "index.json").write_text(json.dumps({"index-2": "First, as Guy rewrote it", "@base": {"index-2": fp}}))
    assert "First, as Guy rewrote it" in siteedit.apply_live_edits(original, "index", str(tmp_path))
    # a new paragraph is built in before it: the keys shift by one
    moved = '<main><p data-e="index-1">Intro</p><p data-e="index-2">Brand new</p><p data-e="index-3">First</p></main>'
    warnings = []
    out = siteedit.apply_live_edits(moved, "index", str(tmp_path), warn=warnings.append)
    assert out == moved and warnings and "index-2" in warnings[0]


def test_duplicate_keys_are_never_edited():
    assert siteedit.find_element('<p data-e="index-1">a</p><p data-e="index-1">b</p>', "index-1") is None


@needs_php
def test_parallel_wrong_guesses_cannot_get_past_the_lockout(editor):
    import threading
    c = editor
    set_up(c)
    results = []

    def guess():
        o = Client(c.base)
        try:
            results.append(o.form("/edit/", csrf=o.csrf(), action="login", password="wrong wrong wrong")[1])
        except Exception as e:  # noqa
            results.append(repr(e))

    ts = [threading.Thread(target=guess) for _ in range(12)]
    for t in ts: t.start()
    for t in ts: t.join()
    # php -S serves one request at a time, so this proves the count; the file lock covers real parallel workers
    assert sum("Wrong password" in r for r in results) <= 5
    attempts = json.loads((c.private / "site-editor/attempts.json").read_text())
    assert len(attempts) >= 5
