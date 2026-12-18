"""A release stamp for static files: `?v=<release>` on every CSS/JS link, so a browser loads new styles and scripts after a
deploy instead of its cached copy. MAILROOM_RELEASE (env) or a VERSION file at the repo root wins; otherwise the stamp is a
hash of the static files (names, sizes, mtimes), read once at startup, so it changes exactly when a file does."""

import hashlib
import os
import re
from pathlib import Path

import jinja2

HERE = Path(__file__).resolve().parent
_LINK = re.compile(r'((?:href|src)="/static/[^"?#]+\.(?:css|js))"')
_release = None


def release() -> str:
    global _release
    if _release is None:
        v = os.environ.get("MAILROOM_RELEASE", "").strip()
        if not v and (HERE.parent / "VERSION").is_file():
            v = (HERE.parent / "VERSION").read_text().strip()
        if not v:
            h = hashlib.sha1()
            for p in sorted((HERE / "static").rglob("*")):
                if p.is_file():
                    st = p.stat()
                    h.update(f"{p.relative_to(HERE)}:{st.st_size}:{int(st.st_mtime)}".encode())
            v = h.hexdigest()[:10]
        _release = re.sub(r"[^A-Za-z0-9._-]", "", v)[:40] or "0"
    return _release


def stamp(html: str, own_words: bool = False) -> str:
    """`?v=<release>` on every CSS/JS link. A page script of a user who set their own words (slice 64) is a private copy
    that is never kept: its link says so (`&w=1`), so a browser that kept the plain copy asks again."""
    v = release()
    def link(m):
        extra = "&w=1" if own_words and m.group(1).startswith('src="/static/m/') else ""
        return m.group(1) + "?v=" + v + extra + '"'
    return _LINK.sub(link, html)


class StampedTemplate(jinja2.Template):
    """Every rendered page links its CSS and JS with ?v=<release>."""

    def render(self, *args, **kwargs):
        ctx = args[0] if args and isinstance(args[0], dict) else kwargs
        rw = ctx.get("_words")
        return stamp(super().render(*args, **kwargs), bool(rw is not None and getattr(rw, "active", False)))
