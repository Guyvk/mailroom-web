# Parity: CRM contact drawer, Mac vs web

Mac = `docs/mac-mailroom/source/build_app.py` (cited `M:line`). Web = `mailroom_web/static/m/crm.js` (`W:line`), `app.py` (`A:line`), `tenant.py` (`T:line`), `contacts.py` (`C:line`), `carbon_crm.py`, `templates/m/base.html`.
Out of scope: chat/WhatsApp/AI profile block (M:8776-9091). Status: same / different / missing / web-only.
Web differences that follow from the server model (writes go to the server with an Undo toast; the Mac keeps a local draft in localStorage until "apply") are marked `different (by design)` where the user-visible result is the same.

## 1. Phone numbers (M:8639-8730)

| # | Mac behaviour | Web behaviour | Status | Fix note |
|---|---|---|---|---|
| 1 | `formatPhone` (M:8666) regroups a number per country (+351 3-3-3, +31 mobile 1-2-2-2-2 or area 2-3-4, +44, +49, +32, +33, +34, +1); `00` becomes `+`; a trunk 0 after a country code is dropped; `ext/x/toestel N` is kept as ` ext N`; a number with no country code is only tidied | No formatting anywhere. `phone` is stored as typed after whitespace collapse (C:75, `LIMITS phone` 100) | missing | Port `formatPhone` into crm.js, or do it server-side in `clean_fields` (intake already has `clean_phone`, `intake.py:70`, which could be reused) |
| 2 | Formatted on leaving the box (`onblur="normalisePhone"`, M:8724, M:9060), never while typing | None | missing | Same, on `change` of `#f_phone` |
| 3 | Phone is a LIST: the box holds comma-separated numbers, each formatted on its own and joined with `, `; stored as an array (M:9557 `edit` splits on `,`) | One string, one input, `maxlength=100` (W:~738). The view makes ONE `tel:` link from the whole string (W:631), so two numbers become one dial link with all digits joined | different | Split on `,` in the view, one row/link per number (as M:9246). Decide whether `Contact.phone` stays a string (join with `, `) |
| 4 | Edit hint under Phone: "Comma separated. Reformatted when you leave the box." (M:9060) | No hint | different | Add the hint once 1-3 exist |
| 5 | View: `Phone` row, one `<div><a href="tel:digits">` per number (M:9246) | One link (W:631) | different | see 3 |

## 2. Panel modes, open, close (M:8636-8660, 8729-8775, 9815-9822, 9830-9990)

