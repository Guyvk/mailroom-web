# Simple start: build plan (18 December 2026)

Source: the audit page of 18 Dec 2026. Guy answered all 40 points: 39 yes, 1 note. Full text of every point (now, why, fix, where, safety cost): `docs/simple-start-points.json`, by id. The `fix` text is what was approved, plus the notes below.

Target, site form to first Digest with a Gmail address: 1 mail, 3 screens, 2 things to type, 1 choice (it was 2, 8, 5, 3).

## Guy's notes and what they mean
- **a1** "Make it an onboarding sequence that people can get back to later." After sign-in: straight to Connect. Then a short "Getting started" list (connect a mailbox, morning mail, starter sets, password) that shows what is done, can be skipped at any point, sits as one card on the first Digest, and stays reachable from Settings and Help after it is closed or finished.
- **a14** "Ask once on the first digest." No morning mail for a new account until it answers. Yes/no card, asked once; time zone taken from the browser. Existing accounts keep what they have.
- **a15** "If you know they need it, add it; if not, not." New accounts: Music industry only comes with the Music starter set.
- **b10** "Make it the same as my offline app." Checked 18 Dec: button, steps and message are already identical to the Mac's `trackOpp`. Nothing to build; do not change it.
- **c4** "You pick the right word." Digest (not Today), CRM (not Contacts), bucket (not category or pile), Log in (not Sign in; keep "Sign in with Microsoft/Google", their own button names), opportunity (not project, where the thing is an opportunity). Where the Mac app's own label differs, the Mac's label wins. Words a user set themselves are never touched.

## Not built, on purpose
- **a4**: approved advice is road A now (app passwords, better form); Google mail access only once people pay. No work now.
- **b1**: build the warning and un-handling. Keeping the text of a failed reply changes rule 5 and was set apart as a separate decision: do not build that part.

## The builds
| PR branch | Points | Starts |
|---|---|---|
| (PR #139) | f1-f5 | built, landing |
| simple-start-site | c1, c2, c3, a13 (site part), c5 (site part) | now |
| simple-start-signin | a6-a12 | after #136, #139, #140 |
| simple-start-onboarding | a1, a2, a3, a5, a13 (app part), a14, a15, a16 | after #136, #139, #140 |
| simple-start-failures | b1-b5, b14, b12, b13 | wave 2 |
| simple-start-app | b6-b9, b11 | wave 2 |
| simple-start-words | c4, c5 (app part) | last: it touches every template |

The site must not promise what is not live: site text about the new start describes today's app, and is uploaded together with the app changes it depends on.

## Rules for every builder
1. Read CLAUDE.md first. Changing a numbered rule is allowed only as far as an approved point says so (a6: rule 6; a13: rule 21; b14: rule 30). Then change the rule text and its test in the same PR. Everything else in the rules stands, rule 32 above all: existing accounts' settings and labels never change.
2. Pages never reveal whether an address has an account or a password.
3. a8 code: 6 digits, stored hashed, 5 tries, 10 minutes, only in the browser that asked, dead as soon as the link or code is used; a try limit per address and per IP.
4. a5 lookup: only the domain leaves the server, short timeout, falls back to today's form, never blocks the page; name it in the privacy text. Fetch provider settings only from a fixed known source, never from a URL the typed domain controls.
5. Features that exist in the Mac app keep its look and wording unless a point says otherwise.
6. Only simple-start-signin may add a migration (0030). Every other branch does without one, or says in its PR why it cannot.
7. Plain short words in all texts. Invented data in tests and screenshots.
8. New tests for every point. Screens must work at 375 px wide.
9. Draft PR, small commits, push after every point so a stopped run can be continued. Builders never merge: a separate cloud gate on the exact commit comes first.
10. The 39 copy points (c5) are in `docs/simple-start-copy-points.md`: a read-only report, not checked line by line. Verify each against the app before changing a sentence.
11. b14: an earlier version is in commit a0dba32 (reverted in e705358); tests/test_encryption.py:240 changes with it.
12. The PR text lists: points covered, numbered rules changed, migration number or none.
