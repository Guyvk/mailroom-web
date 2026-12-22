# Mailroom web: design (slice 22, phone first)

Mailroom is used in the browser, on a phone as much as on a computer. Every
screen is designed at 390 px first and then allowed to grow. This file is the
source for layout, type, colour and navigation; the tokens live in
`mailroom_web/static/style.css` and `tests/test_design.py` checks the numbers
below against that file.

## Principles

1. **The thumb does the work.** On a phone the things pressed most (Today,
   Reply, Done, Later, Undo, Send) sit in the lower two thirds of the screen or
   in the bottom bar. Nothing important needs a stretch to the top corner.
2. **One column, no sideways scroll**, from 320 px up. Long addresses and
   subjects wrap or are cut with an ellipsis; tables turn into stacked cards.
3. **Three actions on a row, the rest under More.** Reply, Done, Later. The
   rare ones (never needs a reply, wrong pile, theme, log out) open in a sheet.
4. **Every press target is at least 44 x 44 px.** Buttons, bar items, sheet
   openers, form fields, tick boxes. Links inside a sentence are the one exception.
5. **Blue means "you can press this"** and nothing else. State is said in
   words first, colour second (Unread, Waiting 3 days, Could not sync).
6. **Plain words.** No hosts, file names or developer words on a normal screen.
7. **Works without scripts.** Sheets are `<details>`, forms are real forms,
   buttons are real `<button>`s with labels. Scripts only add keys and comfort
   (Escape closes a sheet, one sheet open at a time).
8. **Calm.** Motion is one 160 ms slide for a sheet, and none at all when the
   device asks for reduced motion.
9. **Nothing new to load.** No framework, no web fonts, no inline script or
   inline style (the Content-Security-Policy forbids them).

## Type scale

System fonts only (`--font`, `--mono`). Sizes in px; body never goes under 16
on a phone so iOS does not zoom into a field.

| Token | Size / line | Used for |
|---|---|---|
| `--t-h1` | 22 / 1.25 (26 from 768 px) | page title |
| `--t-h2` | 18 / 1.3 | section title |
| `--t-body` | 16 / 1.5 | text, fields, buttons |
| `--t-small` | 14 / 1.45 | hints, secondary lines |
| `--t-label` | 12 / 1.4, mono, uppercase, +0.05em | counts, small labels |

## Spacing scale

`--s1` 4, `--s2` 8, `--s3` 12, `--s4` 16, `--s5` 24, `--s6` 32, `--s7` 48 px.
Page gutter is `--s4` (16) on a phone and `--s5` (24) from 768 px. Corners are
4 px (sheets 12 px on top), outlines 1 px. `--tap` is 44 px.

## Colours

**The source is Guy's Mac app** (`docs/mac-mailroom/design/`: `README.md`, `DESIGN.md` = Kinetic
Utility, `mac-app.css`, two mockups). The web app uses the Mac app's token names and values, in
`mailroom_web/static/style.css`: a pale ground, white cards, 4px corners (`--r`, with `--r-sm` 2px,
`--r-md` 6px, `--r-lg` 8px), 1px outlines instead of shadows, one action blue (`--accent`) spent only
on things you can press, a slate main button (`--primary`). Fonts `--font-display`, `--font-body`
(Geist, then Inter, then the system sans) and `--font-mono` (JetBrains Mono) for small labels, counts
and dates; local fonts only. **No rule hardcodes a colour**: every colour is a token, several alphas
are an RGB triple (`--warn-rgb`, `--good-rgb`, `--chat-rgb`, `--error-rgb`).

Slice 36 takes the Mac's own values for the two that slice 22 had darkened: `--btn-line` is the Mac
`#94a3b8` (dark `#3d5170`) and `--muted` the Mac `#5b6b82`. This is a deliberate trade made at the
owner's request ("make it look the same"): the light outline is 2.6:1 on white (WCAG asks 3:1 for
the edge of a field), so a field is still found by its label, its size and its focus ring (3:1), not
by the outline alone; `--muted` text stays above 4.5:1 on the page ground and on cards (4.3:1 on the hover and well surfaces `--surface-high`, `--surface-lowest`). Everything
else in the token blocks is the Mac file's.

