"""Slice 22: the design rules that can be checked without a browser (docs/DESIGN.md).

The browser journeys (tests/test_browser_journeys.py, `pytest -m browser`) check the rest.
"""

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
CSS = (ROOT / "mailroom_web/static/style.css").read_text()
TEMPLATES = sorted((ROOT / "mailroom_web/templates").rglob("*.html"))


def _tokens(block):
    return dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})", block))


def _themes():
    """Light = the first :root block; dark = the one block of overrides on data-appearance="dark"."""
    light = _tokens(CSS.split(":root {", 1)[1].split("}")[0])
    dark = _tokens(CSS.split(':root[data-appearance="dark"]')[1].split("}")[0])
    return light, dark


def _lum(hex_):
    def chan(c):
        c = int(c, 16) / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    h = hex_.lstrip("#")
    return 0.2126 * chan(h[0:2]) + 0.7152 * chan(h[2:4]) + 0.0722 * chan(h[4:6])


def contrast(a, b):
    hi, lo = sorted((_lum(a), _lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


TEXT_PAIRS = [("ink", "bg"), ("ink", "surface"), ("ink", "surface-high"), ("ink", "surface-highest"), ("ink", "surface-lowest"),
              ("muted", "bg"), ("muted", "surface"),
              ("muted-bright", "surface"),
              ("accent", "bg"), ("accent", "surface"), ("accent", "surface-high"),
              ("primary", "bg"), ("primary", "surface-highest"), ("on-primary", "primary"), ("on-primary", "primary-hover"),
              ("error", "bg"), ("error", "surface"), ("chat-ink", "surface"), ("chat-ink", "bg"), ("warn", "surface"),
              ("indigo-ink", "surface")]
EDGE_PAIRS = [("accent", "surface"), ("accent", "bg")]
# Slice 36: --btn-line is the Mac app's own value (docs/DESIGN.md says why it is under 3:1 on white).
MAC_TEXT_PAIRS = [("muted", "surface-high"), ("muted", "surface-lowest")]   # the Mac's muted on its hover and well surfaces: 4.3:1
MAC_OUTLINE_PAIRS = [("btn-line", "surface"), ("btn-line", "bg")]


def test_the_mac_token_names_are_the_stylesheets_own():
    light, dark = _themes()
    for name in ("bg", "surface-lowest", "surface", "surface-high", "surface-highest", "border", "border-strong", "ink", "muted",
                 "primary", "on-primary", "accent", "error", "btn-line", "btn-fill"):
        assert name in light and name in dark, name
    for name in ("--accent-fill", "--warn-rgb", "--good-rgb", "--chat-rgb", "--error-rgb", "--r-sm: 2px", "--r: 4px",
                 "--r-md: 6px", "--r-lg: 8px", "--font-display", "--font-body", "--font-mono", "--hdr"):
        assert name in CSS, name
    assert 'data-theme' not in CSS and CSS.count(':root[data-appearance="dark"]') == 1
    assert "prefers-color-scheme" not in CSS               # system is resolved by theme.js, the CSS has one dark block


def test_no_rule_hardcodes_a_colour():
    rules = CSS.split(':root[data-appearance="dark"]')[1].split("}", 1)[1]        # everything after the token blocks
    rules = re.sub(r"/\*.*?\*/", "", rules, flags=re.S)
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(\s*\d|hsla?\(", rules), "a colour outside the token blocks"


def test_colour_tokens_meet_aa_in_light_and_dark():
    light, dark = _themes()
    for name, theme in (("light", light), ("dark", {**light, **dark})):
        for fg, bg in TEXT_PAIRS:
            assert contrast(theme[fg], theme[bg]) >= 4.5, f"{name}: {fg} on {bg}"
        for fg, bg in EDGE_PAIRS:                       # outlines of fields, focus rings
            assert contrast(theme[fg], theme[bg]) >= 3, f"{name}: {fg} on {bg}"
        for fg, bg in MAC_TEXT_PAIRS:
            assert contrast(theme[fg], theme[bg]) >= 4.3, f"{name}: {fg} on {bg}"
        for fg, bg in MAC_OUTLINE_PAIRS:                # the Mac's outlines: visible, not AA
            assert contrast(theme[fg], theme[bg]) >= 1.8, f"{name}: {fg} on {bg}"


def test_design_doc_lists_the_same_colours_as_the_stylesheet():
    doc = (ROOT / "docs/DESIGN.md").read_text()
    light, dark = _themes()
    for token, value in light.items():
        if token.startswith("pile-"):
            continue
        row = re.search(rf"\| `--{token}`[^|]*\| `(#\w+)` \| `(#\w+)` \|", doc)
        assert row, f"--{token} is missing from docs/DESIGN.md"
        assert (row.group(1), row.group(2)) == (value, dark.get(token, value)), token


def test_press_targets_and_text_sizes_in_the_stylesheet():
    assert "--tap: 44px" in CSS and "--t-body: 16px" in CSS
    for rule in (r"button, \.button \{[^}]*min-height: var\(--tap\)",
                 r"input, select, textarea \{[^}]*min-height: var\(--tap\)[^}]*var\(--t-body\)",
                 r"label\.check \{[^}]*min-height: var\(--tap\)",
                 r"\.tab \{[^}]*min-height: var\(--bar\)"):
        assert re.search(rule, CSS), rule
    assert "prefers-reduced-motion: no-preference" in CSS          # motion only when it is welcome
    assert "transition:" not in CSS
    assert ":focus-visible { outline: 3px solid var(--accent)" in CSS


def test_templates_have_no_inline_style_or_script_and_fields_have_labels():
    for path in TEMPLATES:
        html = path.read_text()
        assert not re.search(r"\sstyle=", html), f"inline style in {path.name} (the CSP blocks it)"
        assert not re.search(r"<script(?![^>]*\ssrc=)", html), f"inline script in {path.name}"
        assert not re.search(r"\son[a-z]+=\"", html), f"inline handler in {path.name}"
        ids = set(re.findall(r"<label[^>]*\sfor=\"([^\"{]+)", html))
        for tag in re.findall(r"<(?:input|select|textarea)\b[^>]*>", html):
            if re.search(r'type="(hidden|checkbox|radio)"', tag):
                continue
            field = re.search(r'\sid="([^"{]+)', tag)
            assert field and field.group(1) in ids, f"no label for {tag[:60]} in {path.name}"
        for img in re.findall(r"<img\b[^>]*>", html):
            assert "alt=" in img, f"picture without alt text in {path.name}"
    base = (ROOT / "mailroom_web/templates/base_plain.html").read_text()
    assert 'name="viewport" content="width=device-width, initial-scale=1' in base and 'lang="en"' in base
    assert 'href="#main"' in base and 'id="main"' in base and 'aria-label="Main"' in base


def test_unknown_address_gets_the_plain_error_page(site):
    r = site.client().get("/no-such-page")
    assert r.status_code == 404 and "<h1>Not found</h1>" in r.text and "Back to the start" in r.text
    assert '<nav class="tabs"' not in r.text
    c = site.login("owner@example.com")                   # signed in: the navigation stays
    r = c.get("/no-such-page")
    assert r.status_code == 404 and '<nav class="tabs"' in r.text and "no-such-page" not in r.text
    assert c.put("/login").status_code == 405 and "allow" in c.put("/login").headers


def test_phone_bar_and_help_menu_hold_every_place(site):
    """One top bar everywhere: the tabs, the Help menu and the gear (the More menu is gone), on every signed-in page."""
    c = site.login("owner@example.com")
    for path in ("/", "/mailboxes/new", "/data/changes", "/help", "/feedback"):
        page = c.get(path).text
        bar = page.split('<nav class="tabs"')[1].split("</nav>")[0]
        assert "Digest" in bar and ">Settings<" not in bar and ">Today<" not in bar and "Projects" not in bar
        assert 'id="mmore"' not in page
        help_menu = page.split('id="hmenu"')[1].split("</details>")[0]
        for href in ('href="/getting-started"', 'href="/help"', 'href="/feedback?from='):
            assert href in help_menu, (path, href)
        assert 'id="gearBtn" href="/settings"' in page and 'href="/admin"' not in page
        assert 'action="/logout"' not in page.split("</header>")[0]       # Log out is under Settings > Account now
    settings = c.get("/settings").text
    assert 'action="/logout"' in settings and 'id="appearance"' in settings      # Account and Look hold what More held


def test_categories_editor_and_new_category_pill_have_no_inline_style_handlers_or_html_strings(site):
    """Slice 43: the Digest '+' pill and Settings > Categories are built with textContent; fields have labels."""
    from pathlib import Path
    c = site.login("owner@example.com")
    html = c.get("/settings").text
    assert 'id="spp-digest"' in html and 'data-category-editor' in html and "/static/m/categories.js" in html
    assert not re.search(r"\sstyle=|\son[a-z]+=\"|<script(?![^>]*\ssrc=)", html)
    js = Path("mailroom_web/static/m/categories.js").read_text() + Path("mailroom_web/static/m/digest.js").read_text()
    assert not re.search(r"\.(innerHTML|outerHTML)\s*[+]?=|insertAdjacentHTML", js)
    cat = Path("mailroom_web/static/m/categories.js").read_text()
    assert cat.count('"sr"') >= 1 and 'aria-invalid' in cat and 'role", "status"' in cat       # labelled fields, errors announced
    web = Path("mailroom_web/static/m/web.css").read_text()
    assert ".pill.add" in web and ".catcard" in web and "min-height:44px" in web.split("/* Your own categories")[1]


def test_tag_and_field_editors_have_no_inline_style_handlers_or_html_strings_and_44px_targets(site):
    """Slice 44: Settings > Disciplines and tags / Contact fields are built with textContent; tag chips in the
    contact panel are buttons with 44 px targets on a phone; colours reach the page only through custom properties."""
    from pathlib import Path
    c = site.login("owner@example.com")
    html = c.get("/settings").text
    assert 'id="spp-contacts"' in html and 'id="tagroot"' in html and 'id="fieldroot"' in html
    assert 'data-tag-editor' in html and 'data-field-editor' in html and "/static/m/tags.js" in html
    assert not re.search(r"\sstyle=|\son[a-z]+=\"|<script(?![^>]*\ssrc=)", html)
    js = Path("mailroom_web/static/m/tags.js").read_text()
    assert not re.search(r"\.(innerHTML|outerHTML)\s*[+]?=|insertAdjacentHTML", js)
    assert js.count('"sr"') >= 1 and "aria-invalid" in js and 'role", "status"' in js          # labelled fields, errors announced
    web = Path("mailroom_web/static/m/web.css").read_text()
    mine = web.split("/* Your own tags and contact fields")[1]
    assert ".tagchip" in mine and "min-height:44px" in mine and "var(--tagc" in mine
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsl", mine)                              # no hardcoded colours
    crm = Path("mailroom_web/static/m/crm.js").read_text()
    assert "setProperty(\"--tagc\"" in crm and 'aria-pressed="' in crm
