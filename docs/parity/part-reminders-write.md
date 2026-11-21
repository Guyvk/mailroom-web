# Parity: contact reminders and Write on a contact/opportunity (Mac vs web)

Mac source: `docs/mac-mailroom/source/build_app.py` (cited as M:line). Web: `mailroom_web/` (static/m/reminders.js = R, crm.js = C, pipeline.js = P, app.py = A, tenant.py = T, templates/m/settings.html = S).
Status: same / different / missing / web-only / needs-Guy. No code was changed.

Web model note: `Contact.follow_up` is FREE TEXT (`contacts.py` EDITABLE, limit 2000, may be "2026-11-21 call about X"), the Mac's is a bare YYYY-MM-DD. This drives several differences below.

## A. Data defaults and helpers

| # | Mac behaviour | web behaviour | status | fix note |
|---|---|---|---|---|
| 1 | `follow_up` defaults to `""`; a contact "has a reminder" iff non-empty (M:343, 4009) | `follow_up_contacts()` = visible contacts with non-empty follow_up, sorted by (follow_up, id) (T:448-451) | same | none |
| 2 | `today()` = local calendar day, compares YYYY-MM-DD strings, "not UTC" (M:4614-4620) | Cards: server computes local day in the user's tz (A:658-660) and R `words()` uses it. CRM/pipeline use `MrDates.todayIso()` | same | none |
| 3 | `isDue(date)` = date non-empty and `date <= today` (M:4620) | Cards (A:667): `c.follow_up <= local` as a STRING compare on the whole free text. "2026-11-21 call" > "2026-11-21", so a reminder with a note is not due on its day, only the next day. Text with no leading date ("call") is never due. CRM `isDue` uses the leading date only (C:119-120) so the CRM and the cards disagree | different | A:667 compare `follow_up[:10]` after validating the `^\d{4}-\d{2}-\d{2}` prefix, as `dueDate()` does in crm.js |
| 4 | `daysUntil` / `whenText`: today, tomorrow, "1 day overdue", "N days overdue", "in N days" (M:4622-4636) | Same words in C:123-134, P:124-134. R `words()` (R:42-47) has no "tomorrow" branch (d===1 gives "in 1 days") | different | R:42-47 add `d === 1 ? "tomorrow"`; pluralise |
| 5 | Card "when" is computed from a clean date | R `words(it.when, today)` is given the whole `follow_up` text. With a note after the date, `Number("21 call")` is NaN and the card reads "in NaN days" (overdue reminders with a note) | different | send only the leading date as `when` (A:672) |
| 6 | `reminderHint` empty: "Empty. Set a date and a reminder appears on the day." Set: "Due <when>. A reminder appears on the left on the day, and stays there until you press Done or set a new date." (M:4638-4642) | Empty text same. Set: "Due <when>. It shows in the Reminders column of the Pipeline and stays there until you clear it or set a new date." Extra line "No date at the start, so it never shows as due." for free text (C:135-140) | different | Use Mac wording (cards are on the left, not only the Pipeline column); keep the no-date line as web-only |
| 7 | `contactLabel` = display_name, else company, else "(unnamed contact)" (M:7931) | Cards: name, else email, else org_name, else "(unnamed contact)" (A:672). CRM: name, company, email, "(unnamed contact)" (C:112) | different (minor) | Card label order should be name, company; email is a web fallback |
| 8 | `last_sent` per contact: newest message YOU sent with the contact in To or Cc, over any of the contact's addresses; archive of 6 months; id, date, subject cut to 120 (M:265-312) | No last-sent concept. Card "Open mail" uses `contact_conversations()[1][0]`: the newest message of EITHER direction involving the contact (T:1151-1170, A:668-671). Can open a mail they sent you | different | Add a `last_sent_to(contact)` (newest sent row with a contact address in to/cc) and use it for contact Open mail and the opportunity fallback |
| 9 | `oppMailId` = the opp's own message_id, else the contact's `last_sent.id`, else "" (M:5259) | `project_mail_ids()` gives only the newest linked conversation message; no fallback to the contact's last sent (T:1436-1442, A:674-676) | different | Fall back to the contact's last sent message |
| 10 | `dueOpps` = every non-closed opportunity whose due is today or earlier, sorted by due; no next-step needed (M:5252-5255) | `next_steps_due` additionally requires `p.next_step` non-empty, excludes archived/deleted and final stages (T:1457-1463) | different | Drop the `and p.next_step` condition (an opp with a date and no step still reminds on the Mac) |
| 11 | No cap on how many cards show | `[:10]` per kind, for mail, contacts and opps (A:663, 666, 674) | different | Remove the caps, or show "and N more" |