Contrast ratios are against the background named; text needs 4.5:1 (AA),
field outlines and focus rings 3:1.

| Token | Light | Dark | Contrast (light / dark) |
|---|---|---|---|
| `--bg` (the page ground) | `#f8f9ff` | `#0d1420` |  |
| `--surface-lowest` (wells, column header) | `#eff4ff` | `#0a1019` |  |
| `--surface` (cards, header, bar) | `#ffffff` | `#131c2b` |  |
| `--surface-high` (hover) | `#f4f7ff` | `#1a2537` |  |
| `--surface-highest` (selected tab, toast, section list hover) | `#e5eeff` | `#223146` |  |
| `--border` (dividers, decoration only) | `#e2e8f0` | `#243247` |  |
| `--border-strong` (stronger divider) | `#c6c6cd` | `#33455f` |  |
| `--btn-line` (field and button outlines, the Mac values) | `#94a3b8` | `#3d5170` | 2.6 / 1.9 on bg (see above) |
| `--btn-line-hover` (outline on hover) | `#475569` | `#6b83a6` |  |
| `--btn-fill` (button fill) | `#ffffff` | `#16202f` |  |
| `--ink` (text) | `#0f172a` | `#eaf1ff` | 17.0 / 16.3 on bg |
| `--muted` (quiet text) | `#5b6b82` | `#8fa3bd` | 4.6 / 7.2 on bg |
| `--muted-bright` (secondary text) | `#334155` | `#c3d2e6` | 10.4 / 11.1 on surface |
| `--primary` (main button fill, selected tab text) | `#0f172a` | `#ffffff` |  |
| `--on-primary` (text on primary) | `#ffffff` | `#0d1420` | 17.9 / 18.5 on primary |
| `--accent` (links, things you can press, focus) | `#2563eb` | `#5b8dff` | 4.9 / 5.9 on bg |
| `--accent-bright` (accent on hover) | `#1d4ed8` | `#8ab0ff` |  |
| `--indigo` (same as accent) | `#2563eb` | `#5b8dff` |  |
| `--error` (errors) | `#ba1a1a` | `#ffb4ab` | 6.5 / 10.1 on surface |
| `--warn` (amber text) | `#92400e` | `#f5c563` | 7.1 / 10.6 on surface |
| `--chat-ink` (done, ok) | `#15803d` | `#5ee08d` | 5.0 / 10.2 on surface |
| `--indigo-ink` (indigo text) | `#4338ca` | `#a9c1ff` | 7.9 / 9.6 on surface |
| `--indigo-ink-dim` (indigo, quiet) | `#6366f1` | `#7d9ce0` |  |
| `--primary-hover` (main button on hover) | `#1e293b` | `#e2e2e2` |  |
| `--tick-off` (switched-off tick) | `#cbd5e1` | `#31435c` |  |
| `--muted-dim` (disabled hints) | `#94a3b8` | `#5f7593` |  |
| `--hot` (dot of the Waiting on you bucket; its card border is `--hot-line`) | `#00e599` | `#00e599` |  |

Pile dots (`--pile-*`) and the 2px stage line on a project card (`--stage-*`) are decoration beside a
word, never the only sign.

Light is the default. Night mode is light, dark or match the system, kept in the browser and applied
before first paint by `theme.js` (no inline script). Dark is **one block of colour overrides** on
`:root[data-appearance="dark"]`; the system choice is resolved to light or dark by the script, so the
CSS has one dark block. The attribute is `data-appearance`, not `data-theme` (extensions set that).
The Theme button is under More. `color-scheme` is set so date pickers and selects follow.

## The Mac shell (slices 35 and 36)

Slice 35 moved the colours; slice 36 copies the Mac app's **structure and measurements**
(`docs/mac-mailroom/design/mac-app.css`, screenshots at 1440 x 900 compared side by side in
`docs/screens/mac-match/`). From 900 px:

