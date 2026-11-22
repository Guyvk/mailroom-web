# Parity rest-A: the opened message and replying

Mac source: `docs/mac-mailroom/source/build_app.py` lines 2833-3342 (message card, reply helpers), 4068-4378 (reply box, drafting), 6417-6660 (send, undo, stranded sends). Web: `mailroom_web/static/m/digest.js` (card, `replyBox`, send), `/m/api/messages/<id>` in `app.py`, `sender.py`, `tenant.py`.
"Web TODAY" was exercised with headless Chromium at 390 px on a throwaway SQLite site (fake IMAP); status is after this round's fixes (the "before" status is in brackets where it changed).

| # | Behaviour | Mac (line) | Web today (exercised) | Status |
|---|---|---|---|---|
| 1 | Card header: avatar, sender, `unread`, account tag, date/time, subject, snippet | 2981 | Same | same |
| 2 | Header tags: thread tag, `redacted`, `moved`, `until <date>` / `back` | 2993-3012 | `back` and `unread` only. `moved`/thread tags belong to the bucket builder; `redacted` see 22 | different (not mine) |
| 3 | Buttons: CRM / + CRM, Mail, Remind me, + Opp, Wrong bucket?, Handled | 3016-3062 | Same set and words. `Mail` opens the web message page (the Mac opens Mail.app, impossible on the web) | same / web-only |
| 4 | `+ Opp` turns to `Opp ✓` once the conversation is an opp, and pressing it opens that opp instead of making another | 3043, 5734 | [different: a second press made a duplicate project] now `Opp ✓` after the message is opened, opens the existing opp | same (state shows on open, not before) |
| 5 | Calendar button on event mail | 3030 | none | Needs Guy (calendar, inventory only) |
| 6 | Opened body: sender's CRM block (name bold, role/company, first -> last seen, note) | 2930, 3068 | [missing] now shown from the user's own contact row | same |
| 7 | Possible-match (unconfirmed) CRM block | 2938 | not built: web contacts have no "suggested" guess | missing (needs Guy: CRM matching) |
| 8 | "To x, y . Cc z" line, own address as "you", address on hover | 2919 | [missing] now shown | same |
| 9 | Message text in `pre`; "No plain-text body" empty state | 3078 | text read live, empty state "No plain-text body." | same |
| 10 | Meta line: address + "filed here because ..." | 3080 | [missing] now shown (`filed_here`) | same |
| 11 | Reply box: "Your reply", 4 openings (Acknowledge, Yes will do, Need more, Not now), Copy text, language button | 4068 | Same words, Copy toast "Copied / The reply is on your clipboard." | same |
| 12 | Opening text: greeting with first name, language detection (NL/EN lists, tie = English, 400 chars) | 3127-3200 | Same rules | same |
| 13 | Opening sign-off carries the user's name ("Thanks,\nGuy") | 3168 | [no name] now the name chosen under "Let's stay in contact", else none | different by design (no per-user sign-off setting exists; Needs Guy: a Settings field) |
| 14 | Flip language: changes an untouched opening too, never typed words | 3147 | Same | same |
| 15 | Opening over typed words asks "Replace what you have written?" Replace it / Keep it | 4123 | [different: nothing happened] now the dialog | same |
| 16 | Draft over typed words asks Replace / Keep; Keep says "Draft discarded - your text is untouched." | 4223 | [different: appended under the typed words] now the dialog | same |
| 17 | The four openings and Draft call the AI when not read ahead; canned text only as fallback | 4117, 4170 | Openings are canned, `Draft a reply` calls the AI (Settings > AI, counted 100/month, redacted, fail closed) | different, Needs Guy (each opening press would cost a draft; AI invariant 12) |
| 18 | Openings written ahead of the press for Needs-you mail (`/mail/openings`, queue) | 4292-4356 | none | missing, Needs Guy (cost) |
| 19 | `Add cal link` button (the owner's booking link) | 3215 | none | missing, Needs Guy (per-user "booking link" setting, Settings area) |
| 20 | Cmd/Ctrl-K: "Add a link" dialog; at the cursor, or `[words](url)` around the selection; scheme assumed https | 3242, 3206 | [missing] now the same dialog and insertion | same |
| 21 | Review dialog shows the text as sent (`words <url>`); server renders the same | 3299 | [missing] `sender.render_plain`, applied in `check_reply`, so review, outbox and SMTP all carry it | same |
| 22 | Redaction marks in the shown text, "redacted" tag, "Pattern matches removed here" box | 2903, 2962 | none: the web shows the user their own mail text unredacted (redaction is only for the AI) | different, Needs Guy |
| 23 | HTML twin with clickable words (pref) | 6540 | plain text only | missing, Needs Guy (a per-user setting + HTML in `sender.py`) |
| 24 | Cc: ticked people kept, untick to drop, name shown, address on hover | 4084 | [address only] now names, address on hover | same |
| 25 | Send: empty reply -> "Nothing to send / The reply is empty." | 6525 | Same | same |
| 26 | Send dialog "Send this reply?": to, cc, from, subject, body; "Send it" / "Cancel"; 30 s hint | 6532 | Same, from the server's review (no draft ever differs from what is sent) | same |
| 27 | Countdown notice "Sending to X / From / subject / Goes in N seconds", Undo send, Send now | 6580 | Same | same |
| 28 | Message is handled the moment the send is confirmed; undo hands it back with the words | 6568, 6634 | Same; the typed text (not the rendered link text) comes back | same |
| 29 | Undo toast: "Not sent / Pulled back. Your reply is in the box again."; too late: "Too late" | 6641 | [different words] now the Mac's | same |
| 30 | Send now toast: "Sent / To x" | 6612 | "Sending / It is being handed to your mail server now." (the worker sends, so "Sent" would be untrue) | different by design |
| 31 | Failure: sticky "Not sent" with reason, "Your reply is still in the box", Dismiss | 6595 | [timed toast] now sticky with Dismiss | same |
| 32 | Press that never reached the server: the attempt is kept in the browser before the request; next load shows "This reply may not have been sent" with Show the text / Discard | 6453-6520 | [missing] now the same (localStorage, own unsent words only, removed once the server confirms) | same |
| 33 | Mark read in the mailbox after sending an unread message | 6577 | never (invariant 1: no flag writes) | web-only, by rule |
| 34 | Phone width | - | reply box, dialogs and sticky notices checked at 390 px, no sideways scroll | same |

## Needs Guy
- Openings and Draft calling the AI per press, and openings written ahead (rows 17, 18): cost and invariant 12.
- Per-user booking link button and sign-off name (rows 13, 19): need Settings fields (sub-area D).
- Clickable-link HTML mail (row 23): a new MIME part in `sender.py`.
- Redaction display of the user's own mail (row 22) and unconfirmed CRM matches (row 7).
- Calendar button (row 5).

## Changes (no migration)
`/m/api/messages/<id>` gains `recipients`, `account_address`, `crm`, `filed`, `opp`, `opp_url`, `signoff`, `email`. `TenantScope.project_for_message`, `intake_name`. `sender.render_plain/clean_url`. Tests: `tests/test_parity_rest_a.py`.
