# Parity inventory: CRM list (Mac app vs web app)

Scope: Mac `docs/mac-mailroom/source/build_app.py` 7584-8635 (plus markup at 2735-2780 and toast code at 2847-2895) against web `mailroom_web/static/m/crm.js`, `mailroom_web/templates/m/crm.html`, `mailroom_web/carbon_crm.py`, `/m/api/contacts*` and `/m/api/people*` in `mailroom_web/app.py`, and `tenant.py` (merge, hide).
Skipped as Mac-only: WhatsApp/chat, meetings ("met"), profiles, candidates, Local edits / Review and apply, Export edits, contacts.json sync, localStorage/syncBanner, generation bookkeeping.
Status: same / different / missing / web-only. "different (intended)" means the difference follows a CLAUDE.md invariant or the web's server-side storage, and is probably not a bug. Web line numbers are crm.js unless stated. CSS was only checked for stickiness (mac.css:735 `.chead{position:sticky}`, the web uses the same stylesheet).

## A. Data layer (hydrate / merge / dedupe)

| # | Mac behaviour | Web behaviour | Status | Fix note |
|---|---|---|---|---|
| A1 | Contacts = stored + locally ADDED, edits layered on top, deleted tombstoned, merges absorbed (`merged`, `baseContacts`, 7726-7775). Page keeps in-memory state, hydrates from server on load (7637). | The server owns everything; each action POSTs, then `load()` refetches `/m/api/contacts` (156-189). No local overlay. | different (intended) | None. |
| A2 | `liveCounts` recomputed live: total, with_email, confirmed, added (7732-7744). The tab count follows (renderTabs 7872). | `renderCrm` recomputes total, withAddr and confirmed from `D.contacts` (336-343) and updates `#tabs .tc` (342). | same | None. |
| A3 | Merge union (`unionInto` 7796-7840): scalars fill only empty slots; phones and links unioned; notes joined with `\n\n---\n` and skipped if already contained; email never promoted unless the primary has none; others' addresses become alternates; `confirmed` not inherited; email labels carried. | `tenant.merge_contacts` (1047-1105): fills empty name, org, title, phone, location, follow_up; kind only if "unknown"; tags unioned; links cleaned and unioned; notes joined with `\n\n` and no `---`; custom fields fill empty; counts and dates combined; addresses moved; `confirmed` untouched. | different | Minor: notes separator is `\n\n` where the Mac uses `\n\n---\n`. Two merged notes read as one block. Consider adding the `---` separator, and skip the append when `other.notes in keep.notes` (the web only skips on exact equality). |
| A4 | Absorbed rows never listed anywhere, not even under Deleted (`passesFilter` 7973). | The merged-away row is `hidden=True, merged_into=keep`. `hidden_contacts` excludes `merged_into` rows (`tenant.py:823-826`), so it is never listed. | same | None. |
| A5 | A contact absorbed in a chain rolls its own absorbed ids into the new primary (`doMerge` 8428-8436). | Each merge is its own `ContactMerge` log row; an earlier merged-away row stays pointing at its old kept id (`merged_into` is not re-pointed). | different | Check `merge_contacts` when `other` itself has contacts with `merged_into == other.id`. They are probably left pointing at a hidden row, and the Status "+N" count then drops. Not visible in the list, but worth a test. |
| A6 | "+N" merge tag = `merged_from.length` of the primary (8076). | `merged_counts` counts rows with `merged_into == id` (`tenant.py:815`), shown as `+N`. | same | None. |

## B. Tabs and header slot