## B. Reminder cards (the toasts on the left)

| # | Mac behaviour | web behaviour | status | fix note |
|---|---|---|---|---|
| 12 | Cards render on every tab, one per due contact and per due opp, in the shared toast stack, no timer, cleared only by Done or New date (M:4663-4743, comment 4653-4662) | Cards on every /m/ page for non-demo users (`data-cards="1"`, base.html:13), same toast host, no timer, removed by Done/New date (R:98-135) | same | none |
| 13 | Order: due opportunities first, then due contacts; each group by date (M:4678, 4704) | Order: "Back today" mail cards, then contacts, then opps (A:661-676) | different | Put opps first, then contacts, to match; mail cards are web-only (see 36) |
| 14 | Card list is redrawn after EVERY edit anywhere: set/clear a date in the panel, Done, undo, promote to an opp, delete (renderReminders called from setContactReminder, reminderDone, oppDateDone, M:4786, 4799, 5299, 5993...) | `show()` runs once at page load and after a card's own Undo (R:125-135, 74). It is not reachable from crm.js / pipeline.js, so setting a date on the CRM panel or Done on a pipeline opp does not add/remove cards until reload | different | Expose `window.MrReminders.refresh()` and call it after every follow_up/due write in crm.js and pipeline.js |
| 15 | Contact card: title "Reminder" + `rwhen` (whenText) (M:4721-4722) | Title "Reminder" + `rwhen` (R:81-83) (see 4/5 for wording defects) | same | none |
| 16 | Contact card body: name link (opens the contact docked beside the current tab, no tab switch), then " · company" if any (M:4723-4726) | Name link to `/m/crm?open=<id>` (navigates to the CRM tab), then " · org_name" (R:84-91, A:671) | different | Navigation moves the user away from the page (the Mac says that is the point of goContact, M:4040-4043); needs a docked contact panel on every page, or open in the same tab accepting the move |
| 17 | Contact card buttons: Open mail, Done, New date. No "Show card" (M:4727-4740) | Open mail, Done, New date, plus "Show card" link for contact and opp (R:111-113) | web-only (extra) | Drop Show card on contact cards; the name already opens it |
| 18 | Open mail: enabled when `last_sent.id`; title "Open the last mail you sent them — <Day D Mon, HH:MM>, <subject>"; disabled title "Nothing in the archive was ever sent to this address" (M:4719-4734, sentWhen M:11597) | Enabled = link to `/messages/<id>` with no title; disabled title "No mail on record for this" (R:99-102) | different | Add the title with date and subject; use the Mac disabled wording for contacts |
| 19 | Open mail with nothing to open (only reachable via script) toasts "Nothing to open / <label> No mail to this address in the archive." (M:4810-4818) | Button is a disabled `<button>`; no toast | n/a-equivalent | none |
| 20 | Done on a contact card: clears the date (and only it). Toast "Reminder cleared" / "<name> had <date>." with countdown 12 s and Undo; card disappears at once (M:6356-6375) | POST contact edit follow_up="" (R:94, A:995); card removed; toast title "Done", no text, auto-drops after 8 s, with Undo (R:35-38, 117-123) | different | Toast: title "Reminder cleared", text "<name> had <date>.", 12 s |
| 21 | Done on an opp card: `savePipeline({due:''})`, silent on success; card disappears; the opp and its next step stay (M:5567-5569, 4695-4697) | POST project edit due="" (R:95); card removed; toast "Done" with Undo | different (web adds a toast) | Optional: keep the toast but name it "Date cleared" |
| 22 | Done title attributes: contact "Clear the date. Only the reminder goes; the contact is untouched."; opp "Clear the date. The opportunity and its next step stay on the board." (M:4696, 4736) | Same strings in `DONE_HINT` (R:93-97) | same | none |
| 23 | New date on a contact card: switches to the CRM tab if needed, opens the contact, scrolls the Reminder field to the centre and opens the native date picker (M:6386-6398) | Opens a modal "New date" with the hint "Pick the day this comes back.", a date box with min = tomorrow, default tomorrow, buttons "Set date" / "Cancel" (R:49-70); POST sets the value; toast "New date" / "Back <date>." with Undo (R:128) | different | Decide: keep the modal (works on every page) but allow today and drop the min=tomorrow; or match the Mac and jump to the contact field |
| 24 | New date can set any date including today or a past one | min = tomorrow (R:55); the server (`update_contact`) has no such rule, so only the UI blocks it | different | Remove `inp.min` |
| 25 | Opp card has NO "New date" (buttons: Open mail, Done, Show card) (M:4692-4699) | Opp cards have New date (REDATE.opp, R:96) | web-only | Keep (harmless) or remove for parity; note it |
| 26 | Opp card: title "Next step" + rwhen; body: contact name link, " · " opp title, then a `tnext` div with the next step (M:4685-4690) | Title "Next step" + rwhen; body: the opp TITLE as the link (to `/m/pipeline?opp=`), `tnext` = next step; the contact name is not shown (R:81-91, A:674-676, who=p.title) | different | Show contact name (link to the contact) then " · " title, like the Mac |
| 27 | Opp Open mail: enabled iff `oppMailId`; title "Open the mail this is about" / "No mail on record for this" (M:4692-4694) | Link when `open` set (no title), else disabled "No mail on record for this" (R:99-102) | different | Add the enabled title; add the contact last-sent fallback (row 9) |
| 28 | Opp "Show card": opens the opp in the contact panel; title "Show the card in the contact panel" (M:4698-4699) | "Show card" link to `/m/pipeline?opp=<id>` (navigates) | different (navigation) | as row 16 |
| 29 | A localStorage failure toasts "Could not save" (M:4788, 6363) | Not applicable (server saved); failure shows "That did not work / Nothing was changed. Try again." (R:34) | web-only | none |

