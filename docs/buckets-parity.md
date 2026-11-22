# Buckets: Mac app vs web Digest (behaviour inventory)

Source of the Mac behaviour: `docs/mac-mailroom/source/build_app.py` (`render()`, `bucketOf`, `correct`, `fixHtml`,
`flip`, `goBucket`, `markStuck`, the `.bhead`/`.pill` CSS). "Web before" was exercised in headless Chromium at 390 px
against a seeded database (`tests/test_browser_buckets.py` runs the same steps and fails on the old script).

| # | Behaviour | Mac | Web before | Status before | Web now |
|---|-----------|-----|------------|---------------|---------|
| 1 | Which buckets, in what order | Needs you, Money & admin, Security, Events, then reading/unsorted (+ Music, Product as the owner's own) | The user's own categories (starter set = the Mac's names, colours, notes; Music/Product are user categories) | same | same |
| 2 | One decider for a row's bucket | corrections, then rules, then fallback | `Sorter`: corrections, own categories + rules (position order), AI pick, catch-all. `digest.py` only supplies the built-in kind; `today.build_today` runs every row through the Sorter (the lead in the task was already fixed) | same | same |
| 3 | Waiting-on-you placement | Needs you is decided first; a stated correction still wins | Waiting rows ignored corrections: "Wrong bucket?" on a Needs-you mail stored nothing visible, the row never left | **different** | fixed: a correction moves a row out of Needs you |
| 4 | File mail INTO Needs you | offered in the picker | not offered, server answered 404 | **missing** | fixed (picker offers it; the row joins Needs you) |
| 5 | "Wrong bucket?" picker | every bucket except the one the mail is in | every bucket except Needs you, including the current one | **different** | same as Mac |
| 6 | Reach of a correction | this message / everything from the address / everything from the domain (narrowest wins) | sender only | **missing** | all three; stored in the existing corrections list (`#id`, address, `@domain`), no migration |
| 7 | Row moves at once, no reload | yes | **did not move until reload**: the open picker counted as "editing", so the refreshed list was held back (and re-held every 5 s) | **different (the "not working at all")** | fixed: picker closes, list redraws |
| 8 | Next mail from that sender | lands in the new bucket | server side yes; page only after reload (see 7) | different | same as Mac |
| 9 | Undo a move | toast Undo | toast Undo | same | same (now also undoes domain/message reach) |
| 10 | Toast wording | "Moved to X. Everything from A goes here from now on." / "This message only." | fixed wording, no reach | different | same words |
| 11 | Pills: count, hide, jump | pill shows only buckets with mail, count = visible mail; dot hides/shows; label jumps; hiding is in memory only | same, but the label of a hidden bucket did nothing | different (minor) | label un-hides and lands under the header (Mac `goBucket`) |
| 12 | Sticky section bar | bar sticks under the page header, underline once floating (`markStuck`, `--hdr` measured) | CSS only: `--hdr` never measured on the Digest, no `.stuck` | different | measured, `.stuck` toggled |
| 13 | Section header: colour dot, name, count, `top ↑`, note | yes | yes | same | same |
| 14 | New / rename / delete / reorder category | not on the Mac Digest (eight fixed buckets) | "+" pill, Settings > Categories (undoable) | web extra | unchanged; a new category with a rule receives mail on the Digest (tested) |
| 15 | Later (put off) mail | not drawn, still found by search | same | same | same |
| 16 | Counts in lede / sub | need, unread of shown, search counts | same | same | same |
| 17 | Page title / tab counts | none | none | same | same |
| 18 | Hide state saved | no (in memory) | no | same | same |
| 19 | AI sorting | none on the Mac | optional, below corrections and rules | web extra | skips mail any correction covers (now includes domain/message) |

Not exercised in this pass: thread folding, Handled, Remind me, replying (covered by earlier parity work and `test_parity_*`).