- **Header:** 60 px, padding 14 28, glass bar with a 1px bottom line. Wordmark 22px/700 with
  letter-spacing -0.04em ("Mailroom" in the accent). Tabs are 30 px high (padding 7 15, 14px/500,
  the current one 600 on `--surface-highest` with a 1px border and a 4px corner), each with a mono
  11px count where there is one (Contacts, Projects: `nav_counts` from `TenantScope.nav_counts`).
  Right side: a 140 x 32 search box (it searches Contacts) and one 13px/500 outlined button that
  belongs to the page (Mailboxes; "+ New opportunity" on the pipeline), then More. Settings shows
  neither, like the Mac.
- **Lede** 32px/600, first sentence in the accent, the rest in ink (`.lede-rest`); `sub` 15px.
- **Today:** pills 34 px high (dot 9, mono count 12/600); each bucket has a head (coloured dot,
  20px name, mono count, "top" link) and a quiet note; a message is a card (1px border, 4px
  corner, `--hot-line` border for the Waiting bucket): 36px round avatar with initials, name 16px/600,
  mono 11px tags (mailbox, UNREAD, how long it waits), date in mono, subject 16px, one line of
  snippet 14px muted, and small equal-weight buttons on the right (`.act`: 12px, 30 high, 2px corner,
  1px `--btn-line`; Reply, Done, Later, More; no filled primary).
- **Contacts:** toolbar of 41px fields on `--surface-lowest`, a mono count, then a table card: header
  row on `--surface-highest` (mono 11/600 caps), rows padded 12 16, columns name 16/600, company 13
  muted, address mono 12.5, last contact as a tag at the right.
- **Projects:** columns 272 px wide, gap 12, the board scrolls sideways; column = `--surface-lowest`
  panel with a mono caps label and count; card padding 14 15 13 with a 2px stage line, title
  14/600, contact and organisation 12.5 muted, a mono NEXT label and the step, small 24px buttons.
- **Settings:** a 212 px list card ("ALL SETTINGS" with All / None, bold section names) and folded
  section cards (head padding 15 20, 17px/600 name, mono badge, + / minus). Morning mail starts open.
- **Cards beside the list** (contact, project): the same panel, with mono caps section labels.

On a phone (390 px) the same tokens, type, tags, avatars, cards and outlines, but slice 22's rules
stay: bottom bar (no counts), 44 px targets, one column, no sideways page scroll, the board is the
grouped list, Today shows the pills under the people.

Still different from the Mac, by design (no behaviour or route changes): no "Fetch new mail" button
(a manual fetch is per mailbox, under Mailboxes), no "+ New contact" (contacts come from mail), no
row checkboxes or bulk bar, no left-hand reminders float, a message does not open in place or fold
into threads, and the pipeline has no Reminders column.

## Breakpoints

- **Phone: up to 767 px** (designed at 390, safe down to 320).
- **Tablet: 768 px and up.** The bottom bar becomes links in the top bar;
  narrow cards are centred; forms keep one column.
- **Desktop: 1000 px and up.** A person row becomes one line (who, subject,
  mailbox, age, actions). Content is at most 1040 px wide.

## Navigation

**Phone: a bottom bar.** Chosen over a top menu because Mailroom is opened
one-handed in the morning and the thumb rests at the bottom; a top bar or a
"hamburger" puts every move at the far corner. The bar is fixed, 56 px high
plus the device's safe area, and has at most four places:

`Today` · `Mailboxes` · `Feedback` · `More`

- Feedback is in the bar itself during the beta: it must be on every screen
  and one press away (slice 24). The floating Feedback button stays from 768 px.
- **More** opens a sheet from the bottom: Settings, Your data, Help, Admin
  (admins only), Theme, the address you are signed in as, Log out.