| # | Mac behaviour | Web behaviour | Status | Fix note |
|---|---|---|---|---|
| 6 | Two modes: view (default on open) and edit; a new contact starts in edit (M:8693 comment, M:9673) | Same: `mode` view/edit; new contact opens in edit (W:836-842) | same | |
| 7 | `enterEdit` redraws and focuses `#f_display_name` (M:8699) | `enterEdit` focuses `#f_name` (W:787) | same | |
| 8 | `leaveEdit` goes back to view keeping the draft; used by Escape out of the form (M:9955) | No `leaveEdit`. After Save the view returns (W:812); there is no way to leave the form without Save, Revert or closing | missing | Escape in edit: step back to view first (saving when there is a draft, like the Mac guard), second Escape closes |
| 9 | Escape: if a dialog is open, picks its safe action (runs its `fn`); else in edit (existing contact) one step back to view; else guarded close (M:9945-9958) | Escape: closes dialog without running the safe action; else `closeContact()` straight (saves a draft, W:961-967). No step back to view | different | As 8. Also run the safe action's `fn` on Escape (matters only for dialogs whose Cancel has a `fn`; none in the drawer today) |
| 10 | `e` key opens Edit when a contact is shown and focus is not in a field (M:9962) | No shortcut | missing | Add keydown `e` (not in INPUT/TEXTAREA/SELECT, no modifier, mode view, `detail.id !== null`, not hidden) |
| 11 | `openContact` resets draft, address-row counter; mode view; opens drawer; re-renders list (M:8741) | `openContact` fetches `/m/api/contacts/{id}` (A:975), resets draft, mode view unless `quiet` (W:558) | same (by design: fetch) | |
| 12 | `openDrawer`: on the CRM tab a scrim covers the page; on other tabs the drawer DOCKS beside the page (`body.docked`) (M:8758) | The drawer exists only on `/m/crm` and the pipeline page; scrim always on (W:555). `body.docked` CSS exists (mac.css:825) but crm.js never sets it | different | Only matters if the drawer is opened from Today/Digest on the same page; today web navigates to `/m/crm?open=` instead (digest.js:401). Acceptable; note only |
| 13 | Clicking anywhere outside the drawer (not a dialog/toast/scrim) saves and closes, unless the click opened something else; text selection started inside is not "away" (M:9895-9925) | Only the scrim click closes (W:903) and saves | different | The scrim covers the page on the CRM tab, so the visible result is mostly the same. Not the same when docked (see 12) |
| 14 | `closeContact` clears state, hides scrim, removes docked class, re-renders (M:9815) | `closeContact` (W:573); closing in edit with a draft saves first, then closes; a failed save keeps the panel open | same | |
| 15 | `guard()` on close/open-other: no draft = proceed; draft on NEW contact asks "This contact has not been created" with "You have filled in N field(s) but not pressed Create contact. Closing now discards them." and buttons Create it / Discard / Keep editing (M:9857-9872); draft on existing = `saveContact()` then proceed | New form with draft asks "Discard this contact?" / "It has not been saved yet. Nothing is added unless you press Save." with Discard / Keep editing (W:569). Existing draft saved then proceed (W:580, 941) | different | Words differ and web has no "Create it" button. Use the Mac wording and the three buttons (Create it runs `createContact` then proceeds) |
| 16 | `guardedOpen(id)`: opening the already-open contact does nothing (M:9928) | `guardedOpen` is only called when `id !== CUR` from the row click (W:937); `data-open` links (org, new-people duplicate) call `openContact` directly, bypassing the guard and any unsaved draft | different | Route `[data-open]` through `guardedOpen` (W:911) so a draft is saved first |
| 17 | `beforeunload` warns when a NEW contact has a draft (M:9937) | None | missing | Add `beforeunload` when `newFormDirty()` |
| 18 | Opening a contact while another's draft exists: Mac saves it locally first | Web saves it to the server first and only then opens (W:943); if the save fails (e.g. 422) the other contact does not open and a "That did not work" toast shows | same (by design) | |

## 3. Edit form (M:9038-9091 `editFields`, `field` M:8706)

