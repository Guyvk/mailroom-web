# Parity, sub-area B: reminders

Mac source: `docs/mac-mailroom/source/build_app.py` 3656-4067 (Remind me sheet, month picker, Settings list), 4607-4821
(reminder cards), plus the row tag/button (2998-3037). "Before" was measured by driving the web with headless Chromium at
390 px (`tests/test_browser_reminders.py` now repeats it). Status words: same / different / missing / web-only.

| # | Behaviour | Mac line | Web before | After |
|---|-----------|----------|------------|-------|
| 1 | Remind me button on every row; opens a sheet titled "Remind me about this" | 3029, 3946 | same | same |
| 2 | Sheet intro ("leaves the digest until the morning of the day you pick ...") | 3722 | same wording | same |
| 3 | Four chips Tomorrow / Saturday / Monday / In a week, day under each ("10 Nov"); duplicates dropped (Friday) | 3772-3794 | different: "Sat 10 Nov", wrapped to two rows | same, one row |
| 4 | Month calendar, weeks start Monday, month and year, arrows "The month before / after", today ringed, past days disabled ("That morning has already gone by") | 3796-3828 | missing (native date box) | same. Extra: days more than a year ahead are disabled ("More than a year away") because the server refuses them |
| 5 | Chip and calendar day highlight the same pick; redrawn in place | 3846-3860 | different | same |
| 6 | Summary line: "Pick a day. It comes back that morning." then "Back on **Thursday 10 November** ..." | 3830-3836 | different ("Comes back on Thu 10 Nov.") | same, except the tail: Mac says "at 07:00, before the day's first fetch", web says "first thing in the morning" (see Needs Guy) |
| 7 | Existing reminder: "Currently due back **day**." or "It came back on **day**. Picking a date puts it off again."; sheet opens on that month with the day picked | 3703-3716 | different (one fixed sentence) | same |
| 8 | "Bring it back now" for any row that has a reminder (waiting or back) | 3693 | different (waiting only) | same |
| 9 | Remind me with no day: bad toast "No day picked" / "Nothing was put off - pick a day in the calendar and press Remind me." | 3902 | different (warn "Pick a day") | same |
| 10 | Saved: ok toast "Put off until 10 Nov" / "subject, then Back on Thursday 10 November, in the same place." + Undo | 3910 | different | same (no time of day, see 6) |
| 11 | Undo of a put-off removes the reminder, the row returns | 3913 | same | same |
| 12 | Failure: "Not put off" ... "The message is still in the digest." | 3917 | different (generic) | same (server error text not shown) |
| 13 | Bring back: toast "Reminder cleared" / "subject, then Back in the digest now." + Undo that puts the old day back, even a day already past | 3922-3943 | different ("Back now", no undo) | same (server: `restore=yes` accepts a past day up to 400 days back) |
| 14 | Row waiting (only seen in a search): tag "until 10 Nov" (title "Put off on <date>. Only a search shows it before then.") and button "Until 10 Nov", highlighted (title "Back on <day> - press to change it or bring it back now") | 2999-3037 | missing | same |
| 15 | Row that came back: tag "back", title "You put this off on <date> until <day>. This is it coming back." | 3004 | different (no title) | same |
| 16 | A search also finds what is put off; lede "N put off until later"; sub line "N put off until a morning you picked, listed under Settings -> Reminders" | 4392-4427 | same | same |
| 17 | Settings > Reminders badge "N waiting" (people + waiting mail) | 10583 | different (row count) | same |
| 18 | Settings intro, "People" and "Mail" groups with the Mac sentences | 10584-10608 | missing (one sentence, flat list) | same. The footnote about contacts.json / apply_edits.py / mailroom.db is Mac-only machinery, left out |
| 19 | Mail rows: two lines (subject / "sender - put off <date>"), tag "<date> - in N days", button "Bring it back" | 3984-4002 | different (one line, x button, no sender) | same |
| 20 | "Already back in the digest" list: "came back <date>", button "Clear" | 4045-4050 | missing | same |
| 21 | Empty states: "Nothing is put off. Press Remind me on a message and pick a day." / "Nothing is waiting - every reminder set has already come back." / "No contact has a date on it. Open one and set Reminder in the panel." | 4015, 4040-4044 | different ("Nothing is waiting for a day.") | same |
| 22 | People rows: name link, company, date tag "<date> - in N days / N days overdue" (warn colour when due), Open mail (last mail you SENT them; grey with the Mac's title when none) and Done | 4008-4030 | different (link and date only) | same |
| 23 | Done on a person clears only the date; toast "Reminder cleared" / "<name> had <date>." + Undo | 6356 | different (generic "Done") | same, on the card and in Settings |
| 24 | Contact card: "Reminder" + "today / N days overdue", name link, company, Open mail / Done / New date | 4690-4730 | different (extra Show card, no company) | same. New date opens the contact; the Mac also opens its date picker (needs `crm.js`, CRM builder's file) |
| 25 | Opportunity card: "Next step" + when, contact name link, title, next-step line, Open mail / Done / Show card; Open mail falls back to the last mail sent to the contact | 4640-4680, 5259 | different (title as name, a New date dialog, no fallback) | same |
| 26 | Mail that came back is NOT a card | 4607+ | different (web made a "Back today" card per mail) | same (removed from `/m/api/due`) |
| 27 | Card has no timer; only Done / New date clears it | 4611 | same | same |
| 28 | Mail reminders are stored on the server, per user, tenant-scoped | 3668 | same | same |
| 29 | Reminder keeps subject and sender after the archive has aged past the message | 3952 | different | still different: web reads them from the stored (sealed) message, so a reminder whose mail was purged at 12 months drops out of the list. Reminders reach at most a year ahead, so only very old mail is affected. A new sealed column would need a migration, not done |
| 30 | Pipeline "Reminders" column listing put-off mail | 5350, 5480 | missing | still missing: `pipeline.js` belongs to the CRM/pipeline builder |
| 31 | Hour a reminder returns: 07:00 local | 3677 | different: start of the day in the user's zone | different, kept (see Needs Guy) |
| 32 | Phone width | - | not checked | checked at 390 px: no sideways scroll on the sheet, Settings or cards |

Also fixed on the way: typing in the search box before the first load finished threw "Cannot read properties of null
(reading 'mailboxes')" (render guard in `digest.js`); removed `web.css` rules that made the quick chips wrap.

## Needs Guy
- Return hour: the Mac brings a reminder back at 07:00 local; the web at 00:00 of that day. Moving to 07:00 would shift
  every existing reminder by seven hours. Keep, or switch?
- Calendar functions (build_app.py 3343-3655): not touched, not built.

## Tests
`tests/test_parity_b.py` (API and JS source), `tests/test_browser_reminders.py` (`-m browser`, 390 px). No migration.
