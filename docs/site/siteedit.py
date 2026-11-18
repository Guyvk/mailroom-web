"""Editor support for build.py (slice 30).

mark(html, page)        adds data-e="<page>-<n>" to every part the browser editor (site/edit/) may change.
apply_live_edits(...)   puts the text Guy saved in the editor (docs/site/live-edits/<page>.json) over the
                        built text, so a rebuild never wipes an edit.

Keys count the editable parts in page order, so the same page structure gives the same keys on every build.
"""
import json
import os
import re
from html.parser import HTMLParser

TEXT = {"h1", "h2", "h3", "h4", "h5", "p", "blockquote", "figcaption", "summary", "li"}
TEXT_SPAN_CLASSES = {"label", "k"}
VOID = {"img", "br", "hr", "meta", "link", "input", "source"}
ZONES = ("header", "main", "nav", "footer")


class _Marker(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.stack = []  # (tag, blocks_children)
        self.zone = 0
        self.inserts = []  # (line, col, tag, attr text)
        self.n = 0

    def _in(self, name):
        return any(t == name for t, _ in self.stack)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        classes = set((a.get("class") or "").split())
        if tag in ZONES:
            self.zone += 1
        blocked = any(flag for _, flag in self.stack)
        flag = tag == "noscript"
        mark = False
        if self.zone and not blocked and "id" not in a and not flag:
            if tag == "li":
                mark = not (self._in("footer") or self._in("nav"))
            elif tag in TEXT:
                mark = True
            elif tag == "a":
                mark = "btn" in classes or (self._in("footer") and self.stack and self.stack[-1][0] == "li")
            elif tag == "span":
                mark = bool(classes & TEXT_SPAN_CLASSES)
            elif tag == "img":
                mark = True
            if mark:
                self.n += 1
                line, col = self.getpos()
                self.inserts.append((line, col, tag, f'data-e="@@{self.n}"'))
                flag = tag != "img"
        if tag not in VOID:
            self.stack.append((tag, flag))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag in ZONES:
            self.zone -= 1
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break


def mark(html, page):
    m = _Marker()
    m.feed(html)
    offsets = [0]
    for line in html.split("\n"):
        offsets.append(offsets[-1] + len(line) + 1)
    for line, col, tag, attr in sorted(m.inserts, reverse=True):
        pos = offsets[line - 1] + col + 1 + len(tag)
        html = html[:pos] + " " + attr.replace("@@", f"{page}-") + html[pos:]
    return html


def find_element(html, key):
    """(open_start, open_end, inner_start, inner_end, tag) of the element marked data-e=key, or None."""
    needle = f'data-e="{key}"'
    at = html.find(needle)
    if at < 0:
        return None
    open_start = html.rfind("<", 0, at)
    tag = re.match(r"<([a-zA-Z0-9]+)", html[open_start:]).group(1).lower()
    open_end = html.index(">", at) + 1
    if tag in VOID:
        return open_start, open_end, None, None, tag
    depth, pos = 1, open_end
    pat = re.compile(r"<(/?)" + tag + r"\b[^>]*>", re.I)
    while True:
        m = pat.search(html, pos)
        if not m:
            return None
        depth += -1 if m.group(1) else 1
        pos = m.end()
        if depth == 0:
            return open_start, open_end, open_end, m.start(), tag


def set_inner(html, key, inner):
    el = find_element(html, key)
    if not el or el[2] is None:
        return None
    return html[: el[2]] + inner + html[el[3]:]


def set_attr(html, key, name, value):
    el = find_element(html, key)
    if not el:
        return None
    tag_text = html[el[0]: el[1]]
    quoted = f'{name}="{value.replace("&", "&amp;").replace(chr(34), "&quot;").replace("<", "&lt;").replace(">", "&gt;")}"'
    rx = re.compile(r'\s' + re.escape(name) + r'="[^"]*"')
    if rx.search(tag_text):
        new = rx.sub(lambda _m: " " + quoted, tag_text, count=1)
    else:
        new = re.sub(r"(\s*/?>)$", lambda m: " " + quoted + m.group(1), tag_text, count=1)
    if name == "src":
        new = re.sub(r'\s(srcset|width|height)="[^"]*"', "", new)
    return html[: el[0]] + new + html[el[1]:]


def apply_live_edits(html, page, directory, warn=print):
    path = os.path.join(directory, page + ".json")
    if not os.path.isfile(path):
        return html
    try:
        edits = json.load(open(path, encoding="utf-8"))
    except ValueError:
        warn(f"live edit file for {page} is not valid JSON: ignored")
        return html
    attrs = edits.get("@attrs", {}) if isinstance(edits, dict) else {}
    for key, value in (edits.items() if isinstance(edits, dict) else []):
        if key == "@attrs" or not re.fullmatch(re.escape(page) + r"-\d+", key) or not isinstance(value, str):
            continue
        new = set_inner(html, key, value)
        if new is None:
            warn(f"live edit {key} no longer matches a part of the page: skipped")
        else:
            html = new
    for key, values in attrs.items():
        for name, value in (values or {}).items():
            if name not in ("href", "src", "alt") or not isinstance(value, str):
                continue
            new = set_attr(html, key, name, value)
            if new is None:
                warn(f"live edit {key} ({name}) no longer matches a part of the page: skipped")
            else:
                html = new
    return html