| # | Mac behaviour | Web behaviour | Status | Fix note |
|---|---|---|---|---|
| 19 | Section heading "Who" then Name; Job title and Company on one row; Location with placeholder "City, country" (M:9049-9062) | Same order, headings and placeholder (W:720-727) | same | |
| 20 | Kind select: person / organisation / unknown, shown as "unknown" (M:9065) | Same options; "unknown" is labelled "not sure yet" (W:730) | different | Words differ; web matches the list filter wording ("Not sure yet"). Keep, but decide once |
| 21 | Discipline select next to Kind, filled from the Settings disciplines list; a value not on the list stays and reads "X (not in Settings)" (M:9066, 5193) | No Discipline on a contact. Web contacts have `tags` instead (tag picker, W:684) and discipline exists only on projects (`models.py:542`) | missing (by design? web replaced it with tags) | Owner decision: the web invariant 28 tags replace it on contacts. Note the Mac "Filed" view row lists discipline, kind, stage; web lists kind and tags |
| 22 | Heading "How to reach them": Addresses editor (see section 4), Phone, Links | Heading same; Email (new) or "Email addresses" textarea (existing), Phone, Links (W:735-739) | different | see section 4 |
| 23 | Links: comma separated input, stored as array, hint "Comma separated." (M:9061) | Textarea, one link per line, hint "One web address per line (https://…)." (W:739); server keeps only `http(s)://` lines, max 10, 300 chars each (C:48) | different | Words and separator differ. Web silently drops a line that is not `http(s)://` (e.g. `www.x.com`) with no message. Fix: accept `www.` (add `https://`) and tell the user what was dropped |
| 24 | Heading "Filing": Stage (free text, hint "Free text from the sheet. Nothing branches on it.") then Confirmed button (M:9071) | Heading "Filing": Tags picker, Reminder text field, Confirmed button (W:741-746). No Stage | missing (Stage; spreadsheet field) | Stage is a spreadsheet column; skip unless owner wants it |
| 25 | Confirmed is a button, `aria-pressed`, label "✓ Confirmed" / "Mark as confirmed", hint "You have verified this contact. Press again to withdraw that." / "Press this once you have checked the person yourself. Never set by the matcher." (M:9578, 9564) | Same labels. Hint when off reads "...Mailroom never sets it." (W:745). Toggle redraws the whole form (`drawContact`, W:869) instead of updating the button in place, so focus leaves the button and any scroll within the drawer may jump | different | Change the off-hint to the Mac wording ("Never set by the matcher.") or keep web wording on purpose. Update the button in place like M:9578 |
| 26 | Reminder is NOT in the edit form (view-mode control only, M:9362) | Reminder is also a free-text field in the edit form with hint "Start with a date, like 2026-11-21, to see it become due." (W:743) | web-only | Web follow-up is free text that may start with a date (C:19, `dueDate`); Mac is a date only. See rows 49-51 |
| 27 | Notes: section "Notes" + textarea labelled Notes (M:9085) | Same (W:749) | same | |
| 28 | Custom contact fields | "More about them" section (text/date/link/phone/choice) after Confirmed (W:747) | web-only | |
| 29 | Field `oninput` records a change, marks the field `.changed`, a value equal to the stored one removes the draft entry; compare is exact (M:9557, `sameField`) | `onField` compares after trimming and normalising CRLF (W:802) | different | Web ignores whitespace-only edits; harmless, note only |
| 30 | `edit('phone'/'links')` stores arrays split on `,` (M:9560) | All values are strings; links split server-side | different (by design) | |

## 4. Addresses (M:9091-9265)

