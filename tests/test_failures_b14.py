"""b14: a picture chosen without the tick is not dropped in silence: the form comes back with the note."""
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64


def test_picture_without_the_tick_comes_back_with_the_typed_note(site):
    c = site.login("a@example.com")
    r = site.post(c, "/feedback", {"text": "The button did nothing"}, files={"shot": ("s.png", PNG, "image/png")})
    assert r.status_code == 400 and "did not tick the box" in r.text
    assert "The button did nothing</textarea>" in r.text
    assert len(site.mailer.outbox) == 1                         # only the sign-in mail: nothing went to support
    r = site.post(c, "/feedback", {"text": "The button did nothing"})
    assert r.status_code == 200 and "did not tick the box" not in r.text
    r = site.post(c, "/feedback", {"text": "With a picture", "attach": "yes"}, files={"shot": ("s.png", PNG, "image/png")})
    assert r.status_code == 200
