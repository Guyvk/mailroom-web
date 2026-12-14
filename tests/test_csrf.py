from fastapi.routing import APIRoute


def test_login_post_without_token_is_refused(site):
    c = site.client()
    assert c.post("/login", data={"email": "a@example.com"}).status_code == 403
    assert site.mailer.outbox == []


def test_wrong_token_refused(site):
    c = site.client()
    c.get("/login")
    r = c.post("/login", data={"email": "a@example.com", "csrf_token": "nope"})
    assert r.status_code == 403


def test_token_from_another_visitor_refused(site):
    a, b = site.client(), site.client()
    tok_a = site.csrf(a)
    site.csrf(b)
    assert b.post("/login", data={"email": "x@example.com", "csrf_token": tok_a}).status_code == 403


def test_every_post_route_requires_csrf(site):
    c = site.login("a@example.com")
    site.add_mailbox(c)
    routes = [r for r in site.app.routes if isinstance(r, APIRoute) and "POST" in r.methods]
    assert len(routes) >= 8
    for r in routes:
        path = r.path.replace("{mailbox_id}", "1").replace("{token}", "a" * 32)
        resp = c.post(path, data={"email": "a@example.com"})   # no csrf_token
        if path in ("/webhooks/stripe", "/api/v1/sync/push"):
            # The one documented exception: a server calls it, the HMAC signature authenticates it.
            assert resp.status_code == 401, path
            continue
        if path == "/hi/" + "a" * 32:
            # The intake form: a guest with no cookie posts it, the private link token is its authentication,
            # so a made-up token is a plain 404 (never a CSRF 403, never an entry).
            assert resp.status_code == 404, path
            continue
        if path == "/waitlist/invite":
            # site/join.php calls it server to server. It can only mail one beta invite to an address
            # with no account and no invite yet; a@example.com has an account, so nothing is sent.
            sent = len(site.mailer.outbox)
            assert resp.status_code == 200 and resp.json() == {"ok": True}, path
            assert len(site.mailer.outbox) == sent, path
            continue
        assert resp.status_code == 403, path
    # and nothing changed
    assert len(site.client().get("/").headers) > 0
    with site.factory() as db:
        from sqlalchemy import select
        from mailroom_web.models import Mailbox
        assert len(list(db.scalars(select(Mailbox)))) == 1


def test_header_token_also_accepted(site):
    c = site.login("a@example.com")
    r = c.post("/mailboxes/test", data={"imap_host": "h", "username": "u", "password": "p"},
               headers={"x-csrf-token": site.csrf(c)})
    assert r.status_code == 200


def test_security_headers(site):
    r = site.client().get("/login")
    assert r.headers["referrer-policy"] == "no-referrer"
    assert r.headers["x-frame-options"] == "DENY"
    assert "no-store" in r.headers["cache-control"]