| # | Mac behaviour | Web behaviour | Status | Fix note |
|---|---|---|---|---|
| 31 | Addresses field: one row per address, each with an email input (`type=email`, placeholder `name@example.com`), a free-text tag input (datalist suggestions) and two mini buttons `primary` and `×` (M:9158) | One textarea "Email addresses", one address per line, `rows=3`; hint "One address per line. The first one is the main address. Add, correct or remove lines, then Save (you can undo it)." (W:735). A NEW contact has a single Email input "Optional. One address; more arrive with your mail." (W:733) | different | Build the row editor (add/remove/primary) for existing and new contacts. At least allow several addresses on a new contact |
| 32 | Per-address label (free text, e.g. personal/business), seeded with `personal`, `business`, plus every label ever typed (`knownTags`, `TAG_SEED`, M:9104); labels follow their address when promoted, removed or merged; shown in view as a small chip after the address (M:9244) | No address labels (no model field, no UI) | missing | Needs a new column or table (sealed, per address). Owner decision; touches the export and key rotation |
| 33 | `+ Add an address` button adds a blank row and focuses it (M:9183 `addAddress`, M:9250) | No button; the user adds a line | missing | with 31 |
| 34 | `primary` button on every non-first row moves it to the top; disabled on the first (title "This is the primary address" / "Use this one first instead") (M:9171, 9232) | Primary = first line; user must retype/reorder | missing | with 31 |
| 35 | `×` removes a row; disabled when only one row remains (title "The last row stays; clear it instead") (M:9217, 9171) | Delete a line | missing | with 31 |
| 36 | Blank rows and duplicates (case-insensitive) dropped on the way to the draft, not while typing; a row containing "a@x, b@x" is split into two with the same label; `splitAddresses` splits on `,` and `;` (M:9115, 9194) | Server splits on newline, `,`, `;`, lower-cases, dedupes (T:~872) | same (result) | |
| 37 | An existing stored `email` like "one@x, two@x" is shown as two rows and rewritten only on Save (M:9115) | Not applicable (addresses are rows of `contact_emails`) | same (n/a) | |
| 38 | Address validation: browser `type=email` only; a saved address is not otherwise checked | Server regex `[^@\s]+@[^@\s]+\.[^@\s]+` else 422 "That does not look like an email address"; at most 10 ("At most 10 addresses per contact"); an address of another contact (hidden too) is refused 409 "That address already belongs to another contact" (T:~860-880) | web-only | The 409 is the web's guard against two contacts sharing an address. The toast reads "That address already belongs to another contact. Nothing was changed." (W:80). Consider saying WHICH contact (name) so the user can merge instead |
| 39 | Hint under the Addresses field: with an address "The primary is the address a reply goes to. Tag them anything you like — what you type here is suggested on every other contact."; new + empty "Optional, but then give it a name."; empty with candidates "Empty. Accept a candidate below, or type one."; empty "Empty. Type one if you know it." (M:9150) | Different single hint (see 31) | different | with 31 |
| 40 | Edit-state: the whole Addresses box is marked `.changed` when `email`, `alternate_emails` or `email_tags` differ (M:9140) | `.changed` on the textarea field (W:806) | same | |
| 41 | View: one `Email` row listing every address (primary first) as `mailto:` links, each with its label chip (M:9238) | One `Email` row, `mailto:` links, primary first, no chips (W:628) | different | chips depend on 32 |
| 42 | The "From the import" block shows `alt addresses` | "From your mail" block shows `alt addresses` (W:~763) | same | |
| 43 | Primary address of a merged-in contact comes along as an alternate, never promoted unless the primary is empty (M:7783-7800) | Merge moves all `contact_emails` rows (T:~1090) but never sets `keep.email` when `keep` had none; `_address_list` then shows the addresses with no primary (T:872) | different | In `merge_contacts` set `keep.email` to the first moved address when `keep.email` is empty |

## 5. Candidates and calendar (M:9425-9470, 9592-9625)

| # | Mac behaviour | Web behaviour | Status | Fix note |
|---|---|---|---|---|
| 44 | Candidate addresses (matcher proposals): block "N candidate address(es)" in edit, each with confidence, message count, first-last seen, evidence; buttons "Use this address" and "Not them" (M:9425); view shows "N candidate address(es) waiting — press Edit to accept one." when there is no email (M:9334) | None. Web has no matcher candidates; contacts come from two-way exchanges (invariant 23) | missing (by design) | No action unless candidates are added to the model |
| 45 | `acceptCandidate` promotes the candidate to primary and keeps the old primary as an alternate (M:9592); `rejectCandidate` writes through with toast "Candidate removed" / "Gone from X. It leaves the store when you apply." and Undo (M:9610) | None | missing (by design) | |
| 46 | Calendly meetings block (count, first, last, matched via, cancelled, dates) (M:9456) | None; no calendar source | missing (Mac-only source) | |
| 47 | "Merged from N record(s)" block: lists absorbed records with address, button "Undo merge" any time until apply (M:9473) | Nothing in the drawer. Merge is done from the bulk bar; Undo is a toast for 30 s (`MERGE_UNDO_SECONDS`, C:15; W:497-520); afterwards the merge cannot be undone and the card shows no sign it was merged. The list Status column shows "+N" (carbon_crm.py:34) | different | Add the "Merged from N records" block to the drawer; undo window is a deliberate web rule (30 s), say so in the block |

## 6. View mode (M:9210-9300 `viewFields`, `metPoint`)