## C. Setting a date on a contact (CRM panel)

| # | Mac behaviour | web behaviour | status | fix note |
|---|---|---|---|---|
| 30 | Standard view has a "Reminder" row: native date input, a "Clear" button when set, hint line `reminderHint` (M:9359-9366). Always shown | Row shown only when the contact is not hidden; date input holds the leading date, the words after it are kept and shown in quotes before the hint; "Clear" button when set (C:640-646) | different (web keeps a free-text note; hidden contacts get no row) | Keep note; fine. Hidden-contact rule is a web choice |
| 31 | Changing the box writes through at once (no Save) via `setContactReminder`; no change = no-op (M:4778-4784) | `setReminder` posts at once, no-op when equal (C:877-881, 950-953). Clearing keeps the note (`setReminder(note)`) so Clear in the standard view does not empty a free-text follow-up that had a note | same (with web-only note handling) | Check: "Clear" (C:921) calls `setReminder("")` which wipes the note as well, while clearing the box keeps it; make both behave the same |
| 32 | Toast on set: "Reminder set" / "<label>\n<date> — <whenText>"; on clear: "Reminder cleared" / "<label>\nNo date on them now."; each with Undo (M:4793-4801) | Toast "Saved" / "Reminder set." or "Reminder cleared." with Undo (C:812-820, 880) | different | Use the Mac title and body lines |
| 33 | Undo restores the previous date and redraws panel, list, cards, Settings (M:4796-4801) | Undo posts the edit undo, reopens the contact, reloads the list (C:817); cards not refreshed (row 14) | different (cards) | row 14 |
| 34 | Edit form (Filing) has a follow_up field too (M:9666 default '') | `field("follow_up", "Reminder", ..., "Start with a date, like 2026-11-21, to see it become due.")` (C:740) | same | none |
| 35 | CRM list: a "Reminder" column only under the due/followup filters, text `<date> <i>whenText</i>` or "—", red when due; sortable, empty sorts last (M:8068-8070, 8145); filters "Has a reminder"/"Reminder due" (M:7984-7985) | Same filters, column, "—", due class, sort (C:258, 299-300, 316, 372-373; crm.html:26-27) | same | none |

## D. Settings > Reminders