| # | Mac behaviour | Web behaviour | Status | Fix note |
|---|---|---|---|---|
| B1 | Tabs Digest / CRM / Pipeline / Settings; CRM shows live total in `<b>`, Pipeline shows opportunity count (7866-7877). | Server-rendered nav in `base.html:16-25`; CRM `<b class="tc">` is updated by `renderCrm` (342). | same | None. |
| B2 | No "new people" badge (the form entry is just an added contact). | Extra `<b class="tn">N new</b>` on the CRM tab, hidden at 0 (`renderPeople` 195-196). | web-only | None. |
| B3 | Header slot on CRM: search box `#q` (placeholder "Search…") and a single "+ New contact" button that opens the form directly (7911-7913). The box survives redraws because the slot is only rebuilt when it is not the CRM's (7909). | `hslot` block (`crm.html:4`): the same search box, but "+ New contact" opens a menu with "Write one yourself" and "Import from a file or account" (`crm.js:924-929`). The box is static markup, so it survives redraws. | different (intended) | The extra menu step is the web's. Import entry is web-only (invariant 26). |
| B4 | `show('crm')` calls `syncHeaderOffset`, then `renderCrm`, then scrolls to top (7916-7928). | `syncHeaderOffset` runs on load, resize and font ready (973-982). Navigation is a full page load. | same | None. |
| B5 | `?`-style deep links do not exist. | URL parameters `sort=name`, `q`, `kind`, `tag`, `open`, `newemail`, `newname` are applied once, then the URL is cleaned (160-185). | web-only | None. |

## C. Lede, count line, search

| # | Mac behaviour | Web behaviour | Status | Fix note |
|---|---|---|---|---|
| C1 | Lede: `<b>N contacts.</b> M with an address.` (8020). The Mac always writes "contacts", even for 1. | `plural(total,"contact","contacts")` gives "1 contact." (339). | different (intended) | Web is better; keep. |
| C2 | Sub line: "N still carry candidate addresses… [N added by hand, in this browser only…] Click any contact to open it. Edits are stored in this browser only." (8022-8026) | "N not confirmed yet. Click any contact to open it. Edits are saved to your account at once and can be undone." (340-341) | different (intended) | Wording follows the web's storage model. |
| C3 | Count line: `N shown` when all, else `N of TOTAL shown`, then ` · C confirmed` (8039-8043). | Same format (351-353). | same | None. |
| C4 | Under the Deleted filter the line still reads `N of TOTAL shown` (the pool is the same list). | Under "Not a contact" it reads `N removed contacts shown` (351). | different (intended) | None. |
| C5 | Search hay: name, company, location, email, notes, discipline, stage, follow_up, alternate emails, candidate emails (7934-7942). Case-insensitive, trimmed, substring. | name, company, location, email, notes, follow_up, job_title, all addresses, tags (284-289). Same matching rules. | same (field set differs) | Web adds job title and tags (tags stand in for discipline); stage and candidates do not apply. |
| C6 | Search sees the full notes text. | `carbon_crm._row` truncates `notes` to 1000 characters in the list JSON (`carbon_crm.py:13`), so a word past character 1000 of a note is never found. | different | Decide: raise the cap or add a server-side search. Low impact, but it is a silent miss. |
| C7 | Typing in the box redraws the list on each keystroke (`oninput=renderCrm`). | `input` event on `#q` redraws (957-958). | same | None. |

## D. Filters and discipline

