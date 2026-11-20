# Persona lab, round 1 (20 Nov 2026)

Same lab, same made-up people as `round-0.md` (read its limits first). Before: average of persona means **5.36**. After: **5.86** (+0.50).

| Measure | Round 0 | Round 1 |
|---|---|---|
| found what I owe | 7.7 | 7.7 |
| sorted my mail my way | 5.9 | 6.1 |
| tracked my work my way | 4.4 | 5.3 |
| words made sense | 4.3 | 4.3 |
| phone use | 4.5 | 5.9 |

Tasks done: 160 of 174 task runs in round 1 (round 0: about 152 of 174 after the lab fixes); the phone "new work" and "search" tasks that failed on every phone now pass.

## What was fixed (general, no persona-specific code)

1. **Phone Pipeline was about 1,700 px wide.** `pipeline.js` sets the board to six 272 px columns inline, which beat the phone stylesheet, so the browser zoomed the page out: the New opportunity sheet sat low with its Add button off screen, and the phone rules stopped matching. The phone rule is now `!important`. (Friction 1 of round 0.)
2. **Digest search on the phone.** The header slot was hidden on the Digest; search and Fetch new mail now show under the tabs, like Contacts and Pipeline already did.
3. **Your own word on the Pipeline page.** The heading and the "+ New ..." button follow the word the user chose; the default stays "Pipeline" and "+ New opportunity" (Mac look unchanged). The words in the dialogs and card text (about 34 strings in `pipeline.js`) are not done.
4. Lab: search checks a person who has written; "hide a tab" runs last and hides Projects; tighter checks.

Tests: `tests/test_personas.py` (stylesheet rules stay, own word reaches the Pipeline page).

## Frictions still open, ranked

1. **Search by a sender's name** still reports "Nothing matches" for creative and founder (and then says "Everything is handled. Nothing is waiting on you", which is untrue). Needs a look at `digest.js` `matches()` and what the page was showing; not fixed this round.
2. **Trade words** (CRM, Digest, "+ Opp", opportunity, Disciplines, threads): only the Pipeline page heading and button follow the user's word so far; five personas also write in other languages and the UI is English only.
3. **Tab count 0 against "1 opportunity live"** on the Pipeline.
4. **Settings is long**: 18 links first on the phone; board steps and categories are deep inside.
5. **Contrast** (axe color-contrast on almost every page).
6. Five look-alike buttons per mail (wrap on the phone), dates as `2026-11-13 03:13`, an Invoices category that does not get its own pile on the Digest.

## Scores and measures

| Person | Tasks done | Clicks | Keys | Seconds | Wrong turns | Axe | found what i owe | sorted my mail my way | tracked my work my way | words made sense | phone use | Mean |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| creative | 22/24 | 100 | 358 | 58 | 2 | 18 | 8 | 6 | 6 | 4 | 6 | 6.0 |
| consultant | 24/24 | 102 | 350 | 59 | 0 | 20 | 8 | 6 | 6 | 5 | 6 | 6.2 |
| pr | 24/24 | 98 | 382 | 56 | 0 | 20 | 8 | 6 | 5 | 4 | 6 | 5.8 |
| jobseeker | 22/22 | 96 | 372 | 54 | 0 | 18 | 8 | 6 | 5 | 4 | 6 | 5.8 |
| trades | 12/12 | 50 | 182 | 29 | 0 | 10 | 8 | 6 | 5 | 3 | 6 | 5.6 |
| academic | 24/24 | 100 | 374 | 58 | 0 | 20 | 7 | 7 | 5 | 5 | 6 | 6.0 |
| nonprofit | 22/22 | 94 | 380 | 52 | 0 | 18 | 8 | 6 | 5 | 3 | 6 | 5.6 |
| family | 16/18 | 70 | 208 | 45 | 2 | 14 | 8 | 6 | 4 | 4 | 6 | 5.6 |
| founder | 22/24 | 100 | 360 | 57 | 2 | 18 | 8 | 6 | 7 | 6 | 6 | 6.6 |
| lowvision | 12/12 | 0 | 902 | 35 | 0 | 8 | 6 | 6 | 5 | 5 | 5 | 5.4 |

Average of the persona means: **5.86**

| Task | Done (of runs) | Typical failure |
|---|---|---|
| search | 6/10 | the person's name does not show |
| words | 6/8 | the tab does not carry my word |
| owed | 18/18 |  |
| start | 18/18 |  |
| digest_category | 18/18 |  |
| category | 18/18 |  |
| board | 16/16 |  |
| tag_contacts | 16/16 |  |
| project | 16/16 |  |
| morning | 18/18 |  |
| reply | 18/18 |  |
| later | 14/14 |  |
| hide | 18/18 |  |

Plateau rule: round 1 raised the average by 0.50 (needs 0.3), so rounds 2 to 6 stay open.