| # | Mac behaviour | web behaviour | status | fix note |
|---|---|---|---|---|
| 36 | Section "Reminders", badge "N waiting" (people + mail), intro "Everything you have asked to be brought back, in one place: ..." with subheads "People" then "Mail" (M:10580-10603) | Section "Reminders", badge count of later+followups (S:5), one-line intro "Conversations you put off with Later, and people you set a follow-up date for. They come back on their day." No subheads; mail rows first, people after (settings.html:39-43) | different | Add "People" / "Mail" groups, People first, with the Mac paragraphs |
| 37 | People empty state: "No contact has a date on it. Open one and set <b>Reminder</b> in the panel." (M:4015-4016) | One shared empty: "Nothing is waiting for a day." only when both lists are empty (settings.html:43) | different | Per-group empty states |
| 38 | People row: name link (docks the contact), company in grey, tag "<date> · <whenText>" (red `due` when due), Open mail button, Done button; sorted by date (M:4017-4036) | Row: name link to `/m/crm?open=`, label "follow-up", date (day filter) + the note text, no when-text, no due styling, no company, no Open mail, no Done (settings.html:42) | different | Add whenText, due styling, company, Open mail, Done (reuse the card endpoints) |
| 39 | Settings list refreshes after Done/set (M:4787, 6362) | Page is server-rendered; Done not available there | missing | follows row 38 |
| 40 | Mail group wording: empty "Nothing is put off. Press **Remind me** on a message and pick a day."; "Nothing is waiting — every reminder set has already come back."; heading "Already back in the digest" (M:4052-4060) | web: "Nothing is waiting for a day."; no "already back" group; mail rows have an x to stop (settings.html:41) | different (belongs to the mail-reminder part, listed for completeness) | handled in the mail-reminders inventory |
| 41 | Trailing hint about contacts.json / apply_edits.py / mailroom.db (M:10605-10609) | none | n/a (Mac-implementation text) | do not copy |

## E. Pipeline Reminders column (contact parts)

| # | Mac behaviour | web behaviour | status | fix note |
|---|---|---|---|---|
| 42 | First column lists `contactReminderList` cards (dashed edge): name link (docks contact beside board), `whenTag(follow_up)`, company line, buttons "Make it an opportunity" (title "Write down what this is about and the next step. The date moves onto the opportunity.") (M:5452-5470 area) and a trailing Open mail on the card (last_sent) | Same name link/whenTag/company/promote button; trailing control is a "Contact" link, no Open mail (P:275-282). Text-only follow-up shown as a `pnext` line (web-only) | different | Replace the "Contact" link by Open mail with last-sent (rows 8, 18) |
| 43 | Promote: opens the new-opportunity dialog with due = the contact's date, message_id = contact's last sent, `clearFollowUp` (M:5700-5710); on add the contact's date is cleared, toast "On the board" / "<title>\nIn <stage>." with Undo that deletes the opp and restores the date (M:5960-6010) | `promoteContact` seeds due (leading date) and notes (free text), `clearFollowUp`; message_id not seeded; on add clears follow_up; toast "On the board" / "<title>\nIn <stage>." with Undo that also puts the date back, with a "Only half undone" fallback (P:538-542, 505-535) | different (no message_id from last sent) | Seed message_id from the contact's last sent (row 8) |
| 44 | Pipeline sub-line and empty states for the column | web has its own counts line "N reminder(s), N live, N closed" (P:322) and an empty state text (P:306-307) | n/a | covered in the pipeline-board part |

## F. Opportunity "When" (due) as a reminder

| # | Mac behaviour | web behaviour | status | fix note |
|---|---|---|---|---|
| 45 | Opp view shows "When <day> <whenTag>" (tag omitted when closed) (M:5655) | `row("When", fmtDay + whenTag)` (P:651) | same | none |
| 46 | Opp editor "When" date box saves as you go through `editOpp` (M:6350) | `saveField` posts on change; toast "Saved" / "<title>\nWhen saved." with Undo (P:732-745) | same (toast details belong to the pipeline part) | none |
| 47 | An invalid/odd date is whatever the date input gives | server `clean_due` silently turns anything that is not a real YYYY-MM-DD into "" (projects.py:24-33): a bad value clears the date without saying so | web-only | Reject with 422 instead of clearing |

## G. Write on a contact / opportunity (a NEW message)  -- all rows Needs Guy

CLAUDE.md invariant 5 allows web sends only as a reply to a stored message, plus the one automatic welcome mail. The Mac "Write" is the first send that is not a reply. Web has no equivalent anywhere (searched app.py, pipeline.js, crm.js, templates: no new-message route or "Write to" button). Recorded for the owner's decision; no code to change until decided.

