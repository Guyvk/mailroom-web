# Parity, everything except buckets, CRM and pipeline

Inventories (one table per sub-area, Mac line cited per row, web as exercised):
- [rest-a.md](rest-a.md): opened message and replying (34 rows)
- [rest-b.md](rest-b.md): reminders (32 rows)
- [rest-c.md](rest-c.md): Today page, search, notices, tabs, dialog, appearance (40 rows)
- [rest-d.md](rest-d.md): Settings sections and other signed-in pages (22 rows)

## Needs Guy
- Clickable links in replies would send an HTML part (invariants 1 and 5).
- Openings and drafts calling the AI on every press / written ahead of time: cost and invariant 12.
- Calendar functions (build_app.py 3343-3655), "Not invitations", Add cal link: not built.
- Reminder return hour: web 00:00, Mac 07:00 (moving shifts existing reminders).
- Handled extras (keep struck through, mark everything showing handled): needs a server list.
- Display, put-away and Sent put-away are per browser; per account needs a migration.
- Reminders whose mail was purged at 12 months drop out of the Settings list (needs a sealed column and migration).