| # | Mac behaviour | Web behaviour | Status | Fix note |
|---|---|---|---|---|
| 48 | Empty fields are left out; no rows at all: "Nothing recorded yet beyond the name. Press Edit to fill it in." (M:9295) | Same text (W:648) | same | |
| 49 | Job title under the name as a subtitle; Company, Location rows (M:9217) | Same; Company is a link to the organisation contact when one is linked (W:625) | same (+ web-only org link) | |
| 50 | `Met` row: a link `https://maps.apple.com/?ll=lat,lon` from the intake form becomes a button "Where we met" opening Google Maps (M:9206, 9262) | No `metPoint`; intake form stores no map pin on the web (no `maps.apple` in the code) and a link of that shape would show as a plain link | missing | Only needed if the web intake form gets a location pin. Otherwise n/a |
| 51 | `Links` row: `https://` stripped for display, opens in a new tab (M:9270) | Same (W:632) | same | |
| 52 | `Filed` row: discipline, kind (not `unknown`), stage, "confirmed" chip (M:9275) | Kind (not unknown), tags (each with its own colour), "confirmed" chip (W:635) | different | discipline/stage replaced by tags, see 21, 24 |
| 53 | `Reminder` row with a date box (opens the picker on click), a Clear button when set, and a hint line from `reminderHint` ("Empty. Set a date and a reminder appears on the day." / "Due today. A reminder appears on the left on the day, and stays there until you press Done or set a new date.") (M:9358, M:4638) | Date box (picker via click, W:932), Clear button, hint line: empty hint identical; set hint reads "Due X. It shows in the Reminders column of the Pipeline and stays there until you clear it or set a new date." or "No date at the start, so it never shows as due." (W:135); the words after the date are shown in quotes before the hint (W:644) | different | Words differ on purpose (web has no left-hand reminder cards); the free-text follow-up with a date prefix is web-only |
| 54 | Reminder writes straight through, no Save; toast "Reminder set" / "Reminder cleared" with body "<name>\n<date> — due in N days" / "No date on them now."; Undo restores the previous value (M:4778) | Writes straight through (A:992, W:877); toast title "Saved", text "Reminder set." / "Reminder cleared.", Undo via edit-undo (W:812) | different | Use titles "Reminder set"/"Reminder cleared" and the body with the name and `whenText` |
| 55 | Changing the date keeps nothing else (date only) | Date box keeps the words after the date (W:947) | web-only | |
| 56 | Notes row: addresses in notes are clickable, newline becomes `<br>` (M:9318, `linkifyNotes` M:9752) | Same regex and output (W:143) | same | |
| 57 | While a contact has an unconfirmed edit: dState says "saving…" / "edited locally, not yet applied" / "stored" in view mode (M:9650) | No state text in view mode (footer hidden, W:781) | different (by design) | Web saves immediately, nothing is "not yet applied" |

## 7. Blocks under the fields (drawContact M:9425-9530, oppsBlock M:6027)

| # | Mac behaviour | Web behaviour | Status | Fix note |
|---|---|---|---|---|
| 58 | `Pipeline` section with "+ New" (opens a new-opportunity dialog for this contact), "No opportunity with them yet." / "...on the board.", opportunities sorted open first then by due date, closed last; then "Archived · N" (M:6027) | Section and "+ New" link to `/m/pipeline?new=<id>`; same empty words; order is newest first (`order_by Project.id.desc()`, T:1429) | different | Sort open before closed, then by due ascending, as M:6028 |
| 59 | `oppLine` text: "Closed · outcome" or stage, "next <date>" or "archived <date>", " — next step" (M:6045) | Same shape; the archived line says only "archived" with no date (W:589) | different | Add the archive date (needs it in `_project` JSON) |
| 60 | Only in view mode; hidden in edit (M:9418) | Same (W:757) | same | |
| 61 | "From the import" block: id, match, seen, messages, alt addresses, sheet rows, optional evidence, "Also at this company: <links>" (M:9494). Hidden when opened from the board, and for hand-made contacts | "From your mail": seen (first → last), messages "N from them, N to them", alt addresses, source (imported_from) (W:759). No "Also at this company" | different | Web has no matcher fields. "Also at this company" is missing; could be derived from `org_contact_id` |
| 62 | Dup block "Might already be in your CRM" at the top in view for hand-added contacts, with Open / Merge into them / Not the same person (M:8514) and a modal "Already in your CRM?" on load (M:8537) | Handled in the CRM "New people" list before the entry becomes a contact (W:208). The drawer of a contact shows no dup block | different (by design) | The web decision point is the New-people row (invariant 29) |
| 63 | Chat drop block, delete block: "Delete contact" asks to type a word (M:8329) | "Not a contact" button asks "Remove X?" with Remove contact / Cancel; Undo toast; "Restore contact" for hidden (W:884, 772) | different (by design) | Web never deletes (hides); matches invariant 23 |
| 64 | Conversations (waiting on you, recent) | "Conversations" section with links to messages (W:605) | web-only | |

