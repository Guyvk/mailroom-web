# Progress

Branch `settings-popup`. One commit and push per step of PLAN.md.

- [x] Inventory (INVENTORY.md)
- [x] 1 Popup shell, addresses, header (`templates/settings/`, `popup.js`, `settings.css`)
- [x] 2 General pages (Account, Mailboxes, Digest, Morning mail, Look, AI, Contact form): moved markup, switches that save by themselves (`data-autosave`)
- [x] 3 Advanced pages (Your data, Contacts, Pipeline, Words and tabs, Connected apps)
- [x] 4 Lists that moved out: Reminders, Handled, Sent on the Digest (`m/_lists.html`); Archived under the Pipeline board; Start again in Getting started
- [ ] 5 Explanations, help texts, Wrong bucket
- [ ] 6 Tests (old tests follow the moved places; new tests), phone, dark, keyboard, no JavaScript, inventory ticked

Known state: the existing tests that looked for the old Settings page still have to be pointed at the new places (step 6).