| # | Mac behaviour | Web behaviour | Status | Fix note |
|---|---|---|---|---|
| D1 | Dropdown order: All contacts; From your phone · 30 days; Has an address; No address yet; Has candidates to review; Met in person; Has a chat export; Has a profile; Confirmed; Edited locally; Added, not yet applied; Merged; Deleted (restorable); Reminder due; Has a reminder (`2749-2763`). Default "All contacts". | All contacts; Has an address; No address yet; Confirmed; Not confirmed yet; People; Organisations; Not sure yet; Imported; Not a contact (restorable); Reminder due; Has a reminder (`crm.html:15-28`). Default "All contacts". | different | Web-only options: Not confirmed yet, People, Organisations, Not sure yet, Imported. Mac options with no web twin: see D2 to D4. |
| D2 | "From your phone · 30 days" (`phone`): contacts that added themselves in the last 30 days, newest first, a day tag on each row (7948-7976, 8046, 8074). | No such filter. Form entries wait in the "New people" block until added. Contacts created by Add (source `intake`) are not filterable. | missing | Optional: a filter or tag for `source=intake` contacts from the last 30 days, sorted by `created_at` desc, with a day tag. The plan for the web may be that New people replaces this; confirm with the owner. |
| D3 | "Added, not yet applied" (`added`) and "Merged" (`merged`) filters. | None. The Status tags "new" and "+N" exist, but there is no way to filter to them. | missing | Optional: a "Merged" filter (rows with `merge` status) and a "New this week" filter (`new` status). |
| D4 | "Edited locally" (`edited`). | None. The Status column's "edited" tag exists. | missing | Optional, same as D3. Meaning differs (see G4). |
| D5 | `addressed` and `unaddressed` are tested BEFORE the deleted/absorbed check, so deleted and absorbed rows leak into those two filters (7965-7970). | `passesFilter` hides hidden rows before everything except "hidden" (291-292). | different (intended) | Web is correct; the Mac behaviour looks like a bug. Do not copy it. |
| D6 | `deleted` filter lists only tombstoned rows (7969). | `hidden` filter lists only `D.hidden` (349, 291). | same | None. |
| D7 | Discipline dropdown `#fdisc`: "Any discipline", "No discipline set", then the Settings list in order, then any in-use extras sorted A-Z; keys are case-folded; the chosen value is kept across redraws and falls back to "" if it vanished (7998-8016). | `#ftag` has the same two top entries and then `D.tags` (the user's tag names) (308-315). The value is kept, falls back to "". It filters on ANY of a contact's tags (303-307). | different (intended) | Web uses tags, where the Mac has one discipline per contact. The Mac's "extras not on the Settings list" does not apply: tags are the list. Check `scope.tag_names()` includes tags still on contacts but removed from Settings, if tags can be removed while in use. |
| D8 | Filter and discipline changes redraw the list; the selection survives. | Same (949, SELECTED is not cleared). | same | None. |
| D9 | The reminder column appears only for the Reminder due and Has a reminder filters (8172-8176). | Same (316). | same | None. |

## E. List rendering, order, sort

| # | Mac behaviour | Web behaviour | Status | Fix note |
|---|---|---|---|---|
| E1 | Row label `display_name || company || '(unnamed contact)'` (7931). | `name || company || email || '(unnamed contact)'` (112). | different | The web shows the email when there is no name or company. Fine, but see E3. |
| E2 | Row cells: pick checkbox, tick (title Confirmed / Not confirmed, class `off`), name, company, address (`no address` with class `none`), reminder cell, status (8056-8081). | Same markup and titles (364-378), plus a configurable extra-columns cell per custom field (371). | same (+ web-only columns) | None. |
| E3 | Name sort key: empty name and company sort to the end (`LAST`) (8140). | Same key, but `c.name || c.company` ignores email (254). A row labelled with its email, but without name or company, sorts to the end of the list. | different | Fix: use `contactLabel(c)` in the key when email is present, or accept that email-only rows sort last. As it stands, rows that look alphabetised by address are not. |
| E4 | Opening order is a random shuffle, drawn once per load, held while the tab is open (8105-8132). A contact without a number gets one. | Same (246-251, 345). | same | None. |
| E5 | "Shuffle" button redraws and drops back to shuffle sort (`reshuffle(true)`) (8121-8125, 2770). | `#shuffle` handler (932) calls `reshuffle(true)`; same tooltip text (`crm.html:34`). | same | None. |
| E6 | Column header buttons sort; the first press sorts ascending, the second descends, a new column starts ascending; arrow glyphs 9650/9660 (8164-8167, 8184). Ties fall back to the name (8159). | Same (282, 318-325, 268-281). | same | None. |
| E7 | Sort keys: tick (confirmed first), name, company, address, Status = most meetings first, reminder soonest first with no date last (8138-8147). | Same except Status = most marks first (`st_rank`) (257-259, `carbon_crm.py:38`). | different (intended) | Comment at 257 states why. |
| E8 | Header row is sticky under the page header, using `--hdr` (8237-8255). | `.chead` is `position:sticky;top:var(--hdr)` in `mac.css:735`; `--hdr` is measured (974-982). | same | None. |
| E9 | The `phone` filter sorts newest-first and ignores the column sort (8046). | No such filter (D2). | missing | See D2. |
| E10 | Select-all checkbox sits in the header, shows checked when every visible row is selected; selecting redraws (8084-8085, 8273-8276). | Same (326, 384-385, 397). | same | None. |
| E11 | Empty result: "Nothing matches." (8082). | "Nothing matches." when there are contacts. With no contacts at all it says "No contacts yet. Someone appears here after you have written to each other, or you can bring your contacts in with Import." (380-383) | web-only | None. |
| E12 | Row click opens the drawer unless the click is inside the pick cell; clicking the already-open row reopens it (8261-8264). | Same, except a click on the row already open does nothing (939). Rows are focusable and Enter opens them (364, 968). | different | Negligible. Keyboard access is web-only. |
| E13 | Row status tags: `deleted` (gone-tag), `new`, phone day, `duplicate?` (title "Might already be in the CRM"), `+N`, `chat`, `N× met`, `edited` (8071-8080). | Tags come from the server: `not a contact`, `new`, `duplicate?` (title "Might already be in your contacts"), `+N`, `edited` (374-378). | different | See G1 to G4 for the meaning of each tag. |
| E14 | Deleted rows are dimmed (`gone`) and tagged `deleted`. | Hidden rows are dimmed and tagged `not a contact` (364, 374). | same (wording differs) | Wording follows the web's "Not a contact" (invariant 23). |
| E15 | Reminder cell prints the whole follow-up text plus an italic when-text (8068-8070). | Prints only the date part plus when-text; the note after the date is not shown (372-373). | different | Decide whether the note belongs in the list. The Mac shows it. |
| E16 | A failed load cannot happen (data is in the page). | "Could not load. Reload the page." (188). | web-only | None. |

## F. Selection and bulk bar

| # | Mac behaviour | Web behaviour | Status | Fix note |
|---|---|---|---|---|
| F1 | Selection is transient, kept across filters and searches, not persisted (8091-8099). | Same (11, 390-398). | same | None. |
| F2 | Bulk bar appears when anything is selected; `body.picking` is set (8280-8284). The bar's HTML is not cleared at zero. | Same, and the bar is emptied at zero (399-403). | same | None. |
| F3 | Bar content, in order: "N selected", Confirm n (primary), Unconfirm n, Merge n (only when N > 1), Restore n (only when some are deleted), Delete n (danger), spacer, Clear (8294-8303). Counts only what would change; buttons disabled at 0. | "N selected", Confirm n, Unconfirm n, Tag n (web-only), Merge n (live rows only, n > 1), Restore n, "Not a contact n" (danger), spacer, Clear (404-415). Hidden rows are excluded from Confirm, Unconfirm and Merge counts. | different | Tag n is web-only (invariant 28). Delete becomes Not a contact (see H). The Mac counts deleted rows in Confirm and Merge; the web does not, which is safer. |
| F4 | "Clear" empties the selection and redraws (8278). | `clearPick` (398). | same | None. |
| F5 | Bulk Confirm / Unconfirm: only rows that would change; sets the edit, clears the selection, redraws, redraws the drawer. NO toast; only a modal "Could not save" if localStorage is refused (8614-8634). | One write per row, then a toast "Confirmed" / "Unconfirmed" with "N contacts are now confirmed." / "no longer confirmed.", with Undo (457-472). If one write fails: toast "Some were changed" with Undo, and the selection is kept (466-468). The list is refetched. | different (intended) | The web adds feedback and Undo, as the project asks for undo on every change. Note the singular case reads "1 contact is now confirmed." |
| F6 | Bulk Restore: clears tombstones, clears the selection, redraws. No toast, no Undo (8607-8612). | Restore posts `/show` for each hidden row, clears the selection, and toasts "Restored" "N contacts are now back in your contacts." No Undo (473-478). | different | Web toast has no Undo, although every other web bulk action has one. Add Undo: the `/show` response already returns an undo URL. |
| F7 | Bulk Delete is a modal "Delete N contact(s)?" with the first three names, then ", and N more"; text says it hides them here and is undone from the Deleted filter; buttons "Delete N" (danger) and "Cancel" (8306-8320). `bulkDelete` shows NO toast (8383-8388). | Modal "Remove N contact(s)?" with the same three-name list and the same `, and N more`; text explains Mailroom will not add the addresses again and nothing is deleted from mail; buttons "Remove N" and "Cancel" (427-437). Then a toast "Removed" "N contacts are gone from your contacts. Mailroom will not add them again." with Undo (452-453). | different (intended) | Words follow the "Not a contact" model. The toast and Undo are web-only. Partial failure toast "Some were changed" (439-442) is web-only. |
| F8 | Bulk Merge: modal "Merge N contacts" with one radio per record, best first (mergeScore: email 1000, meetings x10, company 5, name 5, notes length/1000), each showing name, then address, ` · company`, ` · N met`; text says addresses become alternates, phones and links unioned, notes concatenated, nothing discarded; "contacts.json is not changed until you export"; "Which record do you want to keep?"; buttons Merge / Cancel (8395-8420). | Same structure (483-496). mergeScore uses email 1000, `emails.length*50`, message counts, company 5, name 5 (479-482). Text names tags too, says "Every merge is logged, and you can undo it for 30 seconds." The "N met" part is absent. | different (intended) | Wording follows the web's storage. The default choice (top radio) is the best-ranked in both. |
| F9 | `doMerge`: no toast; clears the selection, closes the drawer if the open contact was absorbed, redraws (8422-8441). | One POST per merged-away row (sequential), then toast "Merged" "N contacts are now one. You can undo this for 30 seconds." with Undo; partial failure toast "Some were merged" (497-511). The drawer closes if the open contact was merged away. | different (intended) | Web adds feedback and a 30 s Undo. After the 30 s the merge cannot be undone from the UI at all; the Mac offers Undo from the merged card at any time (see I3). |
| F10 | Merge never leaves an orphan if a primary had absorbed others (chain roll-in) (8426-8436). | See A5. | different | See A5. |

## G. Status tags

| # | Mac behaviour | Web behaviour | Status | Fix note |
|---|---|---|---|---|
| G1 | `new` tag = added by hand in this browser and not yet applied (`_added`). | `new` = the contact was created less than 7 days ago (`carbon_crm.py:27`). | different | Different meaning. The web label suits a store where nothing is ever "unapplied". Consider "new" only for `created_at` within 7 days and keep as is. |
| G2 | `duplicate?` only on contacts added through the phone form that have a stored `_duplicates` match still on the page (8506-8513, 8075). | `duplicate?` on EVERY contact that shares the same full name (two or more words) with another listed contact; both rows get it (`carbon_crm.py:19-38`). Stays until one is merged or renamed. There is no way to dismiss it. | different | The web tag is broader, works on every contact, and has no "Not the same person" answer. Consider tying it to intake duplicates only, or add a way to dismiss. |
| G3 | `+N` tag from merges. | Same. | same | None. |
| G4 | `edited` = has local edits not yet applied. | `edited` = updated more than 60 s after creation (`carbon_crm.py:35`). Any contact ever touched shows it, forever. | different | Likely noise: after a month most contacts read "edited". Decide whether to keep. |
| G5 | `chat`, `N× met`, phone-day tags. | Not present. | missing | Chat and meetings are Mac-only. The phone-day tag is covered by D2. |

## H. Delete / hide (list and card)

| # | Mac behaviour | Web behaviour | Status | Fix note |
|---|---|---|---|---|
| H1 | Drawer button "Delete contact" asks you to TYPE `DELETE` first; the confirm button stays disabled until the word matches; Enter works when armed (8329-8358). | Drawer button "Not a contact" opens a plain modal "Remove NAME?" with "Remove contact" / "Cancel" (884-889). Nothing to type. | different (intended) | Hiding is reversible and deletes no mail; typed gate not needed. |
| H2 | After deleting from the card: toast "Deleted", "NAME is gone from the CRM. It leaves the store when you apply." Sticky, with Undo (8366-8370). The drawer closes if open, else the list redraws. | Toast "Removed", "N contact is gone from your contacts. Mailroom will not add it again." with Undo; the drawer closes (443-455). Not sticky (default 8 s). | different | The Mac toast stays until closed, the web's lasts 8 s. The Mac's default is 30 s (`TOAST_MS`, 2844); see J1. |
| H3 | `restoreOne`: restores, redraws, switches to the CRM, opens the contact, toast "Restored", "NAME is back in the CRM." sticky with Undo (8372-8381). | `showOne`: toast "Restored", "NAME is back in your contacts." with Undo, then reloads and reopens the card (891-898). | same (wording differs) | None. |
| H4 | A deleted row's drawer shows "Restore contact" (8331). | Same (771). | same | None. |
| H5 | A deleted contact is only hidden in this browser; the same address can still be added again on the next build. | `hide` also stops auto-adding the addresses (invariant 23). | web-only | None. |

## I. Merge details

| # | Mac behaviour | Web behaviour | Status | Fix note |
|---|---|---|---|---|
| I1 | `askMerge` asks for the survivor and `doMerge` combines (see F8, F9). | Same flow, server-side. | same (see F8/F9) | None. |
| I2 | A merged card keeps "merged_from" and shows the `+N` tag (8076). | `+N` tag only; the card does not list who was merged in. | different | Check the drawer: web `detail_json` has no merged-from section. Low priority. |
| I3 | `unmerge(id)` from the card: modal "Undo this merge?" "N record(s) will become separate rows again. Nothing was written to contacts.json, so nothing is lost." Buttons "Undo merge" / "Cancel" (8592-8605). Works at any time before Apply. | No card-level unmerge. Undo is only on the toast, and `undo_merge` is refused after 30 seconds (`contacts_mod.MERGE_UNDO_SECONDS`). | missing | Product decision (invariant 23 sets 30 s). Documented as intended unless the owner wants a longer window. |
| I4 | `mergeIntoDup(id, into)`: merges, opens the surviving contact, toast "Merged", "A is folded into B. It reaches the store when you apply." sticky, Undo reopens the folded-in contact (8568-8580). | `personAct('merge')`: toast "Merged", "Their details are on the contact you already had. You can undo this for 30 seconds." with Undo; the list reloads; the surviving contact is not opened (228-239). | different | Names are missing in the toast, though the web uses names in other toasts. The survivor is not opened. Fix: open the contact (`r.id` is returned) and name both people if privacy allows (names are already shown in toasts at 894). |

## J. Toasts

| # | Mac behaviour | Web behaviour | Status | Fix note |
|---|---|---|---|---|
| J1 | Default toast lifetime 30 s (`TOAST_MS=30000`, 2844, 2886); sticky toasts stay until closed; each has a close button (`tclose`, 2857). | Default 8 s, 12 s for `bad` (78). Close button present (57). Merge and dismiss pass 30 s; add / kept apart 10 s; partial failures 12 s. | different | Raise the default to 30 s, or at least for toasts with Undo. An 8 s Undo is short. |
| J2 | Toast `kind`: `ok`, `warn`, `bad`. | `ok`, `bad` only (`toast(kind…)`). | different | Intake duplicate toasts use `warn` on the Mac; the web has no such toast (K1). |
| J3 | Newest toast scrolls into view (2867). | Not done. | missing | Cosmetic. |

## K. Phone form (intake) and "New people"

| # | Mac behaviour | Web behaviour | Status | Fix note |
|---|---|---|---|---|
| K1 | On load and whenever the tab becomes visible again (at most once a minute) the page collects waiting entries; a person appears in the list within seconds with no reload (8451-8474, 8497-8499). | The list loads once. There is no `visibilitychange` handler and no timer; a new entry shows only after a reload or after another action refetches. | missing | Add a `visibilitychange` refetch (rate limited to 60 s) that reloads `/m/api/contacts` and, when `people` grew, toasts. |
| K2 | One toast per entry, title `NAME added themselves`; body "Filled in the form on your phone. Waiting on Apply, like anyone added by hand." or, with a duplicate, "Possibly NAME already (WHY) — have a look before you apply."; plus " Project on the board: TITLE." and the welcome line; kind `warn` for a duplicate or a failed welcome; button "Open" opens the contact (8484-8496). | One toast per page load: title `N new person/people`, body "They sent their details through Let's stay in contact.", 12 s, button "Open" scrolls to the New people block (221-227). Only on the first load (`announced`). The entry's name, the duplicate hint and the welcome result are not in the toast. | different | At most one toast, no names, no `warn`. The welcome result (sent, failed, no welcome mail) is not shown anywhere in the CRM; invariant 29 puts it under Settings > Sent. Consider a `warn` toast when an entry has a possible duplicate. |
| K3 | `welcomeLine`: " Welcome mail sent.", " The welcome mail did not go: …", " No welcome mail: …" (8478-8483). | No equivalent in the CRM. | missing | See K2. |
| K4 | New entries are contacts at once (marked `new`) and wait on Apply. | Entries wait in a "New people" block until the user presses Add; contacts are made only on press (invariant 29), except the "Add new people straight away" setting. | different (intended) | None. |
| K5 | `dupBlock` in the card: heading "Might already be in your CRM", text "Worked out when the form entry came in. Nothing is merged unless you say so.", per match: name, why (same email / same phone / same name) and address, buttons Open and "Merge into them", then "Not the same person" (8514-8531). | Inside the New people card: "Might already be in your CRM:" with the contact's name as a link (opens it), plus the address; buttons "Merge into them" and "Not the same person" only when a duplicate exists (208-216). No reason text ("same email" etc.). | different | The reason is missing. `intakescope.new_people` returns only id, name, email and company; add a `why` (it knows which of email / phone / name matched). |
| K6 | `checkDuplicates`: a modal "Already in your CRM?" is shown at load, one entry at a time, with both people's details side by side and buttons "Merge into them" (primary), "Not the same person", "Open both", "Later" (8537-8564). | None. | missing | Optional. The web already puts the question inside the card; the owner asked for the Mac modal on 2026-09-28 ("a tag on a row is easy not to see"). The web's New people block is at the top, which partly covers it. |
| K7 | `notDup`: toast "Not a duplicate", "NAME stays a contact of their own." with Undo (8581-8590). | `personAct('not-same')`: toast "Kept apart", "They stay in New people as a separate person." with Undo, 10 s (230-237). | different (intended) | Wording follows the web model. |
| K8 | Phone-day tag on rows, "Added themselves through the intake form on DATE" note read as a fallback (7954-7963). | The Add action writes the note "Added themselves through Let's stay in contact on DATE" (invariant 29). No row tag. | missing | See D2. |
| K9 | No Add, Dismiss or catch-up info; entries are already contacts. | New people card shows name, company, role, email, phone (joined with ` · `), "Catch up: DATE" (or "no day chosen"), their note, and buttons Add (primary), Merge into them, Not the same person, Dismiss (200-218). Toasts: "Added", "Cleared" with Undo. Empty block is hidden. | web-only | None. |
| K10 | `intakeToast` Open button opens the contact. | Add success does not open the new contact (only reloads and toasts). | different | Fix: after Add, open `r.id` like `createContact` does (860-863). |

## L. Things checked and found identical (no action)

- Sort toggling and arrows (E6), shuffle on load and on press (E4, E5), select-all (E10), count line format (C3), tick titles (E2), reminder column rule (D9), selection kept over filters (F1, D8), drawer opens from rows (E12).
- Merge keeps `confirmed` of the survivor (A3), "N confirmed" counting (C3).

## Summary counts

Counted from the status column (80 rows; "same (…)" and "different (intended)" counted under the main label):

- same: 25
- different: 38 (about 17 of them intended, follow an invariant or the server-side storage)
- missing: 11
- web-only: 6 (plus extras inside rows: Tag n in the bulk bar, custom-field columns)

## Top 10 differences worth fixing (by user impact)

1. K1: no live pickup of new form entries (Mac polls on load and on tab return; web needs a reload).
2. J1: toast lifetime is 8 s against the Mac's 30 s; Undo windows are too short to find.
3. K2/K3/K10: the new-person announcement lacks names, duplicate warning, welcome-mail result; Add does not open the new contact.
4. K5: the duplicate hint gives no reason (same email / phone / name).
5. G2: `duplicate?` tag is name-only, appears on both rows, and cannot be dismissed (Mac: only intake duplicates, with "Not the same person").
6. G4/G1: `edited` and `new` tags mean "touched ever" and "created under 7 days ago"; `edited` will soon sit on most rows.
7. C6: list JSON truncates notes to 1000 characters, so search misses later text.
8. D2/D3/K8: no "From your phone · 30 days", "Merged" or "New" filters; no phone-day tag.
9. F6: bulk Restore has no Undo (every other bulk action has one).
10. A3/A5/I4/I3: merge differences: notes join without `---`, chain roll-in not checked, no names in the merge toast and the survivor is not opened, no unmerge after 30 s.
