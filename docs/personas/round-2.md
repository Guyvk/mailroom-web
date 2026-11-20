# Persona lab, round 2 (20 Nov 2026)

Same lab and made-up people as round 0 and 1. All 206 task runs passed (round 1: 200). Scores below are the builder's own estimate from the measured results (no separate reviewer per persona this round), so read them as rough: average of persona means **5.86 -> 5.98** (+0.12, under the 0.3 bar: one plateau round).

## Top 3 frictions fixed (general, no persona-specific code)

1. **Search skipped mail put off until later, then said "Everything is handled. Nothing is waiting on you."** Search now also lists matching put-off messages (sender and subject) and the empty line while searching reads "No message here matches your search." (`today.py`, `carbon.py`, `digest.js`.)
2. **"Words" task failed for a person who hid the Projects tab** (lab bug: the word can't show on a hidden tab). The lab now checks the word was kept in that case.
3. **Contrast**: the muted grey and the blue of the selected Settings link sat at 4.3-4.48:1. Both now clear 4.5:1 (`mac.css`). Axe colour-contrast hits: 164 -> 60 over the same runs. The visual compare still passes.

## Still open

- Remaining 60 contrast hits, trade words and English-only interface (needs Guy's decision: translate the interface?), tab count 0 against "1 opportunity live", long Settings on the phone, dates as `2026-11-13 03:13`.

| Person | Tasks done | Clicks | Keys | Seconds | Wrong turns | Axe | found what i owe | sorted my mail my way | tracked my work my way | words made sense | phone use | Mean |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| creative | 24/24 | 100 | 358 | 59 | 0 | 6 | 9 | 6 | 6 | 4 | 6 | 6.2 |
| consultant | 24/24 | 104 | 350 | 62 | 0 | 6 | 8 | 6 | 6 | 5 | 6 | 6.2 |
| pr | 24/24 | 100 | 382 | 59 | 0 | 6 | 9 | 6 | 5 | 4 | 6 | 6.0 |
| jobseeker | 22/22 | 96 | 372 | 54 | 0 | 6 | 8 | 6 | 5 | 4 | 6 | 5.8 |
| academic | 24/24 | 100 | 374 | 58 | 0 | 8 | 8 | 7 | 5 | 5 | 6 | 6.2 |
| nonprofit | 22/22 | 96 | 380 | 56 | 0 | 4 | 8 | 6 | 5 | 3 | 6 | 5.6 |
| family | 18/18 | 72 | 208 | 48 | 0 | 6 | 8 | 6 | 4 | 4 | 6 | 5.6 |
| founder | 24/24 | 100 | 360 | 58 | 0 | 6 | 9 | 6 | 7 | 6 | 6 | 6.8 |
| lowvision | 12/12 | 0 | 902 | 34 | 0 | 8 | 7 | 6 | 5 | 5 | 5 | 5.6 |
| trades | 12/12 | 50 | 182 | 29 | 0 | 4 | 9 | 6 | 5 | 3 | 6 | 5.8 |

Average of the persona means: **5.98**

| Task | Done (of runs) | Typical failure |
|---|---|---|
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
| search | 10/10 |  |
| hide | 18/18 |  |
| words | 8/8 |  |
