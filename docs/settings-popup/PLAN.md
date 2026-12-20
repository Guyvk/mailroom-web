# One settings popup instead of the bloated menu

Owner's request (20 Dec 2026): the menu is bloated and there are too many windows. One minimalistic settings popup like PressDesk's: tabs on the left, one page that scrolls on the right. He went through the design page by page and then said: build it.

`design.html` beside this file is that design: one HTML file with a working mock. Open it in a browser; its `PAGES`, `MAP` and `BODY` arrays list every page, every control and where each item of today goes. It already holds his General/Advanced choices. **Violet things (the feedback strip, "moved here" tags, marks on tabs, the Desktop/Phone switch, the "Where everything went" list) are feedback tools and are NOT built.** Sample names and numbers are invented. Labels of rule kinds and the provider list in the mock are stand-ins: the app's own stay.

## The owner's answers
| Page | Place | His note |
|---|---|---|
| Account | General | OK |
| Mailboxes | General | OK |
| Digest | General | "The wrong bucket button needs to be visible when the mail is not expanded" |
| Morning mail | General | "Add little paragraph that explains what happens." |
| Look, AI | General | none: as designed |
| Contact form | General (he moved it) | none |
| Your data | Advanced (he moved it) | none |
| Contacts, Pipeline, Connected apps | Advanced | none: as designed |
| Words and tabs | Advanced | "Needs a line of explanation too." |

Order in the list: Account, Mailboxes, Digest, Morning mail, Look, AI, Contact form; then the folded Advanced group: Your data, Contacts, Pipeline, Words and tabs, Connected apps. There is no General/Advanced switch in the product.

## What to build
1. **The popup.** A gear in the header opens Settings over the page you are on, without leaving it. Max width 1040 px, 220 px list on the left (title plus a short status line), right pane scrolls by itself, Done, Esc and a click outside close it, focus is kept inside and returns to the gear. Advanced is folded and opens by itself when the open page is in it. Phone (up to 700 px): a full sheet, first the list, then one page with "All" back, as in the mock.
   - `/settings` stays a working address: it opens the app with the popup open, also when loaded directly, after a save, and with a deep link to one page.
   - Every old address keeps landing on the right page of the popup: all `/settings?...=` flags that are redirected to today (board, prefs, saved, password, intake, welcome, tokens, ai_error, apps, undone), the `#sec-...` and `#ai` anchors, `/settings/technical`, and the plain GET pages `/mailboxes` and `/data`. Mails already sent link there.
   - Saving keeps you in the popup on the same page with the result or the error shown there. A refused save keeps what was typed (never passwords), as now. Closing with unsaved typed text must not lose it silently.
   - Without JavaScript `/settings` must still show and save every setting.
2. **The header.** Digest, CRM, Pipeline (the user's own names, order and hidden tabs still count), Help and the gear. The gear has a red dot when a mailbox has a problem. The More menu is gone. Settings is no longer a tab: a stored tab order or start tab that contains "settings" stays stored untouched and still validates; it is just not drawn. Help opens the small menu of the mock: Getting started, Help pages, Send feedback. The demo account gets no Settings and keeps Help, light or dark, and Leave the demo. All pages that use the older `base_plain.html` header get the same header.
3. **The 12 pages**, with the controls of the mock. Every setting that exists today must still be there, with the same meaning and the same stored value. Where the mock shows a switch that saves by itself, do that for simple on/off and pick-one choices only, show "Saved", and put the switch back with a message when saving fails. Text, passwords, keys, the welcome mail, the contact form texts and boards keep a Save button. Anything that needs more than one value to be valid (welcome mail on needs a mailbox, subject and text) keeps the server's checks.
4. **Moved out of Settings**: Reminders, Handled and Sent become lists on the Digest, reached from one line under the buckets as in the mock; a failed or uncertain send must stay as visible as it is today. Archived goes under the Pipeline board. Start again becomes a step in Getting started. Warnings show on the mailbox itself. Each keeps all its buttons and its undo.
5. **Admin**: a link under the list, only for admins.
6. **Explanations.** Morning mail gets a short paragraph: what is in the mail, on which days and when it comes, that nothing is sent when nobody is waiting, and what "waiting" means with the number of days in use. Words and tabs gets one or two sentences: these are the names and tabs you see in Mailroom, changing them changes nothing in your mail or contacts. Check both against the code. All other pages: one short line at most per block, as in the mock.
7. **Wrong bucket?** `digest.js` draws it on every row already. The owner still asks for it, so find out where it is NOT visible on a closed mail: every bucket, every row kind, light and dark, 1280, 720 and 375 px, folded or wrapped buttons, the older non-carbon pages (`today.html`, `pile.html`, `_rows.html`). Fix what you find and add a browser test that it is visible and works on a closed mail at 1280 and 375 px. If it was visible everywhere, say so in the PR with what you checked.

## What must hold
- CLAUDE.md in full. Rule 32 above all: no stored setting, name, order or label of an existing account changes. Rule 31: own words keep working. Rule 6: CSRF on every POST. No migration expected; explain it in the PR if you think you need one.
- Promises stay promises. Off by default stays off by default: AI drafts, AI sorting, welcome mail, contact form, support access. Mailboxes stay read-only. Download my data and delete everything stay, with the typed confirmation. The staff access list stays visible.
- Shortened texts may not lose a promise or a warning that matters when you decide: what is sent to an AI and what is taken out first, that your own key is used and Mailroom's AI is never used instead, that the welcome mail is the only mail sent without pressing Send, that making a new link ends the old one, that the token is shown once, what deleting removes and how long backups last, that setting a password logs out other devices. Put a longer explanation behind a Help link rather than dropping it. List every shortened promise in the PR: old text, new text.
- The look is Mailroom's own (`mac.css`, `web.css`), light and dark. No new colours or fonts. The content security policy stays as strict as it is.
- Where help pages and mails name a place in Settings, the name must match the new page names. The public site (`site/`) and the legal pages are not touched: list there what would need a change.
- No console errors, keyboard and screen reader usable (dialog role, labels, focus), nothing wider than 375 px.
- A test is changed only because the place or label it looks for moved, never weakened or removed. A setting a test reached on the old page must be reached on the new one.

## Order of work, one commit and push per step
1 popup shell, addresses and header. 2 General pages. 3 Advanced pages. 4 lists that moved out. 5 explanations, help texts, Wrong bucket. 6 tests, phone, dark, keyboard, no JavaScript. Write what is done and what is left in `docs/settings-popup/PROGRESS.md` with every push, so a stopped run can be continued.
