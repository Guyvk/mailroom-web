# Mailroom walkthrough by five made-up people, 20 December 2026

Tested: the `main` branch (commit `6347834`) as a local copy with made-up mailboxes. Nothing real was used. 108 passes, 11 fails, 2 skips (some checks were answered by more than one person).

## Can friends test now?

**Yes, after these fixes.** Almost everything works and the privacy pages match what the app does. But the very first promise, "who is waiting on me", shows the wrong people for every one of the five (problem 1). A friend will see it in the first minute. Fix that first, then the three small things below it, and friends can go ahead. If you cannot fix it before Christmas, tell friends up front that the Needs you pile is not reliable yet.

## The top problems, most serious first

1. **Needs you lists people you already answered and misses the new people who are waiting** (blocks; rosa, tom, ines, marcus, aisha; seen twice)
  What they saw: Needs you only takes mail from an address the owner has written to before. So (1) people who write for the first time (Tom's three quote requests, Rosa's choir chair, member and hall, Ines's commission and booking requests) land under People, whose own note says 'Mail from people that does not wait on a reply'; and (2) people the owner already answered (a reply is in the Sent folder, written after their mail) stay in Needs you: Rosa saw Sofie, Marijke and Piet, Tom saw Sandra and Rob, Ines saw Omar and Tess, Marcus saw Søren and Fiona while his prospect's proposal sat under People, Aisha saw a thank-you from Anna. The headline ('3 threads need you'), the pile and the morning mail ('2 people are waiting on you ... waiting 18 days' for a thread Ines had answered) all show the wrong people. The app's own help page (Help > Why is this person waiting on me?) says this is how it works: 'you have written to that address before' and 'Writing back does not end it by itself. Press Handled when you are done.' The site page 'Who haven't I replied to?' promises the opposite: 'that you have not answered' and 'When you answer in any mail app, the conversation leaves the list'. The owner cannot fix it with a rule: the Needs you pile 'has no rules'.
  Suggested fix: Decide by the conversation, not by the address: Needs you = last message is from a person and nobody on the owner's side answered after it (any mailbox, any app), whether or not they wrote to that person before. Drop answered threads from the pile and from the morning mail. Keep 'written to before' only to tell people from bulk mail.
  Picture: `docs/personas/walkthrough-2026-12-20/tom-01-opp-from-digest.jpg`
2. **A web address in a message cannot be tapped, and the message shows no clock time** (hurts; tom; seen twice)
  What they saw: Opened a quote request that held a photo link. The address is plain text. The date line says '5 days ago, Tue' and never a time, so nobody can check the time zone.
  Suggested fix: Turn http/https addresses in the live-read text into safe links that open in a new tab (rel noopener), and show the date and clock time in the person's own time zone next to the relative time.
  Picture: `docs/personas/walkthrough-2026-12-20/tom-01-msg-hendriks.jpg`
3. **Getting started card pushes the people who wait below the first screen, and uses words like Buckets** (hurts; rosa; seen twice)
  What they saw: After Connect, the first screen is the Getting started card: Morning mail, Starter sets ('Buckets and tags'), A password. The headline and the people who need her are further down. Rosa does not know 'buckets' or 'starter sets'.
  Suggested fix: Show the Digest first and fold the card into a one-line bar ('Finish setting up: 3 steps'). Say 'piles' or 'groups' instead of buckets everywhere on first screens.
  Picture: `docs/personas/walkthrough-2026-12-20/rosa-02-after-connect.jpg`
4. **Import preview says 'Keep both' but leaves the person out** (hurts; marcus; seen twice)
  What they saw: In the import preview a person who 'might be the same person' has an unticked box next to a drop-down that reads 'Keep both'. Pressing Import does not add them. In the CSV two such people were silently not imported; the vCard one the same.
  Suggested fix: Tick the box by default when the choice says Keep both, or show 'Not imported unless you tick this'.
  Picture: `docs/personas/walkthrough-2026-12-20/marcus-01-vcard-preview.jpg`
5. **Keyboard shortcuts do not work on the Digest and nothing says so** (hurts; aisha; seen twice)
  What they saw: j, k, r, e, l, ? and Escape do nothing. The only place that lists them is the old Digest template. A keyboard user needs 31 Tab presses to reach the first row's Handled button, and after pressing it focus falls back to the top of the page.
  Suggested fix: Either bring j/k/r/e/l back on the new Digest (and list them in Help), or remove the old promise; add a 'skip to the first message' link and keep focus on the next row after Handled.
  Picture: `docs/personas/walkthrough-2026-12-20/aisha-01-focus-handled.jpg`
6. **Google's app password is refused when pasted with its spaces** (small; tom; seen twice)
  What they saw: Google shows the 16 letters in four groups of four. Pasted as shown, the form said the server did not accept the password. Without spaces it worked. Mailroom's own help text says "Spaces do not matter", but the app sends the password as typed and only the fake server was available, so whether real Gmail accepts spaces could not be tested.
  Suggested fix: Remove spaces from app passwords for Gmail, iCloud and Yahoo before testing the login (harmless, and Google's own page shows them with spaces).
7. **+ Opp on a mail from someone who is not in the CRM yet is a dead stop** (small; tom; seen twice)
  What they saw: A notice says 'Not in the CRM yet. Press + CRM on the message first, then + Opp.' The + CRM press then opens a full New contact form.
  Suggested fix: Let + Opp create the contact quietly (or offer 'Add them and make the opportunity') in one step.
  Picture: `docs/personas/walkthrough-2026-12-20/tom-01-opp-from-digest.jpg`
8. **On a phone the CRM list cuts off names and addresses** (small; tom; seen twice)
  What they saw: The list shows 'Mevrouw...', 'hendriks.fa...', 'Rob Jans...'.
  Suggested fix: Stack name and address on two lines on narrow screens.
  Picture: `docs/personas/walkthrough-2026-12-20/tom-02-crm-list.jpg`
9. **Provider button text sits at the top edge of its button** (small; rosa; seen twice)
  What they saw: 'Open Yahoo's app password page' and 'Open Apple's app password page' have the words stuck to the top border of the box, the line below is empty.
  Suggested fix: Centre the text vertically, the (opens in a new tab) hint is probably inside the button.
  Picture: `docs/personas/walkthrough-2026-12-20/rosa-01-welcome-link.jpg`
10. **A 'Done' notice from Handled covers the Cancel button of the Remind me box** (small; rosa)
  What they saw: In the demo on a phone, pressing Handled and then Remind me leaves the Done/Undo notice on top of the date box, hiding Cancel.
  Suggested fix: Close the Handled notice when another box opens, or move notices to the top.
  Picture: `docs/personas/walkthrough-2026-12-20/rosa-02-remind.jpg`

Smaller things, in short:
- The card panel on the Pipeline does not close when you click outside it or press Escape (ines) — Close on outside click and on Escape, the way the other boxes do.
- A single opportunity can be archived but never deleted (ines) — Add Delete (with the usual Undo) on an archived card.
- The Getting started card still asks about the morning mail after it was switched on (ines) — Mark the step done from the real setting; put the days next to the switch.
- Import preview does not say what happened to repeated rows (marcus) — Add a line 'N rows repeated an address and were combined'.
- CRM search ignores accents the wrong way round (marcus) — Match names without accents and without apostrophes.
- 'Buy Mailroom' in the demo opens the log-in page (marcus) — Say 'Start the free beta' while sales are closed, and point it at the sign-up on the site.
- Connected apps (tokens) are not in the Settings list (marcus) — Add it to the Settings list.
- The site says 'categories', the app says 'buckets' and 'piles' (rosa, ines) — Pick one word for both, in plain language (for example 'groups'), and use it in the site, Getting started, Settings and Help.
- On the CRM, two possible duplicates open two pop-ups in a row on top of a toast (ines) — Show the duplicates inside the New people list only, or one box for all of them.
- On a phone the Feedback bubble and the see-through pile title cover row text and buttons (rosa) — Give the sticky title a solid background; keep the Feedback bubble out of the content area.

## The five people

**Rosa (67, choir treasurer, iPhone).** Taps the invite link and lands on a Yahoo form with her address filled in. She does not know what an app password is, but the red line after her wrong try tells her what to do. After Connect the first screen is a Getting started card with words like Buckets; below it, Needs you lists three people she has already answered, while the choir chair, a member asking about her fee and the hall that wants a confirmation sit under People. 5 screens and 2 typed things to the first Digest. Would she come back? No: two confusing screens and the wrong answer to her one question.

**Tom (41, plumber, Android).** Pastes the Gmail password the way Google shows it (with spaces) and is refused; without spaces he is in. His three quote requests are under People, whose note says they "do not wait on a reply". He still finds them, answers one with Send now (it goes out at once, once) and turns another into a Pipeline card in three taps. 5 screens, 2 typed things. Maybe: only if the quotes show up first.

**Ines (29, illustrator, laptop and phone).** Connects three Gmail mailboxes, applies a starter pack after seeing what it adds, makes her own Commissions category with a rule (it works at once), sets up the contact form, QR code and welcome mail in a few minutes, and four guests arrive as New people with clear duplicate hints. She cannot delete a test card and the card panel will not close when she clicks away. 4 screens and 1 typed thing for the first mailbox (plus 4 screens and 4 typed things for the other two). Yes, she would come back.

**Marcus (48, sales consultant).** Own-domain form, clear message on a wrong password. His 300-row HubSpot CSV is read correctly with accents; search, sort, filters, bulk Confirm and Merge with Undo, export (280 rows, accents intact) and undo-the-import all work. Two people the preview marks "Keep both" are silently not imported, 20 repeated rows are folded without a word, and searching "muller" does not find Müller. His biggest prospect's proposal sits under People. 5 screens, 4 typed things. Maybe.

**Aisha (35, non-profit, keyboard, 125% zoom).** The security and AI pages match what she sees: reads only, password shown as "Set (14 characters)", staff access none, a full export, a delete that names the day the backups go. No sideways scrolling at 125% and a visible focus ring. The shortcuts she looks for (j, k, r, e, l) do nothing, and it takes 31 Tab presses to reach the first Handled button. 4 screens, 2 typed things. Maybe.

## Checks by person

✓ pass, ✗ fail, – skip, empty = this person did not do it.

| Check | rosa | tom | ines | marcus | aisha |
|---|---|---|---|---|---|
| site-home-1 | ✓ |  |  |  |  |
| site-home-2 |  |  |  | ✓ |  |
| site-home-3 |  |  |  | ✓ |  |
| site-home-4 | ✓ |  |  |  |  |
| site-price-1 |  |  |  | ✓ |  |
| site-price-2 |  |  |  | ✓ |  |
| site-price-3 |  |  |  | ✓ |  |
| site-faq-1 |  | ✓ |  |  |  |
| site-faq-2 |  |  |  |  | ✓ |
| site-faq-3 |  |  |  |  | ✓ |
| site-more-1 |  |  | ✓ |  |  |
| site-more-2 |  |  |  | ✗ |  |
| site-more-3 |  |  |  | ✓ |  |
| site-more-4 |  |  |  | ✓ |  |
| demo-1 | ✓ |  |  |  |  |
| demo-2 | ✓ |  |  |  |  |
| demo-3 |  |  |  | ✓ |  |
| demo-4 |  |  |  | ✓ |  |
| login-2 | ✓ |  |  |  | ✓ |
| login-3 |  | ✓ |  |  |  |
| login-4 |  | ✓ |  |  | ✓ |
| login-5 |  | ✓ |  |  | ✓ |
| first-1 | – | ✓ |  |  |  |
| first-2 |  |  | ✓ |  |  |
| first-3 |  |  | ✓ |  |  |
| mailboxes-1 | ✓ |  | ✓ |  |  |
| mailboxes-2 | ✓ | ✓ |  | ✓ |  |
| mailboxes-3 |  | ✓ |  |  |  |
| mailboxes-4 | ✓ | ✓ |  |  |  |
| mailboxes-5 |  | ✓ |  |  |  |
| digest-2 | ✗ | ✗ | ✗ | ✗ | ✗ |
| digest-3 |  |  | ✓ |  |  |
| digest-4 |  | ✓ |  |  |  |
| digest-5 |  | ✓ |  |  |  |
| digest-6 |  | ✓ |  |  |  |
| digest-7 |  | ✓ |  |  |  |
| digest-8 |  |  |  |  | ✗ |
| digest-9 |  |  | ✓ |  |  |
| message-1 |  | ✗ |  | ✗ |  |
| message-2 | ✓ |  |  |  |  |
| message-3 |  |  |  | ✓ |  |
| message-4 | ✓ |  |  |  |  |
| message-5 | ✓ | ✓ |  |  |  |
| message-6 |  | ✓ |  |  |  |
| crm-2 |  |  |  | ✓ |  |
| crm-3 |  |  |  | ✓ |  |
| crm-4 |  |  | ✓ |  |  |
| crm-5 |  |  |  | ✓ |  |
| crm-6 |  |  |  | ✓ |  |
| contact-1 |  |  | ✓ |  |  |
| contact-2 |  |  | ✓ |  |  |
| contact-3 |  |  | ✓ |  |  |
| contact-4 |  |  | ✓ |  |  |
| contact-5 |  |  |  | ✓ |  |
| contact-6 |  |  |  | ✓ |  |
| pipeline-2 |  |  | ✓ |  |  |
| pipeline-3 |  |  | ✗ |  |  |
| pipeline-4 |  |  | ✓ |  |  |
| pipeline-5 |  |  | ✗ |  |  |
| pipeline-6 |  |  | ✓ |  |  |
| import-1 |  |  |  | ✓ |  |
| import-2 |  |  |  | ✓ |  |
| import-3 |  |  |  | ✓ |  |
| import-4 |  |  |  | ✓ |  |
| set-1-1 |  |  | ✓ |  |  |
| set-1-2 |  |  |  | ✓ |  |
| set-1-3 |  |  |  | ✓ |  |
| set-1-4 |  |  | ✓ |  |  |
| set-2-1 |  |  | ✓ |  |  |
| set-2-2 |  |  | ✓ |  |  |
| set-2-4 |  |  | ✓ |  |  |
| set-3-1 |  |  | ✓ |  |  |
| set-3-2 |  |  | ✓ |  |  |
| set-3-3 |  |  | ✓ |  |  |
| set-4-1 |  |  | ✓ |  |  |
| set-4-2 |  |  | ✓ |  |  |
| set-4-3 |  |  | ✓ |  |  |
| set-4-4 |  |  | ✓ |  |  |
| set-5-1 |  |  |  | ✓ |  |
| set-5-2 |  |  |  | – |  |
| set-5-3 |  |  | ✓ |  |  |
| set-5-4 |  |  | ✓ |  |  |
| set-6-1 |  |  | ✓ |  |  |
| set-6-2 |  |  |  | ✓ |  |
| set-6-3 |  |  |  | ✓ |  |
| set-6-4 |  |  |  | ✓ |  |
| set-6-5 |  |  |  | ✓ |  |
| phone-add-1 |  |  | ✓ |  |  |
| phone-add-3 |  |  | ✓ |  |  |
| phone-add-4 |  |  | ✓ |  |  |
| phone-add-5 |  |  | ✓ |  |  |
| phone-add-6 |  |  | ✓ |  |  |
| phone-rest-1 | ✓ | ✓ |  |  |  |
| phone-rest-2 |  | ✓ |  |  |  |
| phone-rest-3 |  | ✓ |  |  |  |
| phone-rest-4 |  |  | ✓ |  |  |
| help-1 |  |  |  |  | ✓ |
| help-2 |  |  |  |  | ✓ |
| help-3 |  |  |  |  | ✓ |
| data-1 |  |  |  |  | ✓ |
| data-2 |  |  |  |  | ✓ |
| data-3 |  |  |  |  | ✓ |

## What could not be tested

- The live site and app (blocked here). I used the `site/` folder served locally and the app started from `main` (commit `6347834`). The live demo on app.mailroom.studio was not touched; the demo was played on the local app.
- Real mailboxes: the mail server is a fake one. Google's, Apple's, Yahoo's and Microsoft's own pages cannot be seen, so only our own help text was judged. Whether real Gmail accepts an app password with spaces is unknown. The Microsoft sign-in was shown with a stand-in and not followed.
- The sign-up form on the site (a PHP page that does not run here, and must not be submitted). The Livro de Reclamações link (external).
- AI: the draft button and the key check go to Anthropic or OpenAI (blocked); in this lab the app said "Mailroom's AI is not available yet". AI sorting on/off was skipped for that reason.
- The copy filed in the Sent folder goes through a stand-in in the lab, so the real IMAP APPEND was not seen; the mailbox log showed only reads, no writes.
- Real home-screen install on a phone; real iPhone and Android devices (Chromium with phone sizes and touch was used); real 125% browser zoom (a 1152 x 720 window was used).
- Time zone of message times: the message page shows only 'x days ago, Tue', so it could not be judged.
- Addresses of the made-up people on Yahoo, iCloud, Gmail and Hotmail were made up with real provider names (never mailed) so the provider help would appear; all other addresses are example.com.
