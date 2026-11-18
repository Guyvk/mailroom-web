"""Marks the editable parts of a page, once, before the editor is used.

Adds data-e="<page>-<n>" to text elements, images, embeds, buttons and menu links
inside <main>, <nav> and <footer>, and data-list="<page>-l<n>" to lists whose items can be added or removed.
Already marked elements keep their mark, so it is safe to run again.

    python3 edit/tools/tag.py index.html music.html
"""
import re
import sys
from html.parser import HTMLParser

TEXT = {"h1", "h2", "h3", "h4", "h5", "p", "blockquote", "cite", "figcaption"}
# Labels and figures that are not headings or paragraphs, picked out by class.
TEXT_CLASSES = {"eyebrow", "amt", "hero-pill", "announce"}
BUTTON_CLASSES = {"cta", "mail", "btn", "link", "signin"}
MEDIA = {"img", "iframe"}
VOID = {"img", "br", "hr", "meta", "link", "input", "source"}
LIST_CLASSES = {"tags", "work", "brands", "links", "venues", "services", "cards",
                "ticks", "rules", "nots", "nums", "chips", "stamps"}


class Tagger(HTMLParser):
    def __init__(self, page):
        super().__init__(convert_charrefs=False)
        self.page = page
        self.stack = []  # (tag, inside_list_or_text, classes)
        self.zone = 0  # depth inside <main> or <footer>
        self.inserts = []  # (line, col, tagname, attr text)
        self.n = 0
        self.ln = 0

    def blocked(self):
        return any(flag for _, flag, _ in self.stack)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("main", "nav", "footer"):
            self.zone += 1
        mark = None
        flag = False
        classes = set((a.get("class") or "").split())
        if (self.zone or classes & TEXT_CLASSES) and not self.blocked():
            if "data-e" in a or "data-list" in a:
                flag = "data-list" in a or tag in TEXT
            elif tag in ("ul", "div") and classes & LIST_CLASSES:
                self.ln += 1
                mark = f'data-list="{self.page}-l{self.ln}"'
                flag = True
            elif tag in TEXT or tag in MEDIA or (tag == "a" and classes & BUTTON_CLASSES) \
                    or (tag in ("div", "span") and classes & TEXT_CLASSES) \
                    or (tag == "span" and "label" in classes) \
                    or (tag == "a" and self.menu_link(classes)) \
                    or (tag == "span" and self.stack and self.stack[-1][0] == "div" and self.in_footer()):
                self.n += 1
                mark = f'data-e="{self.page}-{self.n}"'
                flag = tag not in MEDIA
        if mark:
            line, col = self.getpos()
            self.inserts.append((line, col, tag, mark))
        if tag not in VOID:
            self.stack.append((tag, flag, classes))

    def menu_link(self, classes):
        """A plain link in the menu or in a footer column (not the logo)."""
        if "logo" in classes or not self.stack or self.stack[-1][0] != "div":
            return False
        return "nav-links" in self.stack[-1][2] or self.in_footer()

    def in_footer(self):
        return any(t == "footer" for t, _, _ in self.stack)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag in ("main", "nav", "footer"):
            self.zone -= 1
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break


def tag_file(path):
    html = open(path, encoding="utf-8").read()
    page = re.sub(r"\.html$", "", path.split("/")[-1])
    t = Tagger(page)
    # Continue numbering after any marks already in the file.
    nums = [int(x) for x in re.findall(rf'data-e="{page}-(\d+)"', html)]
    lists = [int(x) for x in re.findall(rf'data-list="{page}-l(\d+)"', html)]
    t.n, t.ln = max(nums, default=0), max(lists, default=0)
    t.feed(html)
    lines = html.split("\n")
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line) + 1)
    for line, col, tag, mark in sorted(t.inserts, reverse=True):
        pos = offsets[line - 1] + col + 1 + len(tag)
        html = html[:pos] + " " + mark + html[pos:]
    open(path, "w", encoding="utf-8").write(html)
    print(f"{path}: {len(t.inserts)} new marks")


for p in sys.argv[1:]:
    tag_file(p)