| # | Mac behaviour | web behaviour | status | fix note |
|---|---|---|---|---|
| 48 | `writeSection` sits in the opp panel (card view and form), under the details, above the file drop (M:4848-4858, 5674, 6137) | absent (P:4-6 header says Write is left out) | needs-Guy | Owner decision |
| 49 | Button label "Write to <contact label>" (title "Write them a message — to <address>"); with no email: disabled, "No email address to write to", title "No email address on this contact" (M:4849-4855) | absent | needs-Guy | as above |
| 50 | Folds open a block: "Send from…" account select (accounts that have a key and are not pending setup; label = address), Subject input (max 200), Message textarea, "Send…" button and "to <address>" (M:4860-4882, 4840-4843). Account is always picked by hand, never guessed | absent | needs-Guy | as above; the web would also need an SMTP-capable-mailbox filter and the existing "can_send" check |
| 51 | Recipient: the contact's primary email only; no address box; server re-reads the address and refuses if it differs from what was confirmed (M:4824-4832) | absent (replies take the recipient from the stored original, invariant 5) | needs-Guy | A new-message path needs its own recipient rule (contact primary email) written into invariant 5 |
| 52 | Draft is kept in memory per opp (`WRITE_DRAFT`: open flag, account, subject, body) across panel redraws, gone with the tab; the block opens/closes with `toggleWrite` and focuses Account if empty, else Subject (M:4836-4838, 4884-4900) | absent | needs-Guy | as above |
| 53 | Send… validates: missing list "It still needs an account to send from, a subject, a message." in modal "Not ready to send" (M:4915-4929) | absent | needs-Guy | as above |
| 54 | Confirmation modal "Send this message?": to, from, subject, message preview (links rendered plain), a HTML-links note depending on the "Clickable links" pref, and "It goes in thirty seconds. Until then the notification on the left has an Undo; after that it is gone and cannot be taken back." Buttons "Send it" / "Cancel" (M:4930-4951) | absent. Replies use a review page and `confirm=yes` (invariant 5), which is the closest model | needs-Guy | Reuse the reply review page + confirm=yes + outbox undo window |
| 55 | After Send it: attempt recorded locally first (`noteAttempt`), POST with confirm:true; on success clears draft and closes the block; toast "Sending to <to>" / "From <from>\n<subject>" with a 30 s countdown and "Undo send" and "Send now" (M:4954-4978) | absent (the web reply flow has its own undo window and Send now) | needs-Guy | Reuse outbox/UNDO_SECONDS |
| 56 | On failure: attempt marked failed, words put back into the form, sticky toast "Not sent" / "<message>\n\nYour message is still in the form." with "Dismiss" (M:4979-4987) | absent | needs-Guy | as above |
| 57 | Undo send: cancels the queued row, drops the toast, refills the form, toast "Not sent" / "Pulled back. Your message is in the form on the opportunity again."; if too late, toast "Too late" (M:4990-5006) | absent | needs-Guy | as above |
| 58 | Send now (shared with replies): skips the rest of the 30 s; toast "Sent" ("To ..., cc ..., subject") or "Not sent now" / "... If its thirty seconds were already up, it has gone anyway - check Sent in Settings." (M:6607-6626) | exists for replies only (`send_now_outbox`, invariant 5); no contact/opp entry point | needs-Guy | as above |

## Summary

Rows: 58. same 10 (1, 2, 12, 15, 22, 31, 34, 35, 45, 46), different 29, missing 1 (39), web-only 4 (17, 25, 29, 47), n/a 3 (19, 41, 44), needs-Guy 11 (48-58).

Top 10 differences (by user impact):
1. Free-text `follow_up` breaks the cards (rows 3, 5): a reminder with a note is not due on its day (string compare, A:667), and overdue ones read "in NaN days" (R:42-47). This is a real bug, not just wording.
2. Reminder cards are not refreshed after edits made on the CRM or Pipeline pages (row 14); the Mac redraws after every change.
3. Contact "Open mail" opens the newest message in EITHER direction, not the last mail you sent them, and has no tooltip with date/subject (rows 8, 18).
4. Opportunity cards show the opp title, not the contact name; opp Open mail has no contact-last-sent fallback (rows 9, 26, 27); due opps need a next step to show (row 10).
5. Settings > Reminders people rows lack due styling, whenText, company, Open mail and Done; no People/Mail groups or per-group empty states (rows 36-38).
6. Toast wording: Done ("Done" vs "Reminder cleared / <name> had <date>.", 8 s vs 12 s), set/clear ("Saved / Reminder set." vs "Reminder set / <label> <date> - <when>"), row 20, 32.
7. New date is a modal limited to tomorrow or later; Mac jumps to the contact's date field and allows any date (rows 23, 24).
8. Name/Show-card links navigate away from the current page; the Mac docks the contact beside what you are on (rows 16, 28).
9. Card order and caps: Mac shows opps first with no cap; web shows mail, contacts, opps, capped at 10 each (rows 11, 13).
10. Write on a contact/opportunity (new message) does not exist on the web (rows 48-58): Needs Guy because invariant 5 limits sends to replies; the reply review + confirm=yes + outbox undo path is the model to reuse if approved.