- The current place is marked with `aria-current="page"`, bold ink and a bar on top.
- Signed out there is no bar: only the brand and Theme at the top.
- Demo: `Digest` · `CRM` · `Pipeline` · `Help` · `More` (Theme, Leave the demo), with the Demo banner
  and Buy button on top of every screen.

**768 px and up:** the same links sit in the top bar (Today, Mailboxes,
Settings, Your data, Help, Admin) with More as a small menu on the right
(Theme, address, Log out).

A "Skip to the content" link is the first thing a keyboard reaches.

## Sheets

One pattern for everything that hides behind a press (Later, More on a row,
Wrong pile, the bar's More): a `<details class="sheet">`. On a phone the panel
slides up from the bottom edge, over a dimmed page; pressing the dimmed page,
the opener again or Escape closes it. From 768 px it is a small menu under its
opener. Only one is open at a time.

A sheet covers the spot that opened it, so three things keep a second press
harmless: the bar's More sheet sits above the bar (More itself stays visible
and closes it; Log out is never under the thumb by accident), every sheet ends
with a Close button, and presses in the first 400 ms after a sheet opens are
ignored. What a row sheet does (Later, never needs a reply, another pile) can
always be undone from the message that follows.

## Keys (desktop)

Kept as they were: `j` / `k` next and previous person, `r` reply, `e` done,
`l` later (opens the sheet and moves to its first button), `/` piles, `?`
help. New: `Escape` closes an open sheet or the help. Keys never fire while
typing in a field. The line that lists the keys is hidden on touch screens.

## Screens

For each: what the person does on a phone, what must be seen without
scrolling at 390 x 844, what is under More, and how it grows.

### Today (`/`)
- **Does:** reads who is waiting, presses Reply, Done or Later per person.
- **Without scrolling:** the title with the count, any "could not sync" or undo
  message, and the first three people with their three buttons.
- **390:** each person is a block: name and how long they wait on line one,
  subject (two lines at most, the whole line opens the message) on line two,
  mailbox on line three, then one row of buttons: Reply (blue), Done, Later,
  More. The buttons share the width so the thumb finds them in the same place
  on every row. Under the list: what is set for later, "Everything else", the
  piles as pills (44 px high), and when each mailbox was last checked.
- **Under More (on a row):** "Never needs a reply from this sender".
- **768:** same blocks, buttons keep their natural width on the right.
- **1280:** one line per person; keys shown.
- Empty state says "You are done." First run shows one card: Add a mailbox.

### Piles (`/piles/...`)
- **Does:** skims what else came in; sometimes moves a sender to another pile.
- **Without scrolling:** Back to Today, title, first six rows.
- **390:** name, subject, mailbox, and a "Wrong pile?" sheet with one button per pile.
- **Grows:** one line per row from 1000 px.

### Message (`/messages/n`)
- **Does:** reads, then replies or goes back.
- **Without scrolling:** subject, who and when ("2 days ago"), start of the text.
- **390:** text wraps, never scrolls sideways. Reply and Back are a bar that
  sticks to the bottom of the screen above the tab bar, so Reply is always
  under the thumb however long the mail is.
- **Grows:** card at most 720 px, buttons at the end of the card.

### Reply, review, undo (`/messages/n/reply`, `/outbox/n`)
- **Does:** writes, checks, confirms, can undo.
- **Without scrolling (compose):** who it goes to and the writing box.
  From, Subject and the message being answered are folded under "Details".
- **390:** the box is 8 lines; Review is a full-width blue button under it,
  the AI draft button and Cancel below. Review page: recipients, the text, a
  tick box with a 44 px target ("Yes, send this reply"), Send full width, Back
  to edit under it. After Send: the seconds left and one big Undo button, full
  width, in the middle of the screen. Final states are one sentence each.
- **Grows:** card at most 720 px; buttons side by side.

### Later
- **Does:** picks Tomorrow, Next week or a day.
- **390:** a sheet from the bottom with two big buttons, then "Or pick a day"
  with a date field and its button. After choosing, Today shows the message
  "Back on ..." with Undo right on it.