## 8. Saving, reverting, creating (M:9628-9822)

| # | Mac behaviour | Web behaviour | Status | Fix note |
|---|---|---|---|---|
| 65 | Footer: Save (disabled with no changes), Revert; shown only in edit/new. Save reads "Create contact" for a new one and is always enabled; Revert reads "Cancel" for new, "Discard changes" with changes, "Revert to stored" without (M:9628) | Footer same; Save always reads "Save" and is disabled with no draft even for a new contact; Revert reads "Start over" for new (W:782) | different | Labels: Save -> "Create contact", Revert -> "Cancel" for new. Enable Save on new even with an empty draft so the error shows (see 69) |
| 66 | State text: new "not created yet"; edit "N unsaved change(s)" / "no changes yet" (M:9645) | Edit: same; new: shows the same counts (no "not created yet") (W:784) | different | Add "not created yet" for new |
| 67 | Edit button hidden while editing | Same, and hidden for a hidden contact (W:780) | same (+ web-only guard) | |
| 68 | Save of an existing contact: `notesToLinks` first, then stored; panel returns to view, list re-renders; NO toast on success (M:9758) | POST edit (A:992), panel returns to view, list reloads; toast "Saved" with Undo (W:812) | different (by design) | The Undo toast is the web's replacement for Revert-after-save |
| 69 | New contact without name and email: modal "Needs a name or an address" / "A contact with neither cannot be told apart from any other. Fill in at least one." [OK] (M:9719) | Server 422 "Give the contact a name, a company or an address" shown as a toast "That did not work: ... Nothing was changed." (T:~960, W:80). Web accepts a company alone, the Mac does not | different | Use the Mac modal wording before posting. Keeping "company alone is enough" is a harmless superset |
| 70 | `createContact` makes id `hand-<slug>-<hash>`, stays on the new contact in VIEW mode, no toast (M:9714) | POST `/m/api/contacts/new` (A:1011), then opens the new contact in view; toast "Added" / "The contact is in your list." with Undo (= discard; only within 5 minutes, only hand-made, nothing pointing at it, T:987) (W:853) | different (by design) | Undo is web-only |
| 71 | Daily cap on hand-made contacts: none | 50 hand-made per UTC day, 429 "That is enough new contacts for today. Try again tomorrow." (T:~975) | web-only | |
| 72 | New contact from a Digest row: `newContactFrom` pre-fills name (when it differs from the address) and email, evidence "added from a message in the digest", focuses Name (M:6872) | `/m/crm?newname=&newemail=` opens a blank new form with the draft pre-filled; focuses Name (W:170-180; digest.js:406) | same | |
| 73 | `notesToLinks`: on save, every `http(s)://` / `www.` address in the notes is moved to the end of Links (once, `www.` gets `https://`) and removed from the notes; blank lines tidied (M:9738) | Not done on edit/create. Notes keep the URLs; the view only linkifies them. (Intake's add does it, `intake.py:202`) | missing | Add to `update_contact`/`create_contact` (server) or crm.js before sending; same regex as M:9737; respect the 10-link cap and tell the user if links were dropped (invariant 29 says nothing may be silently cut) |
| 74 | `revertContact` on an existing contact: clears the draft AND removes every saved local edit of it (back to the stored version), leaves edit mode (M:9788) | Clears the draft only and stays in edit mode (W:788). Earlier saved edits are undone only via the toast within the session | different | Leave edit mode after Revert. "Revert to stored" label overpromises on web; relabel "Discard changes" or accept. The saved-edit rollback is not available on the web |
| 75 | Revert on a hand-made contact: modal "Remove this contact?" "<name> was added by hand, so there is no stored version to revert to. Reverting removes it." [Remove / Keep it] (M:9795) | Not applicable | missing (n/a) | Web "Not a contact" covers removal |
| 76 | Revert on NEW: drops the draft, closes the panel, no question (M:9788) | "Start over" clears the draft and keeps the empty form open (W:788) | different | Make Cancel close the panel for new, as on the Mac |
| 77 | A save failure (localStorage) shows "Could not save" | A failed POST shows toast "That did not work ... Nothing was changed."; draft and panel stay (W:826) | same (by design) | |

## 9. Modal and toast machinery (M:9830-9855)

| # | Mac behaviour | Web behaviour | Status | Fix note |
|---|---|---|---|---|
| 78 | `askModal(title, body, actions, choices, opts)`: radio choices, `wide`/`roomy` options, focuses the safe button else the last (M:9830) | Same minus `wide`/`roomy` (W:85); web adds the typed value for `#mTyped` | same (minor: no wide/roomy) | |
| 79 | `modalPick` closes, then runs `fn(value)` | Same (W:102) | same | |

## 10. Digest/message hand-off: crmBlock, crmFor, attachAddress (M:2930, 6807-6925)

| # | Mac behaviour | Web behaviour | Status | Fix note |
|---|---|---|---|---|
| 80 | `crmBlock` under each digest message: bold name (or company, or role), role · company, first → last seen, the contact's note; for an unconfirmed match "possible match — not confirmed" (M:2930) | None. Digest rows have only a `CRM` / `+ CRM` button (digest.js:399) | missing | Add a small block from `contact_id` (name, company, first/last, note); the "possible match" case does not exist on web |
| 81 | `CRM` button on a row opens the drawer on the SAME page (no tab switch) (M:6811) | `CRM` is a link to `/m/crm?open=<id>` (full page change) (digest.js:401) | different | Acceptable; the user loses the Digest scroll position. Note only |
| 82 | Sender not in the CRM: modal "Not in the CRM yet" with name and address and three buttons: "Add as a new contact" / "Add this address to someone" / Cancel (M:6830) | `+ CRM` goes straight to a new-contact form (digest.js:406). No modal, no "attach to someone" | missing | Add the modal; "Add this address to someone" needs a contact picker |
| 83 | `attachAddress` modal "Add this address to which contact?" with a sorted picker; the address becomes an alternate, or the primary if the contact has none (M:6905) | None; the user opens a contact and types the address into the textarea | missing | Endpoint: add one address to a contact (reuses `_clean_addresses`, undoable) |
| 84 | Address matching (`contactForAddress`, `normaliseAddress`, M:6865): lower case, strip `+tag`, strip dots at gmail.com/googlemail.com, matches the primary or any alternate | `contact_ids_by_email()` exact lower-case match against `contact_emails` (T:828; carbon.py:34; app.py:2438). `+tag` and gmail dots are not folded | different | Fold with the same rule in `contact_ids_by_email` lookups (Mac comment: must not decide two addresses are one person when the store would not; use the same normaliser as `crypto.bidx`/`welcome` hashing, `+tag` and trailing dot) |
| 85 | `settled(crm)`: a suggested (unconfirmed) match is not a match | No suggested matches | same (n/a) | |
| 86 | Hidden/"deleted" and merged-away contacts are not matched (`!DELETED && !absorbed`) (M:6866) | `contact_ids_by_email` uses visible contacts only (T:830) | same | |

## 11. Merge rules (M:7780-7865 vs T:1047 `merge_contacts`)

| # | Mac behaviour | Web behaviour | Status | Fix note |
|---|---|---|---|---|
| 87 | Scalars fill only empty slots: display_name, company, location, discipline, stage (M:7807) | Fills name, org_name, job_title, phone, location, follow_up when empty (T:1074) | different | Web also fills `job_title` and `follow_up` (Mac does not touch job_title; the Mac has no follow_up merge). Phone: see 88. No discipline/stage on web |
| 88 | `phone` is a list, UNIONed (M:7813) | `phone` is a string, filled only if the keeper's is empty, so the second number is lost | different | Union the numbers (`, ` joined) with the 100-char cap, or lift the cap |
| 89 | `links` unioned (M:7814); web: unioned and re-cleaned (cap 10) | Same via `clean_links` (T:1087) | same | Silent cap at 10: tell the user |
| 90 | Notes concatenated with `\n\n---\n`, skipped when the other's note is already contained (M:7815) | Concatenated with `\n\n`, skipped only when identical; no `---` (T:1088) | different | Use the Mac separator and a substring check |
| 91 | `kind`: take the other's when the keeper's is empty/unknown (M:7810) | Same (T:1080) | same | |
| 92 | `confirmed` NOT inherited (M:7787) | Not touched (T:1047) | same | |
| 93 | `email`: keeper's primary stays unless it has none; other addresses become alternates, never dropped, never silently promoted (M:7800) | Moves all address rows; primary not set when the keeper had none | different | see 43 |
| 94 | Address labels (`email_tags`) carried along; the keeper's wins on collision (M:7836) | No labels | missing | with 32 |
| 95 | Candidates, meetings, source_rows, match_evidence, message_count, first/last seen merged (M:7819) | message counts summed, first/last contact min/max (T:1090-1096); no candidates/meetings | same where it exists | |
| 96 | Tags (the contact's free tags) are not part of the Mac merge | `tags` unioned through `fit_tags` (T:1082); custom field values fill empties; projects re-pointed to the keeper | web-only | |
| 97 | Undo of a merge: "Undo merge" button in the drawer, until apply (M:9473) | Toast Undo for 30 s; 409 "That merge can no longer be undone." after; refused if a newer merge exists (T:1100) | different (by design) | |
| 98 | The merged-away record disappears from the list; the keeper shows "Merged from N" | Merged-away row is hidden with `merged_into` set; the keeper shows "+N" in Status; the drawer shows nothing | different | see 47 |

## Summary

Rows: 98. By first word of the status: same 27, different 43, missing 21, web-only 7. "By design" cases (server writes, 30 s merge undo, tags instead of discipline) sit inside different/missing.

Top 10 differences (what a user would notice first):

1. Addresses: the Mac has a row editor (add, remove, make primary) with a free-text label per address; the web has a textarea of lines (existing contacts) or a single input (new contact), and no labels at all (rows 31-35, 41; labels need a model change).
2. Phone: no formatting on leaving the box, one string instead of a list, and the view makes one `tel:` link out of all numbers (rows 1-5).
3. Notes URLs are not moved into Links on save (row 73); on the web the URL stays in the notes.
4. Merge: the keeper does not get a primary address when it had none; phone is not unioned (second number lost); note separator and substring check differ (rows 43, 87, 88, 90).
5. Escape/Revert/Cancel behaviour: no step back from edit to view; Revert stays in edit and does not leave; Cancel on a new contact does not close the panel; no `e` shortcut; no beforeunload guard for a new draft (rows 8-10, 17, 74, 76).
6. Unsaved-new-contact dialog: different title/words and no "Create it" button; Save never reads "Create contact", Revert never reads "Cancel", state never says "not created yet" (rows 15, 65, 66).
7. Digest hand-off: no `crmBlock` under messages, no "Not in the CRM yet" modal, no "Add this address to someone" (rows 80, 82, 83); address matching does not fold `+tag` or gmail dots (row 84).
8. Reminder wording: toast says "Saved" instead of "Reminder set/cleared" with the name and "due in N days"; hint line wording differs; follow-up may carry text after the date (rows 53-55).
9. Opportunities in the drawer: newest first instead of open-before-closed by due date; archived line has no date (rows 58-59).
10. No Discipline or Stage on a contact (tags instead); no candidates/Calendly/"Merged from N records" block with Undo merge, no "Also at this company" (rows 21, 24, 44-47, 61).
