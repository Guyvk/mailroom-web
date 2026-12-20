# Progress

Branch `settings-popup`. One commit and push per step of PLAN.md. All six steps are built.

- [x] Inventory (`INVENTORY.md`, ticked by `tests/test_settings_popup_inventory.py`)
- [x] 1 Popup shell, addresses, header: `templates/settings/_popup.html`, `static/m/popup.js`, `static/m/settings.css`, header in `m/base.html` and `base_plain.html`
- [x] 2 General pages: Account, Mailboxes, Digest, Morning mail, Look, AI, Contact form (`templates/settings/p_*.html`); simple on/off and pick-one choices save by themselves (`data-autosave`), text keeps a Save button
- [x] 3 Advanced pages: Your data, Contacts, Pipeline, Words and tabs, Connected apps
- [x] 4 Lists that moved out: Reminders, Handled, Sent on the Digest (`m/_lists.html`); Archived under the Pipeline board; Start again on Getting started
- [x] 5 Explanations (Morning mail, Words and tabs), help texts and messages name the new places, Wrong bucket checked (see the PR)
- [x] 6 Tests: old tests follow the moved places; new `tests/test_settings_popup.py`, `tests/test_settings_popup_inventory.py`, `tests/test_browser_settings_popup.py`

## Not done / to know
- Add a mailbox stays the guided connect page (`/mailboxes/new...`, same header); the mock shows its steps inside the popup. Edit, Test connection, Sync now and Remove are in the popup.
- `/help/ai` keeps naming "Settings > AI drafts" and `/settings#ai`: it is one source with the public site's AI page (`docs/site/ai_text.html`, tested identical).
- `tests/test_browser_journeys.py` cannot pass in this environment on main either (newer axe rule on the signed-out header; the legacy Digest rows are not found). Its moved places are updated but unrun.
- Screenshots are not committed. Looked at every page at 1280 and 375 px, light and dark, next to `design.html`.
