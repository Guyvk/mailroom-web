"""The browser tab shows the Mailroom logo (the same drawing as the site's favicon), signed in and signed out."""

ICON = '<link rel="icon" href="/static/favicon.svg" type="image/svg+xml">'


def test_icon_file_is_served(site):
    r = site.client().get("/static/favicon.svg")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("image/svg+xml")
    assert "<svg" in r.text


def test_signed_out_page_links_the_icon(site):
    assert ICON in site.client().get("/login").text


def test_signed_in_page_links_the_icon(site):
    c = site.login("icon@example.com")
    assert ICON in c.get("/").text