### Mailboxes (`/mailboxes`)
- **Does:** checks they sync, adds one, fixes one.
- **Without scrolling:** "n of 5 used", Add a mailbox, the first two mailboxes.
- **390:** one card per mailbox: name, address (wraps), status in words, any
  problem in red, then Edit and Sync now side by side.
- **Grows:** buttons move to the right of the title from 768 px.

### Connect (`/mailboxes/new`, two steps)
- **Does:** one box (the address) and Continue. Then, for Gmail, iCloud, Yahoo and
  Fastmail, two screens on one page. Screen 1 "Connect your Gmail": the address as text
  with a small Change link, one line, a small drawn picture (HTML/CSS, no logo, no
  screenshot), one main button "Get the code at Google" and a quiet "I have the code".
  The Google links open Google's account chooser first, so the code is made for the right
  account. Screen 2 "Paste the code": the address again ("For name@gmail.com", with
  Change), one plain visible box (not a password box), Connect, a
  folded "Google shows no code?", one grey line, Back. A paste of exactly 16 letters
  connects by itself; fewer letters show a message in the browser. A refused code comes
  back on screen 2. Outlook is one screen with Sign in with Microsoft. Other providers
  are one screen: Password and Connect (server boxes only when the domain lookup found
  nothing). No Test connection, Cancel or Advanced on add (they stay on Edit). All the
  words are per-provider data in `providers.py`. Without scripts both screens show one
  under the other and the form still works.
- **Without scrolling (375 px):** the address, the picture and the Google button.
- **Grows:** card at most 720 px; the picture is one row from 480 px.

### Settings (`/settings`)
- **Does:** sets the morning mail time, switches AI drafts.
- **390:** two short forms, each with its own Save. Reached through More.

### Your data (`/data`, `/data/changes`)
- **Does:** downloads everything, or deletes everything.
- **Without scrolling:** what is kept, and Download my data.
- **390:** Download is a full-width blue button. Delete is at the very end,
  red outline, behind typing the word "delete". The list of changes is stacked
  (state, mailbox, when, counts), one line each from 768 px.

### Admin (`/admin`)
- Used by the owner, mostly on a computer, but must not break on a phone.
- **390:** counts are two-column lines; the measures table becomes one small
  card per user id with the column name before each value; forms stack.
- **1280:** the table is a table.

### Help and legal
- Reading pages: one column, at most 720 px, 16 px text, links in the text.
  Help's provider list is full-width buttons. The legal pages keep their
  "Draft" note and a row of pills to move between them.

### Demo (`/demo`)
- **Does:** presses Start the demo, then uses the Digest, CRM and Pipeline like anyone else.
- **390:** the Demo banner (not fixed, so it does not eat the screen) with Buy
  Mailroom; a bar of Digest, CRM, Pipeline, Help, More. A reply ends on "Your reply went nowhere".

### Feedback (`/feedback`)
- **Does:** types what happened, maybe adds a picture, presses Send.
- **Without scrolling:** the box and Send.
- **390:** one field, one optional file field, full-width Send.

### Sign in, verify, link sent, unlock
- **390:** one card, one field, one full-width blue button. No bar.
  Verify is a single button ("Sign in to Mailroom").

### Errors, deleted, unsubscribe, check-in stop
- One card, one sentence, one way back. Signed in, the bar (and the Demo
  banner) stay, so a wrong address is never a dead end on a phone. The page is
  the same whatever address was asked for.

## Accessibility checks

- Every field has a `<label for>`; every button has text; the unread dot has
  hidden text; the document has `lang`, one `<h1>`, landmarks (`header`,
  `nav` with names, `main`, `footer`).
- Focus is always visible: a 3 px ring in `--accent`, 2 px away from the control.
- `prefers-reduced-motion: reduce` removes the sheet slide.
- The browser journey tests run axe-core (WCAG 2 A and AA rules, bundled, no
  network) on every page at both sizes, in light and in dark, and check that no
  page scrolls sideways at 320, 390 and 1280 px.
